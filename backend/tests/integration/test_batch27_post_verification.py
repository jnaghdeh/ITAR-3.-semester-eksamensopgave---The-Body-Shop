"""Integration tests for Batch 27 / Phase 23 post-verification refinements (T141–T145).

Verifies:
- T141: Min-1 competency validation, employee reactivation, permanent deletion of unused
  deactivated profiles, and archive + immediate work-email release when history exists (FR-001/003).
- T142: Employee-submitted UTILGAENGELIGHED starts as AFVENTER, notifies all active BUTIKSCHEF
  users with /fravaer link, supports manager GODKEND/AFVIS via /unavailability/{id}/review, and
  enforces BLOCKING shift conflicts once approved (FR-008/FR-017).
- T143: MIN_STAFFING_2 (>= 2 staff across open hours), SHIFT_TYPE_HOURS (Åbnevagt/Lukkevagt
  alignment with store hours), and concrete Danish violated rule reasons in 409 detail (FR-011/012).
- T145: Opening a chat thread automatically marks matching DIRECT_CHAT/GROUP_CHAT notifications
  as read so the bell unread_count drops immediately without touching unrelated alerts (FR-026).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
import pytest

from bodyshift.config import Settings
from tests.conftest import DEMO_EMAILS, create_direct_session_token

CPH = ZoneInfo("Europe/Copenhagen")


def _cph_iso(day: date, hour: int, minute: int = 0) -> str:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=CPH).isoformat()


def _lookup_employee_id(db_schema: Any, email: str) -> UUID:
    with db_schema.uow_factory() as uow:
        emp = uow.employees.get_by_email(email)
        assert emp is not None, f"Expected seeded employee {email!r}"
        return emp.id


@pytest.mark.asyncio
async def test_t141_competency_min_one_reactivate_delete_and_archive_email_release(
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: Any,
) -> None:
    """T141: Min-1 competency, reactivate, permanent delete (unused), archive + email release."""
    # 1. Creating an employee with empty competencies -> 422
    empty_comp = await manager_client.post(
        "/api/v1/employees",
        json={
            "full_name": "Uden Kompetence",
            "email": "uden.kompetence@bodyshift.dk",
            "role": "BUTIKSMEDARBEJDER",
            "contract_weekly_hours": 15.0,
            "hourly_wage_dkk": 155.0,
            "competencies": [],
        },
    )
    assert empty_comp.status_code == 422

    # 2. Create unused employee -> PATCH competencies: [] rejected with 422
    created_resp = await manager_client.post(
        "/api/v1/employees",
        json={
            "full_name": "Nadia Testprofil",
            "email": "nadia.reuse@bodyshift.dk",
            "role": "BUTIKSMEDARBEJDER",
            "contract_weekly_hours": 12.0,
            "hourly_wage_dkk": 150.0,
            "competencies": ["NYANSAT"],
        },
    )
    assert created_resp.status_code == 201, created_resp.text
    nadia_id = created_resp.json()["employee"]["id"]

    patch_empty = await manager_client.patch(
        f"/api/v1/employees/{nadia_id}",
        json={"competencies": []},
    )
    assert patch_empty.status_code == 422

    # RBAC: employee cannot reactivate or delete -> 403
    emp_react = await employee_client.post(f"/api/v1/employees/{nadia_id}/reactivate")
    assert emp_react.status_code == 403
    assert (await employee_client.delete(f"/api/v1/employees/{nadia_id}")).status_code == 403

    # Active employee cannot be deleted or reactivated -> 409
    assert (await manager_client.delete(f"/api/v1/employees/{nadia_id}")).status_code == 409
    assert (
        await manager_client.post(f"/api/v1/employees/{nadia_id}/reactivate")
    ).status_code == 409

    # 3. Deactivate -> reactivate -> deactivate again
    deact = await manager_client.post(f"/api/v1/employees/{nadia_id}/deactivate")
    assert deact.status_code == 200
    assert deact.json()["is_active"] is False

    react = await manager_client.post(f"/api/v1/employees/{nadia_id}/reactivate")
    assert react.status_code == 200
    assert react.json()["is_active"] is True
    assert react.json()["deactivated_at"] is None

    deact2 = await manager_client.post(f"/api/v1/employees/{nadia_id}/deactivate")
    assert deact2.status_code == 200

    # 4. Permanent delete on unused deactivated profile -> email immediately reusable
    del_unused = await manager_client.delete(f"/api/v1/employees/{nadia_id}")
    assert del_unused.status_code == 200, del_unused.text
    del_body = del_unused.json()
    assert del_body["deleted_permanently"] is True
    assert del_body["email_released"] is True
    assert del_body["employee"] is None

    recreated = await manager_client.post(
        "/api/v1/employees",
        json={
            "full_name": "Nadia Genoprettet",
            "email": "nadia.reuse@bodyshift.dk",
            "role": "BUTIKSMEDARBEJDER",
            "contract_weekly_hours": 15.0,
            "hourly_wage_dkk": 155.0,
            "competencies": ["ERFAREN"],
        },
    )
    assert recreated.status_code == 201, recreated.text
    nadia2_id = recreated.json()["employee"]["id"]

    # 5. Give Nadia #2 a historical shift -> deactivate -> DELETE archives & releases email
    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}
    past_day = date(2025, 11, 10)
    with db_schema.uow_factory() as uow:
        sched = uow.schedules.create_schedule(
            name="Historisk vagtplan T141",
            start_date=past_day,
            end_date=past_day,
            status="UDGIVET",
        )
        hist_shift = uow.schedules.create_shift(
            schedule_id=sched.id,
            shift_type_id=UUID(shift_types["MELLEMVAGT"]),
            employee_id=UUID(nadia2_id),
            local_date=past_day,
            starts_at=datetime(2025, 11, 10, 10, 0, tzinfo=CPH).astimezone(UTC),
            ends_at=datetime(2025, 11, 10, 15, 0, tzinfo=CPH).astimezone(UTC),
            break_minutes=0,
        )

    assert (
        await manager_client.post(f"/api/v1/employees/{nadia2_id}/deactivate")
    ).status_code == 200
    del_hist = await manager_client.delete(f"/api/v1/employees/{nadia2_id}")
    assert del_hist.status_code == 200, del_hist.text
    hist_body = del_hist.json()
    assert hist_body["deleted_permanently"] is False
    assert hist_body["email_released"] is True
    assert hist_body["employee"] is not None
    assert hist_body["employee"]["email"].endswith("@archived.bodyshift.local")

    # Historical shift remains intact in DB, while original work email can be reused immediately
    with db_schema.uow_factory() as uow:
        kept_shift = uow.schedules.get_shift(hist_shift.id)
        assert kept_shift is not None
        assert kept_shift.employee_id == UUID(nadia2_id)

    reused_again = await manager_client.post(
        "/api/v1/employees",
        json={
            "full_name": "Nadia Ny Konto",
            "email": "nadia.reuse@bodyshift.dk",
            "role": "BUTIKSMEDARBEJDER",
            "contract_weekly_hours": 15.0,
            "hourly_wage_dkk": 155.0,
            "competencies": ["ERFAREN"],
        },
    )
    assert reused_again.status_code == 201, reused_again.text


@pytest.mark.asyncio
async def test_t142_unavailability_manager_notification_and_review_workflow(
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: Any,
) -> None:
    """T142: Employee unavailability starts AFVENTER, alerts manager, and supports GODKEND/AFVIS."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])

    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    target_day = date(2027, 11, 8)  # Monday
    # 1. Freja submits UTILGAENGELIGHED -> status AFVENTER + manager notified linking to /fravaer
    sub = await employee_client.post(
        "/api/v1/unavailability",
        json={
            "record_type": "UTILGAENGELIGHED",
            "starts_at": _cph_iso(target_day, 10, 0),
            "ends_at": _cph_iso(target_day, 16, 0),
            "note": "Universitetsforelæsning",
        },
    )
    assert sub.status_code == 201, sub.text
    rec = sub.json()
    assert rec["status"] == "AFVENTER"

    with db_schema.uow_factory() as uow:
        anna_notifs = uow.notifications.list_for_employee(anna_id, limit=10)
        assert any(
            n.category == "CRITICAL_SHIFT"
            and n.link_path == "/fravaer"
            and "utilgængelighed" in n.title_da.lower()
            for n in anna_notifs
        )

    # 2. While AFVENTER, scheduling Freja emits non-blocking WARNING (201)
    sched = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "T142 Utilgængelighed Test",
                "start_date": target_day.isoformat(),
                "end_date": target_day.isoformat(),
            },
        )
    ).json()
    warn_shift = await manager_client.post(
        f"/api/v1/schedules/{sched['id']}/shifts",
        json={
            "shift_type_id": shift_types["MELLEMVAGT"],
            "employee_id": str(freja_id),
            "starts_at": _cph_iso(target_day, 11, 0),
            "ends_at": _cph_iso(target_day, 15, 0),
            "break_minutes": 0,
        },
    )
    assert warn_shift.status_code == 201
    assert any(
        w["rule_code"] == "SHIFT_CONFLICT" and w["severity"] == "WARNING"
        for w in warn_shift.json()["warnings"]
    )
    # Remove draft shift before manager approves so we test clean approval
    del_warn = await manager_client.delete(f"/api/v1/shifts/{warn_shift.json()['id']}")
    assert del_warn.status_code == 204

    # 3. Manager approves UTILGAENGELIGHED via /review -> GODKENDT + employee notified
    approved = await manager_client.post(
        f"/api/v1/unavailability/{rec['id']}/review",
        json={"decision": "GODKEND"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "GODKENDT"

    with db_schema.uow_factory() as uow:
        freja_notifs = uow.notifications.list_for_employee(freja_id, limit=10)
        assert any("utilgængelighed godkendt" in n.title_da.lower() for n in freja_notifs)

    # 4. Now scheduling Freja in that window is BLOCKED (409) with concrete detail
    blocked_shift = await manager_client.post(
        f"/api/v1/schedules/{sched['id']}/shifts",
        json={
            "shift_type_id": shift_types["MELLEMVAGT"],
            "employee_id": str(freja_id),
            "starts_at": _cph_iso(target_day, 11, 0),
            "ends_at": _cph_iso(target_day, 15, 0),
            "break_minutes": 0,
        },
    )
    assert blocked_shift.status_code == 409
    assert "utilgængelighed" in blocked_shift.json()["detail"].lower()

    # 5. Manager rejects a second UTILGAENGELIGHED -> AFVIST
    sub2 = await employee_client.post(
        "/api/v1/unavailability",
        json={
            "record_type": "UTILGAENGELIGHED",
            "starts_at": _cph_iso(target_day + timedelta(days=1), 10, 0),
            "ends_at": _cph_iso(target_day + timedelta(days=1), 15, 0),
            "note": "Privat aftale",
        },
    )
    assert sub2.status_code == 201
    rejected = await manager_client.post(
        f"/api/v1/unavailability/{sub2.json()['id']}/review",
        json={"decision": "AFVIS", "note": "Vi mangler hænder tirsdag"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "AFVIST"


@pytest.mark.asyncio
async def test_t143_shift_type_hours_min_staffing_2_and_concrete_409_detail(
    manager_client: httpx.AsyncClient,
    db_schema: Any,
) -> None:
    """T143: SHIFT_TYPE_HOURS blocks invalid Åbnevagt/Lukkevagt; MIN_STAFFING_2 blocks publish."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])

    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    day = date(2027, 11, 15)  # Monday, open 10:00-19:00
    sched = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "T143 Regler Test",
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
            },
        )
    ).json()
    sched_id = sched["id"]

    # 1. Åbnevagt starting 12:00 (store opens 10:00) -> 409 SHIFT_TYPE_HOURS + concrete detail
    bad_open = await manager_client.post(
        f"/api/v1/schedules/{sched_id}/shifts",
        json={
            "shift_type_id": shift_types["AABNEVAGT"],
            "employee_id": str(anna_id),
            "starts_at": _cph_iso(day, 12, 0),
            "ends_at": _cph_iso(day, 17, 0),
            "break_minutes": 0,
        },
    )
    assert bad_open.status_code == 409
    bad_open_body = bad_open.json()
    assert any(w["rule_code"] == "SHIFT_TYPE_HOURS" for w in bad_open_body["warnings"])
    assert "åbnevagt" in bad_open_body["detail"].lower()
    assert "10:00" in bad_open_body["detail"]

    # 2. Lukkevagt ending 15:00 (store closes 19:00) -> 409 SHIFT_TYPE_HOURS + concrete detail
    bad_close = await manager_client.post(
        f"/api/v1/schedules/{sched_id}/shifts",
        json={
            "shift_type_id": shift_types["LUKKEVAGT"],
            "employee_id": str(anna_id),
            "starts_at": _cph_iso(day, 10, 0),
            "ends_at": _cph_iso(day, 15, 0),
            "break_minutes": 0,
        },
    )
    assert bad_close.status_code == 409
    bad_close_body = bad_close.json()
    assert any(w["rule_code"] == "SHIFT_TYPE_HOURS" for w in bad_close_body["warnings"])
    assert "lukkevagt" in bad_close_body["detail"].lower()
    assert "19:00" in bad_close_body["detail"]

    # 3. Single valid Åbnevagt 10:00-19:00 for Anna -> 201 WARNING (MIN_STAFFING_2),
    #    then /publish -> 409 BLOCKING MIN_STAFFING_2 with concrete detail
    one_shift = await manager_client.post(
        f"/api/v1/schedules/{sched_id}/shifts",
        json={
            "shift_type_id": shift_types["AABNEVAGT"],
            "employee_id": str(anna_id),
            "starts_at": _cph_iso(day, 10, 0),
            "ends_at": _cph_iso(day, 19, 0),
            "break_minutes": 30,
        },
    )
    assert one_shift.status_code == 201
    assert any(
        w["rule_code"] == "MIN_STAFFING_2" and w["severity"] == "WARNING"
        for w in one_shift.json()["warnings"]
    )

    pub_blocked = await manager_client.post(f"/api/v1/schedules/{sched_id}/publish")
    assert pub_blocked.status_code == 409
    pub_body = pub_blocked.json()
    assert any(
        w["rule_code"] == "MIN_STAFFING_2" and w["severity"] == "BLOCKING" and w["can_override"]
        for w in pub_body["warnings"]
    )
    assert "mindst 2 medarbejdere" in pub_body["detail"].lower()

    # 4. Adding 2nd colleague (Freja 10:00-19:00) resolves MIN_STAFFING_2 -> /publish 200 OK
    second = await manager_client.post(
        f"/api/v1/schedules/{sched_id}/shifts",
        json={
            "shift_type_id": shift_types["LUKKEVAGT"],
            "employee_id": str(freja_id),
            "starts_at": _cph_iso(day, 10, 0),
            "ends_at": _cph_iso(day, 19, 0),
            "break_minutes": 30,
        },
    )
    assert second.status_code == 201
    assert second.json()["warnings"] == []

    pub_ok = await manager_client.post(f"/api/v1/schedules/{sched_id}/publish")
    assert pub_ok.status_code == 200


@pytest.mark.asyncio
async def test_t145_opening_chat_thread_syncs_notification_bell_unread_count(
    started_app: Any,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: Any,
    test_settings: Settings,
) -> None:
    """T145: Opening a chat thread automatically marks matching chat notifications read."""
    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])
    jasmina_token = create_direct_session_token(db_schema.uow_factory, DEMO_EMAILS["jasmina"])

    transport = httpx.ASGITransport(app=started_app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
        cookies={test_settings.session_cookie_name: jasmina_token},
    ) as jasmina_client:
        baseline = (await jasmina_client.get("/api/v1/notifications")).json()["unread_count"]

        # Manager opens a 1-to-1 chat with Jasmina and sends a message -> unread_count +1
        dm_resp = await manager_client.post(
            "/api/v1/chat/threads",
            json={"thread_type": "DIRECT_1_TO_1", "other_employee_id": str(jasmina_id)},
        )
        assert dm_resp.status_code == 200
        dm_id = dm_resp.json()["id"]

        msg_resp = await manager_client.post(
            f"/api/v1/chat/threads/{dm_id}/messages",
            json={"body": "Hej Jasmina, tjek lige denne besked!"},
        )
        assert msg_resp.status_code == 201

        before_read = (await jasmina_client.get("/api/v1/notifications")).json()
        assert before_read["unread_count"] == baseline + 1

        # Jasmina opens the thread (GET messages) -> unread_count returns to baseline!
        msgs_resp = await jasmina_client.get(f"/api/v1/chat/threads/{dm_id}/messages")
        assert msgs_resp.status_code == 200

        after_read = (await jasmina_client.get("/api/v1/notifications")).json()
        assert after_read["unread_count"] == baseline


@pytest.mark.asyncio
async def test_t149_chat_threads_return_last_message_preview(
    started_app: Any,
    manager_client: httpx.AsyncClient,
    db_schema: Any,
    test_settings: Settings,
) -> None:
    """T149: Chat thread list returns the newest message snippet (`last_message`)."""
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    freja_token = create_direct_session_token(db_schema.uow_factory, DEMO_EMAILS["freja"])

    dm_resp = await manager_client.post(
        "/api/v1/chat/threads",
        json={"thread_type": "DIRECT_1_TO_1", "other_employee_id": str(freja_id)},
    )
    assert dm_resp.status_code == 200
    dm_id = dm_resp.json()["id"]

    msg_body = "Hej Freja, kan du lige tjekke næste uges åbnevagt?"
    send_resp = await manager_client.post(
        f"/api/v1/chat/threads/{dm_id}/messages",
        json={"body": msg_body},
    )
    assert send_resp.status_code == 201

    transport = httpx.ASGITransport(app=started_app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
        cookies={test_settings.session_cookie_name: freja_token},
    ) as freja_client:
        threads_resp = await freja_client.get("/api/v1/chat/threads")
        assert threads_resp.status_code == 200
        dm_thread = next(t for t in threads_resp.json() if t["id"] == dm_id)
        assert dm_thread["last_message"] is not None
        assert dm_thread["last_message"]["body"] == msg_body
        assert dm_thread["last_message"]["sender_name"] == "Anna Jacobsen"


@pytest.mark.asyncio
async def test_t151_open_shift_post_notifies_eligible_and_blocks_non_keyholder_claim(
    started_app: Any,
    manager_client: httpx.AsyncClient,
    db_schema: Any,
    test_settings: Settings,
) -> None:
    """T151: Posting LEDIG_VAGT notifies eligible staff & blocks non-keyholder Åbnevagt claim."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    maja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["maja"])
    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])
    sofie_id = _lookup_employee_id(db_schema, DEMO_EMAILS["sofie"])

    # Create a dedicated free keyholder so we can verify targeted open-shift notifications
    create_kh = await manager_client.post(
        "/api/v1/employees",
        json={
            "full_name": "Laura Nøglebærer",
            "email": "laura.t151@bodyshift.dk",
            "role": "BUTIKSMEDARBEJDER",
            "contract_weekly_hours": 25,
            "hourly_wage_dkk": 175,
            "competencies": ["AABNE_LUKKEANSVARLIG", "ERFAREN"],
        },
    )
    assert create_kh.status_code == 201
    laura_id = UUID(create_kh.json()["employee"]["id"])

    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    day = date(2027, 11, 22)  # Monday, open 10:00-19:00
    sched = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "T151 Open Shift Test",
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
            },
        )
    ).json()
    sched_id = sched["id"]

    # Anna works VAREOPFYLDNING 08:00-12:00 (overlaps 10:00-10:30 opening window!)
    # Maja works AABNEVAGT 09:45-15:45; Jasmina works LUKKEVAGT 13:15-19:15;
    # Freja works MELLEMVAGT 10:00-19:00 so MIN_STAFFING_2 is fully covered.
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    for st_code, emp_id, s_hm, e_hm, brk in (
        ("VAREOPFYLDNING", anna_id, (8, 0), (12, 0), 0),
        ("AABNEVAGT", maja_id, (9, 45), (15, 45), 30),
        ("LUKKEVAGT", jasmina_id, (13, 15), (19, 15), 30),
        ("MELLEMVAGT", freja_id, (10, 0), (19, 0), 30),
    ):
        res = await manager_client.post(
            f"/api/v1/schedules/{sched_id}/shifts",
            json={
                "shift_type_id": shift_types[st_code],
                "employee_id": str(emp_id),
                "starts_at": _cph_iso(day, s_hm[0], s_hm[1]),
                "ends_at": _cph_iso(day, e_hm[0], e_hm[1]),
                "break_minutes": brk,
            },
        )
        assert res.status_code == 201
        if st_code == "AABNEVAGT":
            maja_shift_id = res.json()["id"]

    assert (await manager_client.post(f"/api/v1/schedules/{sched_id}/publish")).status_code == 200

    with db_schema.uow_factory() as uow:
        laura_before = len(uow.notifications.list_for_employee(laura_id, limit=50))
        sofie_before = len(uow.notifications.list_for_employee(sofie_id, limit=50))

    maja_token = create_direct_session_token(db_schema.uow_factory, DEMO_EMAILS["maja"])
    sofie_token = create_direct_session_token(db_schema.uow_factory, DEMO_EMAILS["sofie"])

    transport = httpx.ASGITransport(app=started_app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
        cookies={test_settings.session_cookie_name: maja_token},
    ) as maja_client:
        post_open = await maja_client.post(f"/api/v1/shifts/{maja_shift_id}/post-open")
        assert post_open.status_code == 200
        assert post_open.json()["open_status"] == "LEDIG_VAGT"

    # Eligible keyholder Laura MUST receive notification; ineligible NYANSAT Sofie MUST NOT
    with db_schema.uow_factory() as uow:
        laura_notifs = uow.notifications.list_for_employee(laura_id, limit=50)
        assert len(laura_notifs) == laura_before + 1
        assert any(
            n.category == "SWAP_AND_SICK" and "ledig vagt" in n.title_da.lower()
            for n in laura_notifs
        )
        sofie_notifs = uow.notifications.list_for_employee(sofie_id, limit=50)
        assert len(sofie_notifs) == sofie_before

    # Even though Anna's Vareopfyldning overlaps 10:00-10:30, Sofie (NYANSAT) MUST be blocked
    # from claiming Maja's AABNEVAGT both in /shifts/open and on POST /swap-requests
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
        cookies={test_settings.session_cookie_name: sofie_token},
    ) as sofie_client:
        open_list = (await sofie_client.get("/api/v1/shifts/open")).json()
        entry = next(item for item in open_list if item["shift"]["id"] == maja_shift_id)
        assert entry["is_eligible"] is False
        assert any("åbne-/lukkeansvarlig" in r.lower() for r in entry["ineligible_reasons_da"])

        claim_attempt = await sofie_client.post(
            "/api/v1/swap-requests",
            json={
                "request_type": "OPEN_SHIFT_CLAIM",
                "source_shift_id": maja_shift_id,
            },
        )
        assert claim_attempt.status_code == 409
        assert claim_attempt.json()["code"] == "COMPLIANCE_VIOLATION"


@pytest.mark.asyncio
async def test_t152_strict_shift_type_hours_api_rejects_1015_open_and_1845_close(
    manager_client: httpx.AsyncClient,
    db_schema: Any,
) -> None:
    """T152: API blocks Åbnevagt starting 10:15 (> 10:00) and Lukkevagt ending 18:45 (< 19:00)."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    day = date(2027, 11, 23)  # Tuesday, open 10:00-19:00
    sched = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "T152 Strict Hours",
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
            },
        )
    ).json()
    sched_id = sched["id"]

    # Åbnevagt 10:15-16:15 -> 409 SHIFT_TYPE_HOURS (must start <= 10:00)
    late_open = await manager_client.post(
        f"/api/v1/schedules/{sched_id}/shifts",
        json={
            "shift_type_id": shift_types["AABNEVAGT"],
            "employee_id": str(anna_id),
            "starts_at": _cph_iso(day, 10, 15),
            "ends_at": _cph_iso(day, 16, 15),
            "break_minutes": 30,
        },
    )
    assert late_open.status_code == 409
    assert any(w["rule_code"] == "SHIFT_TYPE_HOURS" for w in late_open.json()["warnings"])
    assert "senest kl. 10:00" in late_open.json()["detail"].lower()

    # Lukkevagt 12:45-18:45 -> 409 SHIFT_TYPE_HOURS (must end >= 19:00)
    early_close = await manager_client.post(
        f"/api/v1/schedules/{sched_id}/shifts",
        json={
            "shift_type_id": shift_types["LUKKEVAGT"],
            "employee_id": str(anna_id),
            "starts_at": _cph_iso(day, 12, 45),
            "ends_at": _cph_iso(day, 18, 45),
            "break_minutes": 30,
        },
    )
    assert early_close.status_code == 409
    assert any(w["rule_code"] == "SHIFT_TYPE_HOURS" for w in early_close.json()["warnings"])
    assert "tidligst kl. 19:00" in early_close.json()["detail"].lower()

    # Valid Åbnevagt 09:45-15:45 -> 201 Created
    valid_open = await manager_client.post(
        f"/api/v1/schedules/{sched_id}/shifts",
        json={
            "shift_type_id": shift_types["AABNEVAGT"],
            "employee_id": str(anna_id),
            "starts_at": _cph_iso(day, 9, 45),
            "ends_at": _cph_iso(day, 15, 45),
            "break_minutes": 30,
        },
    )
    assert valid_open.status_code == 201
