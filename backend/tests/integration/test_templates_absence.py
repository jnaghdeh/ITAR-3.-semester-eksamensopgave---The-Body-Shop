"""Integration tests for reusable shift templates & live norm/budget summary (T123, US-08).

Covers `FR-016` & `US-08`:
- `401 Unauthorized` & `403 FORBIDDEN_ROLE` enforcement on all `/api/v1/templates*` routes
- GDPR isolation: `budget_summary` is `None` for `BUTIKSMEDARBEJDER`, populated for `BUTIKSCHEF`
- Saving 1/2/4-week shift templates from a schedule, listing, and deleting
- Applying into `KLADDE` only (`409 SCHEDULE_NOT_DRAFT` on `UDGIVET`), `mode="merge"` default
  vs. `mode="replace"`, deactivated assignees converted to unassigned with Danish notices,
  and immediate compliance + unavailability conflict checks
- Real-time per-employee norm hours and estimated store wage cost (base + evening/Saturday/
  Sunday-holiday supplements via `salary_csv.py`) updating on shift additions/edits
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest

from bodyshift.business.rules.danish_holidays import is_closed_danish_holiday
from tests.conftest import DEMO_EMAILS
from tests.conftest import TestDatabaseHandle as DbHandle

CPH_TZ = ZoneInfo("Europe/Copenhagen")


def _lookup_employee(db_schema: DbHandle, email: str) -> tuple[UUID, Decimal, Decimal]:
    with db_schema.uow_factory() as uow:
        emp = uow.employees.get_by_email(email)
        assert emp is not None, f"Seeded employee missing: {email}"
        return emp.id, emp.contract_weekly_hours, emp.hourly_wage_dkk


def _lookup_shift_type_id(db_schema: DbHandle, code: str = "MELLEMVAGT") -> UUID:
    with db_schema.uow_factory() as uow:
        for st in uow.store_settings.list_shift_types():
            if st.code == code:
                return st.id
    raise AssertionError(f"Shift type {code} not found")


def _clean_future_monday(weeks_ahead: int = 12) -> date:
    """Return a future Monday whose entire 2-week window has zero Danish public holidays."""
    today_cph = datetime.now(CPH_TZ).date()
    days_until_mon = (7 - today_cph.weekday()) % 7 or 7
    candidate = today_cph + timedelta(days=days_until_mon + 7 * weeks_ahead)
    while any(
        is_closed_danish_holiday(candidate + timedelta(days=offset))
        or (candidate + timedelta(days=offset)).month == 12
        and (candidate + timedelta(days=offset)).day == 31
        for offset in range(14)
    ):
        candidate += timedelta(days=7)
    return candidate


def _cph_iso(day: date, clock: time) -> str:
    return datetime.combine(day, clock, tzinfo=CPH_TZ).astimezone(UTC).isoformat()


@pytest.mark.asyncio
async def test_templates_rbac_and_employee_budget_gdpr_isolation(
    db_schema: DbHandle,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    fake_id = str(uuid4())

    # Unauthenticated -> 401
    assert (await async_client.get("/api/v1/templates")).status_code == 401
    assert (
        await async_client.post(
            "/api/v1/templates",
            json={"name": "Test", "source_schedule_id": fake_id, "weeks_count": 1},
        )
    ).status_code == 401
    assert (await async_client.delete(f"/api/v1/templates/{fake_id}")).status_code == 401
    assert (
        await async_client.post(
            f"/api/v1/templates/{fake_id}/apply",
            json={"target_schedule_id": fake_id, "start_date": "2027-03-01"},
        )
    ).status_code == 401

    # Employee (BUTIKSMEDARBEJDER) -> 403 FORBIDDEN_ROLE on all template endpoints
    await login_as(async_client, DEMO_EMAILS["freja"])
    assert (await async_client.get("/api/v1/templates")).status_code == 403
    assert (
        await async_client.post(
            "/api/v1/templates",
            json={"name": "Test", "source_schedule_id": fake_id, "weeks_count": 1},
        )
    ).status_code == 403
    assert (await async_client.delete(f"/api/v1/templates/{fake_id}")).status_code == 403
    assert (
        await async_client.post(
            f"/api/v1/templates/{fake_id}/apply",
            json={"target_schedule_id": fake_id, "start_date": "2027-03-01"},
        )
    ).status_code == 403

    # Employee viewing a published schedule receives `budget_summary=None` (GDPR wage isolation)
    schedules_resp = await async_client.get("/api/v1/schedules")
    assert schedules_resp.status_code == 200
    published = [s for s in schedules_resp.json() if s["status"] == "UDGIVET"]
    assert published, "Seeded published schedule expected"
    detail_resp = await async_client.get(f"/api/v1/schedules/{published[0]['id']}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["budget_summary"] is None


@pytest.mark.asyncio
async def test_save_apply_2week_template_merge_replace_deactivated_and_compliance(
    db_schema: DbHandle,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    freja_id, _, _ = _lookup_employee(db_schema, DEMO_EMAILS["freja"])
    jasmina_id, _, _ = _lookup_employee(db_schema, DEMO_EMAILS["jasmina"])
    sofie_id, _, _ = _lookup_employee(db_schema, DEMO_EMAILS["sofie"])
    mellemvagt_id = _lookup_shift_type_id(db_schema, "MELLEMVAGT")

    await login_as(async_client, DEMO_EMAILS["anna"])

    # 1. Build a 2-week source schedule with shifts in week 0 and week 1
    src_monday = _clean_future_monday(weeks_ahead=10)
    src_end = src_monday + timedelta(days=13)
    src_sched_resp = await async_client.post(
        "/api/v1/schedules",
        json={
            "name": "Kilde 2-ugers plan",
            "start_date": src_monday.isoformat(),
            "end_date": src_end.isoformat(),
        },
    )
    assert src_sched_resp.status_code == 201
    src_sched_id = src_sched_resp.json()["id"]

    # Week 0 Wed: Freja (ERFAREN) 14:00–20:00 (30m) + Sofie (NYANSAT, supervised) 14:00–19:00 (0m),
    # Week 1 Sat: Jasmina 12:00–18:00 (30m)
    src_wed = src_monday + timedelta(days=2)
    src_sat_w2 = src_monday + timedelta(days=12)

    for day, start_t, end_t, brk, emp_id in [
        (src_wed, time(14, 0), time(20, 0), 30, freja_id),
        (src_wed, time(14, 0), time(19, 0), 0, sofie_id),
        (src_sat_w2, time(12, 0), time(18, 0), 30, jasmina_id),
    ]:
        shift_resp = await async_client.post(
            f"/api/v1/schedules/{src_sched_id}/shifts",
            json={
                "shift_type_id": str(mellemvagt_id),
                "employee_id": str(emp_id),
                "starts_at": _cph_iso(day, start_t),
                "ends_at": _cph_iso(day, end_t),
                "break_minutes": brk,
            },
        )
        assert shift_resp.status_code == 201

    # 2. Save 2-week template
    save_resp = await async_client.post(
        "/api/v1/templates",
        json={
            "name": "Standard 2-ugers rul",
            "source_schedule_id": src_sched_id,
            "weeks_count": 2,
        },
    )
    assert save_resp.status_code == 201
    tpl = save_resp.json()
    assert tpl["name"] == "Standard 2-ugers rul"
    assert tpl["weeks_count"] == 2
    assert len(tpl["items"]) == 3
    assert {item["week_offset"] for item in tpl["items"]} == {0, 1}

    # Verify list endpoint returns saved template
    list_resp = await async_client.get("/api/v1/templates")
    assert list_resp.status_code == 200
    assert any(item["id"] == tpl["id"] for item in list_resp.json())

    # 3. Deactivate Sofie before applying template -> her slot becomes unassigned with Danish notice
    deact_resp = await async_client.post(f"/api/v1/employees/{sofie_id}/deactivate")
    assert deact_resp.status_code == 200

    # 4. Prepare target 2-week draft schedule + unavailability conflict for Freja on target Wed
    tgt_monday = src_monday + timedelta(days=28)
    tgt_end = tgt_monday + timedelta(days=13)
    tgt_wed = tgt_monday + timedelta(days=2)

    with db_schema.uow_factory() as uow:
        anna = uow.employees.get_by_email(DEMO_EMAILS["anna"])
        assert anna is not None
        uow.planning.create_unavailability(
            employee_id=freja_id,
            planning_period_id=None,
            record_type="FERIEOENSKE",
            starts_at=datetime.combine(tgt_wed, time(0, 0), tzinfo=CPH_TZ).astimezone(UTC),
            ends_at=datetime.combine(tgt_wed, time(23, 59), tzinfo=CPH_TZ).astimezone(UTC),
            status="GODKENDT",
            note="Godkendt feriedag",
            recorded_by=anna.id,
        )

    tgt_sched_resp = await async_client.post(
        "/api/v1/schedules",
        json={
            "name": "Mål 2-ugers kladde",
            "start_date": tgt_monday.isoformat(),
            "end_date": tgt_end.isoformat(),
        },
    )
    assert tgt_sched_resp.status_code == 201
    tgt_sched_id = tgt_sched_resp.json()["id"]

    # Add 1 pre-existing shift in target draft on Monday to test merge vs. replace
    pre_shift_resp = await async_client.post(
        f"/api/v1/schedules/{tgt_sched_id}/shifts",
        json={
            "shift_type_id": str(mellemvagt_id),
            "employee_id": str(jasmina_id),
            "starts_at": _cph_iso(tgt_monday, time(10, 0)),
            "ends_at": _cph_iso(tgt_monday, time(15, 0)),
            "break_minutes": 0,
        },
    )
    assert pre_shift_resp.status_code == 201

    # Applying into a published schedule is blocked with 409 SCHEDULE_NOT_DRAFT
    pub_schedules = [
        s for s in (await async_client.get("/api/v1/schedules")).json() if s["status"] == "UDGIVET"
    ]
    bad_apply = await async_client.post(
        f"/api/v1/templates/{tpl['id']}/apply",
        json={
            "target_schedule_id": pub_schedules[0]["id"],
            "start_date": pub_schedules[0]["start_date"],
        },
    )
    assert bad_apply.status_code == 409
    assert bad_apply.json()["code"] == "SCHEDULE_NOT_DRAFT"

    # 5. Apply template in default `merge` mode
    merge_resp = await async_client.post(
        f"/api/v1/templates/{tpl['id']}/apply",
        json={
            "target_schedule_id": tgt_sched_id,
            "start_date": tgt_monday.isoformat(),
        },
    )
    assert merge_resp.status_code == 201
    merge_body = merge_resp.json()
    assert len(merge_body["created_shifts"]) == 3
    # Deactivated Sofie's shift created unassigned with Danish notice
    assert len(merge_body["deactivated_assignee_notices_da"]) == 1
    assert "Sofie" in merge_body["deactivated_assignee_notices_da"][0]
    unassigned = [s for s in merge_body["created_shifts"] if s["employee"] is None]
    assert len(unassigned) == 1
    # Immediate compliance & availability validation caught Freja's approved vacation conflict
    assert any(
        w["rule_code"] == "SHIFT_CONFLICT" and w["employee_id"] == str(freja_id)
        for w in merge_body["warnings"]
    )
    assert len(merge_body["coverage_gaps"]) > 0

    # Pre-existing Monday shift was preserved (1 + 3 = 4 shifts)
    after_merge_detail = (await async_client.get(f"/api/v1/schedules/{tgt_sched_id}")).json()
    assert len(after_merge_detail["shifts"]) == 4

    # 6. Apply template in `replace` mode -> replaces all draft shifts in range (exactly 3 shifts)
    replace_resp = await async_client.post(
        f"/api/v1/templates/{tpl['id']}/apply",
        json={
            "target_schedule_id": tgt_sched_id,
            "start_date": tgt_monday.isoformat(),
            "mode": "replace",
        },
    )
    assert replace_resp.status_code == 201
    after_replace_detail = (await async_client.get(f"/api/v1/schedules/{tgt_sched_id}")).json()
    assert len(after_replace_detail["shifts"]) == 3

    # 7. Delete template -> 204, second delete -> 404
    assert (await async_client.delete(f"/api/v1/templates/{tpl['id']}")).status_code == 204
    assert (await async_client.delete(f"/api/v1/templates/{tpl['id']}")).status_code == 404


@pytest.mark.asyncio
async def test_live_norm_hours_and_estimated_wage_cost_updates_with_supplements(
    db_schema: DbHandle,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    freja_id, freja_norm, freja_wage = _lookup_employee(db_schema, DEMO_EMAILS["freja"])
    jasmina_id, _, jasmina_wage = _lookup_employee(db_schema, DEMO_EMAILS["jasmina"])
    mellemvagt_id = _lookup_shift_type_id(db_schema, "MELLEMVAGT")

    await login_as(async_client, DEMO_EMAILS["anna"])

    monday = _clean_future_monday(weeks_ahead=16)
    sunday = monday + timedelta(days=6)

    sched_resp = await async_client.post(
        "/api/v1/schedules",
        json={
            "name": "Budget & norm test",
            "start_date": monday.isoformat(),
            "end_date": sunday.isoformat(),
        },
    )
    assert sched_resp.status_code == 201
    sched_id = sched_resp.json()["id"]

    # Initially 0 planned hours and 0 DKK gross pay
    initial_budget = (await async_client.get(f"/api/v1/schedules/{sched_id}")).json()[
        "budget_summary"
    ]
    assert initial_budget is not None
    assert initial_budget["total_planned_hours"] == 0.0
    assert initial_budget["total_gross_pay_dkk"] == 0.0
    assert len(initial_budget["employees"]) >= 5

    # Add Wed 14:00–20:00 (30m break -> 3.5h normal + 2.0h evening @ +29 kr./t = 58.00 kr.)
    wed = monday + timedelta(days=2)
    s1 = await async_client.post(
        f"/api/v1/schedules/{sched_id}/shifts",
        json={
            "shift_type_id": str(mellemvagt_id),
            "employee_id": str(freja_id),
            "starts_at": _cph_iso(wed, time(14, 0)),
            "ends_at": _cph_iso(wed, time(20, 0)),
            "break_minutes": 30,
        },
    )
    assert s1.status_code == 201

    budget_after_1 = (await async_client.get(f"/api/v1/schedules/{sched_id}")).json()[
        "budget_summary"
    ]
    expected_freja_base = float((Decimal("5.50") * freja_wage).quantize(Decimal("0.01")))
    assert budget_after_1["total_planned_hours"] == 5.5
    assert budget_after_1["total_base_pay_dkk"] == expected_freja_base
    assert budget_after_1["total_supplements_dkk"] == 58.0
    assert budget_after_1["total_gross_pay_dkk"] == round(expected_freja_base + 58.0, 2)

    freja_row = next(
        e for e in budget_after_1["employees"] if e["employee_id"] == str(freja_id)
    )
    assert freja_row["contract_weekly_hours"] == float(freja_norm)
    assert freja_row["planned_net_hours"] == 5.5
    assert freja_row["estimated_supplements_dkk"] == 58.0

    # Add Sat 12:00–18:00 (30m break -> 2.5h normal + 3.0h Saturday @ +52 kr./t = 156.00 kr.)
    sat = monday + timedelta(days=5)
    s2 = await async_client.post(
        f"/api/v1/schedules/{sched_id}/shifts",
        json={
            "shift_type_id": str(mellemvagt_id),
            "employee_id": str(jasmina_id),
            "starts_at": _cph_iso(sat, time(12, 0)),
            "ends_at": _cph_iso(sat, time(18, 0)),
            "break_minutes": 30,
        },
    )
    assert s2.status_code == 201

    budget_after_2 = (await async_client.get(f"/api/v1/schedules/{sched_id}")).json()[
        "budget_summary"
    ]
    expected_jasmina_base = float((Decimal("5.50") * jasmina_wage).quantize(Decimal("0.01")))
    assert budget_after_2["total_planned_hours"] == 11.0
    assert budget_after_2["total_supplements_dkk"] == 214.0  # 58 + 156
    assert budget_after_2["total_base_pay_dkk"] == round(
        expected_freja_base + expected_jasmina_base, 2
    )
    assert budget_after_2["total_gross_pay_dkk"] == round(
        expected_freja_base + expected_jasmina_base + 214.0, 2
    )


@pytest.mark.asyncio
async def test_team_absence_calendar_keyholder_overlap_review_and_vacation_lock(
    db_schema: DbHandle,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    """US-09 (T127): team absence calendar, keyholder overlap, 409 confirm & lock."""
    fake_id = str(uuid4())

    # 1. Unauthenticated 401 & employee 403 on calendar + review
    assert (await async_client.get("/api/v1/unavailability/calendar")).status_code == 401
    assert (
        await async_client.post(
            f"/api/v1/unavailability/{fake_id}/review",
            json={"decision": "GODKEND"},
        )
    ).status_code == 401

    await login_as(async_client, DEMO_EMAILS["freja"])
    assert (await async_client.get("/api/v1/unavailability/calendar")).status_code == 403
    assert (
        await async_client.post(
            f"/api/v1/unavailability/{fake_id}/review",
            json={"decision": "GODKEND"},
        )
    ).status_code == 403

    # Identify two active keyholders (e.g., Maja & Jasmina or Anna)
    with db_schema.uow_factory() as uow:
        keyholders = [
            emp
            for emp in uow.employees.list_all_with_competencies()
            if emp.is_active
            and "AABNE_LUKKEANSVARLIG" in emp.competencies
            and emp.role == "BUTIKSMEDARBEJDER"
        ]
        assert len(keyholders) >= 2, "Expected at least 2 employee keyholders in seed data"
        kh1, kh2 = keyholders[0], keyholders[1]
        anna = uow.employees.get_by_email(DEMO_EMAILS["anna"])
        assert anna is not None

    mellemvagt_id = _lookup_shift_type_id(db_schema, "MELLEMVAGT")
    vac_monday = _clean_future_monday(weeks_ahead=20)
    vac_tue = vac_monday + timedelta(days=1)
    vac_wed = vac_monday + timedelta(days=2)

    # Create a published shift for kh1 on vac_tue so approving kh1's vacation triggers 409 conflict
    with db_schema.uow_factory() as uow:
        pub_sched = uow.schedules.create_schedule(
            name="Ferie-konflikt udgivet plan",
            start_date=vac_monday,
            end_date=vac_monday + timedelta(days=6),
            planning_period_id=None,
        )
        uow.schedules.update_schedule_status(
            pub_sched.id,
            status="UDGIVET",
            published_by=anna.id,
            published_at=datetime.now(UTC),
        )
        conflict_shift = uow.schedules.create_shift(
            schedule_id=pub_sched.id,
            shift_type_id=mellemvagt_id,
            employee_id=kh1.id,
            local_date=vac_tue,
            starts_at=datetime.combine(vac_tue, time(10, 0), tzinfo=CPH_TZ).astimezone(UTC),
            ends_at=datetime.combine(vac_tue, time(16, 0), tzinfo=CPH_TZ).astimezone(UTC),
            break_minutes=30,
            open_status="NONE",
            notes=None,
        )

    # Both keyholders submit overlapping vacation wishes covering vac_tue..vac_wed
    await login_as(async_client, kh1.email)
    w1_resp = await async_client.post(
        "/api/v1/unavailability",
        json={
            "record_type": "FERIEOENSKE",
            "starts_at": _cph_iso(vac_tue, time(0, 0)),
            "ends_at": _cph_iso(vac_wed, time(23, 59)),
            "note": "Sommerferie del 1",
        },
    )
    assert w1_resp.status_code == 201
    w1_id = w1_resp.json()["id"]

    await login_as(async_client, kh2.email)
    w2_resp = await async_client.post(
        "/api/v1/unavailability",
        json={
            "record_type": "FERIEOENSKE",
            "starts_at": _cph_iso(vac_tue, time(0, 0)),
            "ends_at": _cph_iso(vac_tue, time(23, 59)),
            "note": "Familiebesøg",
        },
    )
    assert w2_resp.status_code == 201
    w2_id = w2_resp.json()["id"]

    # 2. Manager Anna opens consolidated absence calendar and sees keyholder overlap on vac_tue
    await login_as(async_client, DEMO_EMAILS["anna"])
    cal_resp = await async_client.get(
        "/api/v1/unavailability/calendar",
        params={
            "start_date": vac_monday.isoformat(),
            "end_date": (vac_monday + timedelta(days=6)).isoformat(),
        },
    )
    assert cal_resp.status_code == 200
    cal_data = cal_resp.json()
    rec_ids = {r["id"] for r in cal_data["unavailability_records"]}
    assert {w1_id, w2_id} <= rec_ids
    assert vac_tue.isoformat() in cal_data["keyholder_overlap_dates"]

    # 3. Approving kh1's vacation without confirmation returns 409 VACATION_SHIFT_CONFLICT
    conflict_resp = await async_client.post(
        f"/api/v1/unavailability/{w1_id}/review",
        json={"decision": "GODKEND"},
    )
    assert conflict_resp.status_code == 409
    conflict_body = conflict_resp.json()
    assert conflict_body["code"] == "VACATION_SHIFT_CONFLICT"
    assert [s["id"] for s in conflict_body["conflicting_shifts"]] == [str(conflict_shift.id)]

    # Confirming unassignment approves vacation, unassigns shift, writes .ics tombstone & notifies
    approve_resp = await async_client.post(
        f"/api/v1/unavailability/{w1_id}/review",
        json={
            "decision": "GODKEND",
            "confirm_unassign_conflicting_shifts": True,
            "note": "God ferie!",
        },
    )
    assert approve_resp.status_code == 200
    approved = approve_resp.json()
    assert approved["status"] == "GODKENDT"
    assert approved["reviewed_by"] == str(anna.id)
    assert approved["reviewed_at"] is not None

    with db_schema.uow_factory() as uow:
        updated_shift = uow.schedules.get_shift(conflict_shift.id)
        assert updated_shift is not None and updated_shift.employee_id is None
        tombstones = uow.schedules.list_tombstones_for_employee(
            kh1.id,
            since=datetime.now(UTC) - timedelta(minutes=5),
        )
        assert any(t.shift_id == conflict_shift.id for t in tombstones)
        kh1_notifs = uow.notifications.list_for_employee(kh1.id)
        assert any("godkendt" in n.title_da.lower() for n in kh1_notifs)

    # 4. Rejecting kh2's wish notifies kh2 and clears keyholder overlap on vac_tue
    reject_resp = await async_client.post(
        f"/api/v1/unavailability/{w2_id}/review",
        json={
            "decision": "AFVIS",
            "note": "Overlappende nøglebærer-ferie",
        },
    )
    assert reject_resp.status_code == 200
    assert reject_resp.json()["status"] == "AFVIST"

    with db_schema.uow_factory() as uow:
        kh2_notifs = uow.notifications.list_for_employee(kh2.id)
        assert any("afvist" in n.title_da.lower() for n in kh2_notifs)

    cal_after = (
        await async_client.get(
            "/api/v1/unavailability/calendar",
            params={
                "start_date": vac_monday.isoformat(),
                "end_date": (vac_monday + timedelta(days=6)).isoformat(),
            },
        )
    ).json()
    assert vac_tue.isoformat() not in cal_after["keyholder_overlap_dates"]

    # 5. Scheduling kh1 onto approved vacation date vac_wed triggers SHIFT_CONFLICT block (409)
    draft_resp = await async_client.post(
        "/api/v1/schedules",
        json={
            "name": "Ferielås-tjek kladde",
            "start_date": vac_monday.isoformat(),
            "end_date": (vac_monday + timedelta(days=6)).isoformat(),
        },
    )
    assert draft_resp.status_code == 201
    draft_id = draft_resp.json()["id"]

    blocked_shift = await async_client.post(
        f"/api/v1/schedules/{draft_id}/shifts",
        json={
            "shift_type_id": str(mellemvagt_id),
            "employee_id": str(kh1.id),
            "starts_at": _cph_iso(vac_wed, time(10, 0)),
            "ends_at": _cph_iso(vac_wed, time(15, 0)),
            "break_minutes": 0,
        },
    )
    assert blocked_shift.status_code == 409
    assert any(
        w["rule_code"] == "SHIFT_CONFLICT" and w["severity"] == "BLOCKING"
        for w in blocked_shift.json()["warnings"]
    )
