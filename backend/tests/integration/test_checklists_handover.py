"""Integration tests for US-17: shift checklists & handover notes (T133, FR-028).

Verifies:
- *Butikschef* checklist-template retrieval & atomic replacement (`403` for employee, `401` anon)
- Shift-type checklist retrieval & completion toggle visibility to *Butikschef*
- Unrelated colleague `403` isolation and non-blocking clock-out with incomplete items
- Timestamped handover notes visible across consecutive shifts on the same business day
  AND across the next open business day skipping both closed weekdays (Sunday) and closed
  Danish public holidays (Skærtorsdag + Langfredag)
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest

from bodyshift.data.records import StoreOpeningHourRecord
from tests.conftest import DEMO_EMAILS, TestDatabaseHandle

CPH_TZ = ZoneInfo("Europe/Copenhagen")


def _lookup_shift_type_id(db_schema: TestDatabaseHandle, code: str) -> UUID:
    with db_schema.uow_factory() as uow:
        for st in uow.store_settings.list_shift_types():
            if st.code == code:
                return st.id
    raise AssertionError(f"Shift type {code!r} not found in seeded database")


def _utc_dt(local_day: date, local_t: time) -> datetime:
    return datetime.combine(local_day, local_t, tzinfo=CPH_TZ).astimezone(UTC)


@pytest.mark.asyncio
async def test_checklist_templates_manager_crud_and_employee_forbidden(
    async_client: httpx.AsyncClient,
    db_schema: TestDatabaseHandle,
    login_as: Callable[..., Any],
) -> None:
    """US-17 (T133): Butikschef edits checklist templates; Butiksmedarbejder gets 403."""
    aabnevagt_id = _lookup_shift_type_id(db_schema, "AABNEVAGT")
    unknown_id = str(uuid4())

    # 1. Unauthenticated requests -> 401
    assert (
        await async_client.get(f"/api/v1/shift-types/{aabnevagt_id}/checklist-templates")
    ).status_code == 401
    assert (
        await async_client.put(
            f"/api/v1/shift-types/{aabnevagt_id}/checklist-templates",
            json={"items": [{"item_text_da": "Test", "sort_order": 1}]},
        )
    ).status_code == 401

    # 2. Employee Freja can read templates (200) but cannot modify them (403)
    await login_as(async_client, DEMO_EMAILS["freja"])
    emp_get = await async_client.get(
        f"/api/v1/shift-types/{aabnevagt_id}/checklist-templates"
    )
    assert emp_get.status_code == 200
    seeded_items = emp_get.json()
    assert len(seeded_items) >= 3
    assert [i["sort_order"] for i in seeded_items] == sorted(
        i["sort_order"] for i in seeded_items
    )

    emp_put = await async_client.put(
        f"/api/v1/shift-types/{aabnevagt_id}/checklist-templates",
        json={"items": [{"item_text_da": "Uautoriseret punkt", "sort_order": 1}]},
    )
    assert emp_put.status_code == 403

    # 3. Manager Anna atomically replaces the shift-type checklist template
    await login_as(async_client, DEMO_EMAILS["anna"])
    new_items = [
        {"item_text_da": "Slå alarm fra og tænd lys i butikken", "sort_order": 1},
        {"item_text_da": "Tæl byttepenge i kasse 1 og 2", "sort_order": 2},
        {"item_text_da": "Tjek dagens kundeaftaler og overlevering", "sort_order": 3},
    ]
    put_resp = await async_client.put(
        f"/api/v1/shift-types/{aabnevagt_id}/checklist-templates",
        json={"items": new_items},
    )
    assert put_resp.status_code == 200
    replaced = put_resp.json()
    assert [r["item_text_da"] for r in replaced] == [i["item_text_da"] for i in new_items]
    assert [r["sort_order"] for r in replaced] == [1, 2, 3]

    # Verify persisted order via GET
    get_after = await async_client.get(
        f"/api/v1/shift-types/{aabnevagt_id}/checklist-templates"
    )
    assert get_after.status_code == 200
    assert [r["item_text_da"] for r in get_after.json()] == [
        i["item_text_da"] for i in new_items
    ]

    # Unknown shift_type_id -> 404
    assert (
        await async_client.get(f"/api/v1/shift-types/{unknown_id}/checklist-templates")
    ).status_code == 404
    assert (
        await async_client.put(
            f"/api/v1/shift-types/{unknown_id}/checklist-templates",
            json={"items": []},
        )
    ).status_code == 404


@pytest.mark.asyncio
async def test_shift_checklist_completion_visibility_rbac_and_non_blocking_clockout(
    async_client: httpx.AsyncClient,
    db_schema: TestDatabaseHandle,
    login_as: Callable[..., Any],
) -> None:
    """US-17 (T133): Freja toggles shift checklist, Anna sees live progress, clock-out works."""
    aabnevagt_id = _lookup_shift_type_id(db_schema, "AABNEVAGT")
    lukkevagt_id = _lookup_shift_type_id(db_schema, "LUKKEVAGT")
    today_cph = datetime.now(CPH_TZ).date()

    with db_schema.uow_factory() as uow:
        anna = uow.employees.get_by_email(DEMO_EMAILS["anna"])
        freja = uow.employees.get_by_email(DEMO_EMAILS["freja"])
        assert anna is not None and freja is not None
        sched = uow.schedules.create_schedule(
            name="Tjekliste udgivet plan",
            start_date=today_cph - timedelta(days=1),
            end_date=today_cph + timedelta(days=5),
            planning_period_id=None,
        )
        uow.schedules.update_schedule_status(
            sched.id,
            status="UDGIVET",
            published_by=anna.id,
            published_at=datetime.now(UTC),
        )
        freja_shift = uow.schedules.create_shift(
            schedule_id=sched.id,
            shift_type_id=aabnevagt_id,
            employee_id=freja.id,
            local_date=today_cph,
            starts_at=_utc_dt(today_cph, time(9, 30)),
            ends_at=_utc_dt(today_cph, time(14, 0)),
            break_minutes=0,
            open_status="NONE",
            notes=None,
        )
        lukke_items = uow.checklists.list_templates_for_shift_type(lukkevagt_id)
        assert len(lukke_items) >= 1
        wrong_type_item_id = lukke_items[0].id

    # 1. Unrelated colleague Maja cannot read or toggle Freja's shift checklist (403)
    await login_as(async_client, DEMO_EMAILS["maja"])
    assert (
        await async_client.get(f"/api/v1/shifts/{freja_shift.id}/checklist")
    ).status_code == 403
    assert (
        await async_client.post(
            f"/api/v1/shifts/{freja_shift.id}/checklist",
            json={"checklist_item_id": str(wrong_type_item_id), "completed": True},
        )
    ).status_code == 403

    # 2. Freja retrieves her Åbnevagt checklist and checks off the first item
    await login_as(async_client, DEMO_EMAILS["freja"])
    initial_resp = await async_client.get(f"/api/v1/shifts/{freja_shift.id}/checklist")
    assert initial_resp.status_code == 200
    items = initial_resp.json()
    assert len(items) >= 2
    assert all(not item["is_completed"] for item in items)

    first_item_id = items[0]["checklist_item_id"]
    toggle_resp = await async_client.post(
        f"/api/v1/shifts/{freja_shift.id}/checklist",
        json={"checklist_item_id": first_item_id, "completed": True},
    )
    assert toggle_resp.status_code == 200
    after_toggle = toggle_resp.json()
    toggled_row = next(r for r in after_toggle if r["checklist_item_id"] == first_item_id)
    assert toggled_row["is_completed"] is True
    assert toggled_row["completed_by_name"] == freja.full_name
    assert toggled_row["completed_at"] is not None

    # Wrong shift type's checklist item returns 404
    wrong_resp = await async_client.post(
        f"/api/v1/shifts/{freja_shift.id}/checklist",
        json={"checklist_item_id": str(wrong_type_item_id), "completed": True},
    )
    assert wrong_resp.status_code == 404

    # 3. Manager Anna sees Freja's live completion status immediately
    await login_as(async_client, DEMO_EMAILS["anna"])
    mgr_resp = await async_client.get(f"/api/v1/shifts/{freja_shift.id}/checklist")
    assert mgr_resp.status_code == 200
    mgr_items = mgr_resp.json()
    assert sum(1 for r in mgr_items if r["is_completed"]) == 1
    mgr_done = next(r for r in mgr_items if r["checklist_item_id"] == first_item_id)
    assert mgr_done["completed_by_name"] == freja.full_name

    # 4. Incomplete checklist MUST NOT block Freja from clocking in & out (FR-028)
    await login_as(async_client, DEMO_EMAILS["freja"])
    clock_in = await async_client.post(
        "/api/v1/time-entries/clock-in",
        json={"shift_id": str(freja_shift.id)},
    )
    assert clock_in.status_code == 201
    entry_id = clock_in.json()["id"]
    clock_out = await async_client.post(
        f"/api/v1/time-entries/{entry_id}/clock-out",
        json={},
    )
    assert clock_out.status_code == 200
    assert clock_out.json()["clock_out_at"] is not None

    # 5. Untoggling clears completion metadata cleanly
    untoggle_resp = await async_client.post(
        f"/api/v1/shifts/{freja_shift.id}/checklist",
        json={"checklist_item_id": first_item_id, "completed": False},
    )
    assert untoggle_resp.status_code == 200
    cleared = next(
        r for r in untoggle_resp.json() if r["checklist_item_id"] == first_item_id
    )
    assert cleared["is_completed"] is False
    assert cleared["completed_by_name"] is None
    assert cleared["completed_at"] is None


@pytest.mark.asyncio
async def test_handover_notes_same_day_and_next_open_business_day_skipping_closed_days(
    async_client: httpx.AsyncClient,
    db_schema: TestDatabaseHandle,
    login_as: Callable[..., Any],
) -> None:
    """US-17 (T133): handover notes span same day and next open day skipping closed days."""
    aabnevagt_id = _lookup_shift_type_id(db_schema, "AABNEVAGT")
    lukkevagt_id = _lookup_shift_type_id(db_schema, "LUKKEVAGT")

    # Configure Sunday (weekday=6) closed & closed_on_public_holidays=True on all open days
    with db_schema.uow_factory() as uow:
        existing_hours = uow.store_settings.get_opening_hours()
        updated_hours = [
            StoreOpeningHourRecord(
                weekday=row.weekday,
                is_open=row.weekday != 6,
                opens_at=row.opens_at,
                closes_at=row.closes_at,
                closed_on_public_holidays=True,
            )
            for row in existing_hours
        ]
        uow.store_settings.update_opening_hours(updated_hours)

        anna = uow.employees.get_by_email(DEMO_EMAILS["anna"])
        freja = uow.employees.get_by_email(DEMO_EMAILS["freja"])
        jasmina = uow.employees.get_by_email(DEMO_EMAILS["jasmina"])
        maja = uow.employees.get_by_email(DEMO_EMAILS["maja"])
        sofie = uow.employees.get_by_email(DEMO_EMAILS["sofie"])
        assert all(x is not None for x in (anna, freja, jasmina, maja, sofie))
        assert anna and freja and jasmina and maja and sofie

        # Part A: Regular closed Sunday -> Sat 2027-02-06 -> (Sun closed) -> Mon 2027-02-08 -> Tue
        sat = date(2027, 2, 6)
        mon = date(2027, 2, 8)
        tue = date(2027, 2, 9)

        sched_weekend = uow.schedules.create_schedule(
            name="Overlevering weekend-test",
            start_date=sat,
            end_date=tue,
            planning_period_id=None,
        )
        uow.schedules.update_schedule_status(
            sched_weekend.id,
            status="UDGIVET",
            published_by=anna.id,
            published_at=datetime.now(UTC),
        )
        sat_open = uow.schedules.create_shift(
            schedule_id=sched_weekend.id,
            shift_type_id=aabnevagt_id,
            employee_id=freja.id,
            local_date=sat,
            starts_at=_utc_dt(sat, time(9, 30)),
            ends_at=_utc_dt(sat, time(14, 0)),
            break_minutes=0,
            open_status="NONE",
            notes=None,
        )
        sat_close = uow.schedules.create_shift(
            schedule_id=sched_weekend.id,
            shift_type_id=lukkevagt_id,
            employee_id=jasmina.id,
            local_date=sat,
            starts_at=_utc_dt(sat, time(13, 30)),
            ends_at=_utc_dt(sat, time(17, 30)),
            break_minutes=0,
            open_status="NONE",
            notes=None,
        )
        mon_open = uow.schedules.create_shift(
            schedule_id=sched_weekend.id,
            shift_type_id=aabnevagt_id,
            employee_id=maja.id,
            local_date=mon,
            starts_at=_utc_dt(mon, time(9, 30)),
            ends_at=_utc_dt(mon, time(14, 0)),
            break_minutes=0,
            open_status="NONE",
            notes=None,
        )
        tue_open = uow.schedules.create_shift(
            schedule_id=sched_weekend.id,
            shift_type_id=aabnevagt_id,
            employee_id=sofie.id,
            local_date=tue,
            starts_at=_utc_dt(tue, time(9, 30)),
            ends_at=_utc_dt(tue, time(14, 0)),
            break_minutes=0,
            open_status="NONE",
            notes=None,
        )

        # Part B: Easter 2027 (Easter Sunday = 2027-03-28):
        # Wed 2027-03-24 -> Skærtorsdag (25) + Langfredag (26) closed -> Sat 2027-03-27 open!
        wed_pre_easter = date(2027, 3, 24)
        sat_easter = date(2027, 3, 27)
        sched_easter = uow.schedules.create_schedule(
            name="Overlevering påske-test",
            start_date=wed_pre_easter,
            end_date=sat_easter,
            planning_period_id=None,
        )
        uow.schedules.update_schedule_status(
            sched_easter.id,
            status="UDGIVET",
            published_by=anna.id,
            published_at=datetime.now(UTC),
        )
        wed_close = uow.schedules.create_shift(
            schedule_id=sched_easter.id,
            shift_type_id=lukkevagt_id,
            employee_id=freja.id,
            local_date=wed_pre_easter,
            starts_at=_utc_dt(wed_pre_easter, time(14, 0)),
            ends_at=_utc_dt(wed_pre_easter, time(18, 30)),
            break_minutes=0,
            open_status="NONE",
            notes=None,
        )
        sat_easter_open = uow.schedules.create_shift(
            schedule_id=sched_easter.id,
            shift_type_id=aabnevagt_id,
            employee_id=maja.id,
            local_date=sat_easter,
            starts_at=_utc_dt(sat_easter, time(9, 30)),
            ends_at=_utc_dt(sat_easter, time(14, 0)),
            break_minutes=0,
            open_status="NONE",
            notes=None,
        )

    # 1. Freja adds a handover note on Saturday morning shift; whitespace-only rejected (422)
    await login_as(async_client, DEMO_EMAILS["freja"])
    blank_resp = await async_client.post(
        f"/api/v1/shifts/{sat_open.id}/handover-notes",
        json={"note_body": "   "},
    )
    assert blank_resp.status_code == 422

    note1_resp = await async_client.post(
        f"/api/v1/shifts/{sat_open.id}/handover-notes",
        json={"note_body": "Kunde henter gaveæske i dag kl. 15"},
    )
    assert note1_resp.status_code == 201
    note1 = note1_resp.json()
    assert note1["author_name"] == freja.full_name
    assert note1["local_date"] == sat.isoformat()
    assert note1["created_at"] is not None

    # 2. Same business day: Jasmina on Saturday closing shift sees Freja's note and adds her own
    await login_as(async_client, DEMO_EMAILS["jasmina"])
    sat_close_notes = (
        await async_client.get(f"/api/v1/shifts/{sat_close.id}/handover-notes")
    )
    assert sat_close_notes.status_code == 200
    assert any(n["id"] == note1["id"] for n in sat_close_notes.json())

    note2_resp = await async_client.post(
        f"/api/v1/shifts/{sat_close.id}/handover-notes",
        json={"note_body": "Mangler byttepenge i kasse 1"},
    )
    assert note2_resp.status_code == 201
    note2 = note2_resp.json()
    assert note2["author_name"] == jasmina.full_name

    # 3. Next open business day (Monday skipping closed Sunday): Maja sees BOTH Saturday notes
    await login_as(async_client, DEMO_EMAILS["maja"])
    mon_notes_resp = await async_client.get(
        f"/api/v1/shifts/{mon_open.id}/handover-notes"
    )
    assert mon_notes_resp.status_code == 200
    mon_notes = mon_notes_resp.json()
    mon_bodies = [n["note_body"] for n in mon_notes]
    assert "Kunde henter gaveæske i dag kl. 15" in mon_bodies
    assert "Mangler byttepenge i kasse 1" in mon_bodies
    assert any(
        n["note_body"] == "Mangler byttepenge i kasse 1"
        and n["author_name"] == jasmina.full_name
        and n["created_at"]
        for n in mon_notes
    )

    # 4. Tuesday crew (Sofie) does NOT see Saturday's stale notes and gets 403 on sat_close
    await login_as(async_client, DEMO_EMAILS["sofie"])
    tue_notes_resp = await async_client.get(
        f"/api/v1/shifts/{tue_open.id}/handover-notes"
    )
    assert tue_notes_resp.status_code == 200
    tue_ids = {n["id"] for n in tue_notes_resp.json()}
    assert note1["id"] not in tue_ids
    assert note2["id"] not in tue_ids

    assert (
        await async_client.get(f"/api/v1/shifts/{sat_close.id}/handover-notes")
    ).status_code == 403

    # 5. Manager Anna sees Saturday + Monday notes
    await login_as(async_client, DEMO_EMAILS["anna"])
    anna_mon = await async_client.get(f"/api/v1/shifts/{mon_open.id}/handover-notes")
    assert anna_mon.status_code == 200
    assert {note1["id"], note2["id"]} <= {n["id"] for n in anna_mon.json()}

    # 6. Danish public holidays (Skærtorsdag + Langfredag closed):
    # Wednesday note is visible to Saturday's opening shift crew!
    await login_as(async_client, DEMO_EMAILS["freja"])
    easter_note_resp = await async_client.post(
        f"/api/v1/shifts/{wed_close.id}/handover-notes",
        json={"note_body": "Husk at sætte påskekampagnen frem lørdag morgen"},
    )
    assert easter_note_resp.status_code == 201
    easter_note_id = easter_note_resp.json()["id"]

    await login_as(async_client, DEMO_EMAILS["maja"])
    sat_easter_notes = await async_client.get(
        f"/api/v1/shifts/{sat_easter_open.id}/handover-notes"
    )
    assert sat_easter_notes.status_code == 200
    assert any(
        n["id"] == easter_note_id and n["author_name"] == freja.full_name
        for n in sat_easter_notes.json()
    )
