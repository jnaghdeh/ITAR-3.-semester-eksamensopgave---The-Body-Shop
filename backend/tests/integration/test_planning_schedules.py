"""Integration tests for US-03 planning periods & unavailability deadlines (T038).

Verifies:
- Planning period creation (Butikschef only) dispatching CRITICAL_SHIFT deadline notifications
  exclusively to active staff
- Employee pre-deadline submission (UTILGAENGELIGHED -> REGISTRERET, FERIEOENSKE -> AFVENTER),
  self-service edit (PATCH), withdrawal (DELETE), and ownership isolation (403)
- Server-side post-deadline 403 DEADLINE_PASSED lock for employees both when linked to a
  past-deadline period AND when omitting `planning_period_id=None` on overlapping dates
- Manager post-deadline entry, edit, and deletion on an employee's behalf (`recorded_by`).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

from bodyshift.business.rules.danish_holidays import is_closed_danish_holiday, is_new_years_eve
from tests.conftest import DEMO_EMAILS
from tests.conftest import TestDatabaseHandle as DbHandle

CPH = ZoneInfo("Europe/Copenhagen")


def _next_open_weekday(min_days_ahead: int) -> date:
    """Return a non-holiday Mon-Fri date at least `min_days_ahead` days from today in CPH."""
    cursor = datetime.now(CPH).date() + timedelta(days=min_days_ahead)
    while cursor.weekday() >= 5 or is_closed_danish_holiday(cursor) or is_new_years_eve(cursor):
        cursor += timedelta(days=1)
    return cursor


def _cph_iso(day: date, hour: int, minute: int = 0) -> str:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=CPH).isoformat()


def _lookup_employee_id(db_schema: DbHandle, email: str) -> UUID:
    with db_schema.uow_factory() as uow:
        emp = uow.employees.get_by_email(email)
        assert emp is not None, f"Expected seeded employee {email!r}"
        return emp.id


@pytest.mark.asyncio
async def test_planning_period_creation_notifies_only_active_staff_and_enforces_rbac(
    async_client: httpx.AsyncClient,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """FR-007: Opening a planning period notifies all active staff; employees get 403."""
    future_deadline = (datetime.now(UTC) + timedelta(days=10)).replace(microsecond=0)
    payload = {
        "name": "Marts 2027",
        "start_date": "2027-03-01",
        "end_date": "2027-03-31",
        "wish_deadline_at": future_deadline.isoformat(),
    }

    # Unauthenticated -> 401; Butiksmedarbejder -> 403
    assert (await async_client.get("/api/v1/planning-periods")).status_code == 401
    assert (await async_client.post("/api/v1/planning-periods", json=payload)).status_code == 401
    emp_post = await employee_client.post("/api/v1/planning-periods", json=payload)
    assert emp_post.status_code == 403
    assert emp_post.json()["code"] == "FORBIDDEN_ROLE"

    # Deactivate Sofie first so we verify deactivated employees do NOT get deadline notifications
    sofie_id = _lookup_employee_id(db_schema, DEMO_EMAILS["sofie"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    deact_sofie = await manager_client.post(f"/api/v1/employees/{sofie_id}/deactivate")
    assert deact_sofie.status_code == 200

    # Create planning period as Butikschef
    create_res = await manager_client.post("/api/v1/planning-periods", json=payload)
    assert create_res.status_code == 201
    period = create_res.json()
    assert period["name"] == "Marts 2027"
    assert period["status"] == "OPEN_FOR_WISHES"

    # Both manager and employee can list the new period
    list_res = await employee_client.get("/api/v1/planning-periods")
    assert list_res.status_code == 200
    assert any(p["id"] == period["id"] for p in list_res.json())

    # Active employees (e.g. Freja) received a CRITICAL_SHIFT deadline notification; Sofie did not
    with db_schema.uow_factory() as uow:
        freja_notifs = uow.notifications.list_for_employee(freja_id, limit=20)
        assert any(
            n.category == "CRITICAL_SHIFT"
            and "Marts 2027" in n.title_da
            and n.link_path == "/utilgaengelighed"
            for n in freja_notifs
        )

        sofie_notifs = uow.notifications.list_for_employee(sofie_id, limit=20)
        assert not any("Marts 2027" in n.title_da for n in sofie_notifs)


@pytest.mark.asyncio
async def test_pre_deadline_unavailability_submission_edit_withdrawal_and_ownership(
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """US-03: Employee submits, edits, and withdraws unavailability/vacation wishes pre-deadline."""
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])

    future_deadline = (datetime.now(UTC) + timedelta(days=14)).replace(microsecond=0)
    period_res = await manager_client.post(
        "/api/v1/planning-periods",
        json={
            "name": "April 2027",
            "start_date": "2027-04-01",
            "end_date": "2027-04-30",
            "wish_deadline_at": future_deadline.isoformat(),
        },
    )
    assert period_res.status_code == 201
    period_id = period_res.json()["id"]

    # Freja submits CBS exam unavailability (passing jasmina_id is ignored/forced to Freja)
    create_unavail = await employee_client.post(
        "/api/v1/unavailability",
        json={
            "employee_id": str(jasmina_id),
            "planning_period_id": period_id,
            "record_type": "UTILGAENGELIGHED",
            "starts_at": "2027-04-10T08:00:00+02:00",
            "ends_at": "2027-04-10T16:00:00+02:00",
            "note": "CBS eksamen",
        },
    )
    assert create_unavail.status_code == 201
    rec = create_unavail.json()
    assert rec["employee_id"] == str(freja_id)
    assert rec["recorded_by"] == str(freja_id)
    assert rec["status"] == "AFVENTER"
    assert rec["note"] == "CBS eksamen"

    # Freja submits a vacation wish -> status AFVENTER
    create_vac = await employee_client.post(
        "/api/v1/unavailability",
        json={
            "planning_period_id": period_id,
            "record_type": "FERIEOENSKE",
            "starts_at": "2027-04-20T00:00:00+02:00",
            "ends_at": "2027-04-22T23:59:00+02:00",
            "note": "Forlænget weekend",
        },
    )
    assert create_vac.status_code == 201
    vac = create_vac.json()
    assert vac["status"] == "AFVENTER"

    # Manager creates a record for Jasmina -> Freja cannot see or edit Jasmina's record
    mgr_jasmina = await manager_client.post(
        "/api/v1/unavailability",
        json={
            "employee_id": str(jasmina_id),
            "planning_period_id": period_id,
            "record_type": "UTILGAENGELIGHED",
            "starts_at": "2027-04-15T09:00:00+02:00",
            "ends_at": "2027-04-15T15:00:00+02:00",
            "note": "Tandlæge",
        },
    )
    assert mgr_jasmina.status_code == 201
    jasmina_rec_id = mgr_jasmina.json()["id"]

    # Manager sees all records for the period; Freja sees only her own
    mgr_list = await manager_client.get(
        "/api/v1/unavailability",
        params={"planning_period_id": period_id},
    )
    assert mgr_list.status_code == 200
    assert len(mgr_list.json()) == 3
    assert all(item["employee_name"] for item in mgr_list.json())

    emp_list = await employee_client.get(
        "/api/v1/unavailability",
        params={"planning_period_id": period_id},
    )
    assert emp_list.status_code == 200
    assert len(emp_list.json()) == 2
    assert all(item["employee_id"] == str(freja_id) for item in emp_list.json())

    # Ownership guard: Freja cannot edit or delete Jasmina's record -> 403
    assert (
        await employee_client.patch(
            f"/api/v1/unavailability/{jasmina_rec_id}",
            json={"note": "Forsøg på ændring"},
        )
    ).status_code == 403
    assert (
        await employee_client.delete(f"/api/v1/unavailability/{jasmina_rec_id}")
    ).status_code == 403

    # Freja edits her own pre-deadline record -> 200
    patch_res = await employee_client.patch(
        f"/api/v1/unavailability/{rec['id']}",
        json={
            "ends_at": "2027-04-10T18:00:00+02:00",
            "note": "CBS mundtlig eksamen",
        },
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["note"] == "CBS mundtlig eksamen"

    # Freja withdraws her vacation wish pre-deadline -> 204
    del_res = await employee_client.delete(f"/api/v1/unavailability/{vac['id']}")
    assert del_res.status_code == 204

    emp_list_after = await employee_client.get(
        "/api/v1/unavailability",
        params={"planning_period_id": period_id},
    )
    assert len(emp_list_after.json()) == 1


@pytest.mark.asyncio
async def test_post_deadline_lock_blocks_employee_and_null_bypass_while_manager_succeeds(
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """FR-008: Past deadline rejects employee create/edit/delete (even with planning_period_id=None)
    with 403 Danish guidance, while Butikschef can record/edit/delete on the employee's behalf.
    """
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])

    # 1. Create an open period so Freja can create a record, then expire its deadline
    open_deadline = (datetime.now(UTC) + timedelta(hours=2)).replace(microsecond=0)
    period_res = await manager_client.post(
        "/api/v1/planning-periods",
        json={
            "name": "Maj 2027",
            "start_date": "2027-05-01",
            "end_date": "2027-05-31",
            "wish_deadline_at": open_deadline.isoformat(),
        },
    )
    assert period_res.status_code == 201
    period_id = UUID(period_res.json()["id"])

    pre_rec_res = await employee_client.post(
        "/api/v1/unavailability",
        json={
            "planning_period_id": str(period_id),
            "record_type": "UTILGAENGELIGHED",
            "starts_at": "2027-05-05T10:00:00+02:00",
            "ends_at": "2027-05-05T14:00:00+02:00",
            "note": "Indmeldt før deadline",
        },
    )
    assert pre_rec_res.status_code == 201
    existing_rec_id = pre_rec_res.json()["id"]

    # Advance past the deadline (simulate submission race / expired deadline in PostgreSQL)
    past_deadline = datetime.now(UTC) - timedelta(minutes=5)
    with db_schema.uow_factory() as uow, uow.conn.cursor() as cur:
        cur.execute(
            "UPDATE planning_periods SET wish_deadline_at = %s WHERE id = %s",
            (past_deadline, period_id),
        )

    # Employee attempting to submit WITH planning_period_id -> 403 DEADLINE_PASSED + Danish guidance
    blocked_linked = await employee_client.post(
        "/api/v1/unavailability",
        json={
            "planning_period_id": str(period_id),
            "record_type": "UTILGAENGELIGHED",
            "starts_at": "2027-05-12T08:00:00+02:00",
            "ends_at": "2027-05-12T16:00:00+02:00",
            "note": "For sen indmelding",
        },
    )
    assert blocked_linked.status_code == 403
    assert blocked_linked.json()["code"] == "DEADLINE_PASSED"
    assert "butikschef" in blocked_linked.json()["detail"].lower()

    # Anti-bypass: submitting with planning_period_id=None on overlapping dates -> 403
    blocked_null_bypass = await employee_client.post(
        "/api/v1/unavailability",
        json={
            "planning_period_id": None,
            "record_type": "FERIEOENSKE",
            "starts_at": "2027-05-18T00:00:00+02:00",
            "ends_at": "2027-05-19T23:59:00+02:00",
            "note": "Forsøg uden planning_period_id",
        },
    )
    assert blocked_null_bypass.status_code == 403
    assert blocked_null_bypass.json()["code"] == "DEADLINE_PASSED"
    assert "butikschef" in blocked_null_bypass.json()["detail"].lower()

    # Employee attempting to PATCH or DELETE existing record after deadline -> 403 DEADLINE_PASSED
    blocked_patch = await employee_client.patch(
        f"/api/v1/unavailability/{existing_rec_id}",
        json={"note": "Sen redigering"},
    )
    assert blocked_patch.status_code == 403
    assert blocked_patch.json()["code"] == "DEADLINE_PASSED"

    blocked_delete = await employee_client.delete(f"/api/v1/unavailability/{existing_rec_id}")
    assert blocked_delete.status_code == 403
    assert blocked_delete.json()["code"] == "DEADLINE_PASSED"

    # Manager (Anna) CAN record agreed late change on Freja's behalf post-deadline
    mgr_late_create = await manager_client.post(
        "/api/v1/unavailability",
        json={
            "employee_id": str(freja_id),
            "planning_period_id": str(period_id),
            "record_type": "UTILGAENGELIGHED",
            "starts_at": "2027-05-22T09:00:00+02:00",
            "ends_at": "2027-05-22T17:00:00+02:00",
            "note": "Aftalt med Anna efter deadline",
        },
    )
    assert mgr_late_create.status_code == 201
    late_rec = mgr_late_create.json()
    assert late_rec["employee_id"] == str(freja_id)
    assert late_rec["recorded_by"] == str(anna_id)
    assert late_rec["status"] == "REGISTRERET"

    # Manager CAN also edit and delete records after deadline
    mgr_late_patch = await manager_client.patch(
        f"/api/v1/unavailability/{late_rec['id']}",
        json={"note": "Opdateret af Anna"},
    )
    assert mgr_late_patch.status_code == 200
    assert mgr_late_patch.json()["note"] == "Opdateret af Anna"

    mgr_late_delete = await manager_client.delete(f"/api/v1/unavailability/{late_rec['id']}")
    assert mgr_late_delete.status_code == 204


# =============================================================================
# US-04 Draft Schedules, Shift CRUD, Zero Notifications & Gap Detection (T046)
# =============================================================================


@pytest.mark.asyncio
async def test_draft_schedule_crud_hidden_from_employees_zero_notifications_and_gaps(
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """US-04: KLADDE CRUD emits zero notifications, is hidden/403 for employees, reports gaps."""
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])

    # Count notifications before draft editing begins
    with db_schema.uow_factory() as uow, uow.conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS cnt FROM notifications")
        notif_count_before = int(cur.fetchone()["cnt"])

    # Lookup seeded shift types
    settings_res = await manager_client.get("/api/v1/store-settings")
    assert settings_res.status_code == 200
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    # Employee cannot create a schedule -> 403
    emp_create = await employee_client.post(
        "/api/v1/schedules",
        json={
            "name": "Uautoriseret kladde",
            "start_date": "2027-06-07",
            "end_date": "2027-06-08",
        },
    )
    assert emp_create.status_code == 403

    # Manager creates a 2-day draft schedule (Mon 2027-06-07 & Tue 2027-06-08, open 10:00-19:00)
    sched_res = await manager_client.post(
        "/api/v1/schedules",
        json={
            "name": "Vagtplan Juni Test",
            "start_date": "2027-06-07",
            "end_date": "2027-06-08",
        },
    )
    assert sched_res.status_code == 201
    sched = sched_res.json()
    assert sched["status"] == "KLADDE"
    schedule_id = sched["id"]

    # Draft schedule is invisible to employees in GET /schedules and returns 403 on detail
    emp_list = await employee_client.get("/api/v1/schedules")
    assert emp_list.status_code == 200
    assert all(item["status"] == "UDGIVET" for item in emp_list.json())
    assert not any(item["id"] == schedule_id for item in emp_list.json())

    emp_detail = await employee_client.get(f"/api/v1/schedules/{schedule_id}")
    assert emp_detail.status_code == 403
    assert emp_detail.json()["code"] == "FORBIDDEN_DRAFT"

    # Manager creates a shift for Freja (ERFAREN, NOT keyholder) covering 10:00-19:00 on 2027-06-07
    shift_res = await manager_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json={
            "shift_type_id": shift_types["AABNEVAGT"],
            "employee_id": str(freja_id),
            "starts_at": "2027-06-07T10:00:00+02:00",
            "ends_at": "2027-06-07T19:00:00+02:00",
            "break_minutes": 30,
            "notes": "Testvagt i kladde",
        },
    )
    assert shift_res.status_code == 201
    shift = shift_res.json()
    assert shift["local_date"] == "2027-06-07"
    assert shift["shift_type_code"] == "AABNEVAGT"
    assert shift["employee"]["id"] == str(freja_id)
    assert "hourly_wage_dkk" not in shift["employee"]

    # Inspect schedule detail gaps:
    # - 2027-06-07: covered 10-19 by Freja (non-keyholder) -> MISSING_KEYHOLDER at open & close
    # - 2027-06-08: empty -> ZERO_COVERAGE 10:00-19:00
    detail_res = await manager_client.get(f"/api/v1/schedules/{schedule_id}")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    mon_gaps = [g for g in detail["coverage_gaps"] if g["local_date"] == "2027-06-07"]
    tue_gaps = [g for g in detail["coverage_gaps"] if g["local_date"] == "2027-06-08"]
    assert [g["gap_type"] for g in mon_gaps] == ["MISSING_KEYHOLDER", "MISSING_KEYHOLDER"]
    assert len(tue_gaps) == 1
    assert tue_gaps[0]["gap_type"] == "ZERO_COVERAGE"
    assert (tue_gaps[0]["gap_start"], tue_gaps[0]["gap_end"]) == ("10:00", "19:00")

    # Reassign shift to Anna (keyholder) via PATCH -> Monday gaps disappear completely!
    patch_res = await manager_client.patch(
        f"/api/v1/shifts/{shift['id']}",
        json={
            "shift_type_id": shift_types["AABNEVAGT"],
            "employee_id": str(anna_id),
            "starts_at": "2027-06-07T10:00:00+02:00",
            "ends_at": "2027-06-07T19:00:00+02:00",
            "break_minutes": 30,
            "notes": "Opdateret til nøglebærer",
        },
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["version"] == 2

    detail_after_patch = (await manager_client.get(f"/api/v1/schedules/{schedule_id}")).json()
    assert [g for g in detail_after_patch["coverage_gaps"] if g["local_date"] == "2027-06-07"] == []

    # Delete shift works cleanly (204)
    del_res = await manager_client.delete(f"/api/v1/shifts/{shift['id']}")
    assert del_res.status_code == 204

    # Verify ZERO notifications were created during draft schedule & shift CRUD
    with db_schema.uow_factory() as uow, uow.conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS cnt FROM notifications")
        notif_count_after = int(cur.fetchone()["cnt"])
    assert notif_count_after == notif_count_before


@pytest.mark.asyncio
async def test_delete_shift_with_linked_time_entry_returns_409_conflict(
    manager_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """FR-013 / T043: Deleting a shift linked to a time_entry returns Danish 409 Conflict."""
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_type_id = settings_res.json()["shift_types"][0]["id"]

    sched_res = await manager_client.post(
        "/api/v1/schedules",
        json={
            "name": "Restrict Delete Test",
            "start_date": "2027-07-01",
            "end_date": "2027-07-07",
        },
    )
    assert sched_res.status_code == 201
    shift_res = await manager_client.post(
        f"/api/v1/schedules/{sched_res.json()['id']}/shifts",
        json={
            "shift_type_id": shift_type_id,
            "employee_id": str(freja_id),
            "starts_at": "2027-07-02T10:00:00+02:00",
            "ends_at": "2027-07-02T16:00:00+02:00",
            "break_minutes": 30,
        },
    )
    assert shift_res.status_code == 201
    linked_shift_id = UUID(shift_res.json()["id"])

    with db_schema.uow_factory() as uow, uow.conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO time_entries (
                employee_id, shift_id, pay_period, clock_in_at, clock_out_at,
                break_minutes, status, approval_source, approved_at
            )
            VALUES (
                %s, %s, '2027-07',
                '2027-07-02T08:00:00Z', '2027-07-02T14:00:00Z',
                30, 'GODKENDT', 'AUTO_WITHIN_5M', NOW()
            )
            """,
            (freja_id, linked_shift_id),
        )

    res = await manager_client.delete(f"/api/v1/shifts/{linked_shift_id}")
    assert res.status_code == 409
    assert res.json()["code"] == "SHIFT_DELETE_RESTRICTED"
    assert "timeregistreringer" in res.json()["detail"].lower()


# =============================================================================
# US-05 Real-Time Compliance Validation, 409 Blocking & Emergency Overrides (T055)
# =============================================================================


@pytest.mark.asyncio
async def test_us05_validate_endpoint_rbac_and_kladde_warning_vs_blocking_escalation(
    async_client: httpx.AsyncClient,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """T055: Incremental KLADDE save returns non-blocking WARNING; /validate flags BLOCKING."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])

    settings_res = await manager_client.get("/api/v1/store-settings")
    assert settings_res.status_code == 200
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    # Create a 1-day KLADDE schedule (Mon 2027-08-02, open 10:00-19:00)
    sched_res = await manager_client.post(
        "/api/v1/schedules",
        json={
            "name": "Regelkontrol Test Aug 2027",
            "start_date": "2027-08-02",
            "end_date": "2027-08-02",
        },
    )
    assert sched_res.status_code == 201
    schedule_id = sched_res.json()["id"]

    # RBAC & 404 checks on POST /api/v1/schedules/{schedule_id}/validate
    assert (await async_client.post(f"/api/v1/schedules/{schedule_id}/validate")).status_code == 401
    emp_val = await employee_client.post(f"/api/v1/schedules/{schedule_id}/validate")
    assert emp_val.status_code == 403
    assert emp_val.json()["code"] == "FORBIDDEN_ROLE"
    assert (await manager_client.post(f"/api/v1/schedules/{uuid4()}/validate")).status_code == 404

    # 1. Incremental KLADDE shift for Freja (non-keyholder) -> 201 with non-blocking WARNINGs
    create_res = await manager_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json={
            "shift_type_id": shift_types["AABNEVAGT"],
            "employee_id": str(freja_id),
            "starts_at": "2027-08-02T10:00:00+02:00",
            "ends_at": "2027-08-02T19:00:00+02:00",
            "break_minutes": 30,
        },
    )
    assert create_res.status_code == 201
    shift = create_res.json()
    assert len(shift["warnings"]) == 3
    assert {w["rule_code"] for w in shift["warnings"]} == {
        "KEYHOLDER_COVERAGE",
        "MIN_STAFFING_2",
    }
    assert all(w["severity"] == "WARNING" for w in shift["warnings"])

    # 2. Full schedule validation escalates missing keyholder & min staffing to BLOCKING
    val_fail = await manager_client.post(f"/api/v1/schedules/{schedule_id}/validate")
    assert val_fail.status_code == 200
    report_fail = val_fail.json()
    assert report_fail["schedule_id"] == schedule_id
    assert report_fail["is_valid"] is False
    kh_blocks = [
        w
        for w in report_fail["warnings"]
        if w["rule_code"] == "KEYHOLDER_COVERAGE" and w["severity"] == "BLOCKING"
    ]
    assert len(kh_blocks) == 2
    assert any(
        w["rule_code"] == "MIN_STAFFING_2" and w["severity"] == "BLOCKING"
        for w in report_fail["warnings"]
    )
    assert [g["gap_type"] for g in report_fail["coverage_gaps"]] == [
        "MISSING_KEYHOLDER",
        "MISSING_KEYHOLDER",
    ]

    # 3. Assign keyholder (Anna) + 2nd colleague (Freja) -> /validate returns is_valid=True
    patch_res = await manager_client.patch(
        f"/api/v1/shifts/{shift['id']}",
        json={
            "shift_type_id": shift_types["AABNEVAGT"],
            "employee_id": str(anna_id),
            "starts_at": "2027-08-02T10:00:00+02:00",
            "ends_at": "2027-08-02T19:00:00+02:00",
            "break_minutes": 30,
        },
    )
    assert patch_res.status_code == 200
    assert all(w["rule_code"] == "MIN_STAFFING_2" for w in patch_res.json()["warnings"])

    second_shift = await manager_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json={
            "shift_type_id": shift_types["LUKKEVAGT"],
            "employee_id": str(freja_id),
            "starts_at": "2027-08-02T10:00:00+02:00",
            "ends_at": "2027-08-02T19:00:00+02:00",
            "break_minutes": 30,
        },
    )
    assert second_shift.status_code == 201
    assert second_shift.json()["warnings"] == []

    val_ok = await manager_client.post(f"/api/v1/schedules/{schedule_id}/validate")
    assert val_ok.status_code == 200
    report_ok = val_ok.json()
    assert report_ok["is_valid"] is True
    assert report_ok["warnings"] == []
    assert report_ok["coverage_gaps"] == []


@pytest.mark.asyncio
async def test_us05_409_compliance_conflict_blocking_and_non_overridable_double_booking(
    manager_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """T055: POST/PATCH return 409 ComplianceConflictError; double-booking is non-overridable."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    sofie_id = _lookup_employee_id(db_schema, DEMO_EMAILS["sofie"])

    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    sched_res = await manager_client.post(
        "/api/v1/schedules",
        json={
            "name": "Compliance 409 Test",
            "start_date": "2027-08-09",
            "end_date": "2027-08-11",
        },
    )
    assert sched_res.status_code == 201
    schedule_id = sched_res.json()["id"]

    # 1. MANDATORY_BREAK_6H: 6h00m shift with 20m break -> 409 ComplianceConflictError
    break_res = await manager_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json={
            "shift_type_id": shift_types["AABNEVAGT"],
            "employee_id": str(anna_id),
            "starts_at": "2027-08-09T10:00:00+02:00",
            "ends_at": "2027-08-09T16:00:00+02:00",
            "break_minutes": 20,
        },
    )
    assert break_res.status_code == 409
    break_body = break_res.json()
    assert break_body["code"] == "COMPLIANCE_VIOLATION"
    assert any(w["rule_code"] == "MANDATORY_BREAK_6H" for w in break_body["warnings"])

    # 2. VAREOPFYLDNING by non-keyholder (Freja) -> 409 KEYHOLDER_COVERAGE BLOCKING
    vare_res = await manager_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json={
            "shift_type_id": shift_types["VAREOPFYLDNING"],
            "employee_id": str(freja_id),
            "starts_at": "2027-08-09T07:00:00+02:00",
            "ends_at": "2027-08-09T10:00:00+02:00",
            "break_minutes": 0,
        },
    )
    assert vare_res.status_code == 409
    assert any(
        w["rule_code"] == "KEYHOLDER_COVERAGE" and w["severity"] == "BLOCKING"
        for w in vare_res.json()["warnings"]
    )

    # 3. Solo NYANSAT (Sofie) -> 409 NYANSAT_SUPERVISION
    ny_res = await manager_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json={
            "shift_type_id": shift_types["MELLEMVAGT"],
            "employee_id": str(sofie_id),
            "starts_at": "2027-08-09T11:00:00+02:00",
            "ends_at": "2027-08-09T15:00:00+02:00",
            "break_minutes": 0,
        },
    )
    assert ny_res.status_code == 409
    assert any(w["rule_code"] == "NYANSAT_SUPERVISION" for w in ny_res.json()["warnings"])

    # 4. Create valid late shift for Freja (14:00-22:00, 30m break) -> 201
    late_res = await manager_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json={
            "shift_type_id": shift_types["LUKKEVAGT"],
            "employee_id": str(freja_id),
            "starts_at": "2027-08-09T14:00:00+02:00",
            "ends_at": "2027-08-09T22:00:00+02:00",
            "break_minutes": 30,
        },
    )
    assert late_res.status_code == 201
    late_shift_id = late_res.json()["id"]

    # 5. REST_11H violation on next morning (08:30 = 10.5h rest) -> 409
    rest_res = await manager_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json={
            "shift_type_id": shift_types["AABNEVAGT"],
            "employee_id": str(freja_id),
            "starts_at": "2027-08-10T08:30:00+02:00",
            "ends_at": "2027-08-10T14:00:00+02:00",
            "break_minutes": 0,
        },
    )
    assert rest_res.status_code == 409
    assert any(w["rule_code"] == "REST_11H" for w in rest_res.json()["warnings"])

    # 6. Double-booking (overlapping Freja's 14-22 shift) -> 409 with can_override=False,
    #    AND remains 409 even when Butikschef supplies a valid OverrideInput!
    double_book_payload = {
        "shift_type_id": shift_types["MELLEMVAGT"],
        "employee_id": str(freja_id),
        "starts_at": "2027-08-09T15:00:00+02:00",
        "ends_at": "2027-08-09T18:00:00+02:00",
        "break_minutes": 0,
        "override": {
            "override_confirmed": True,
            "justification": "Forsøg på at tilsidesætte dobbeltbooking",
        },
    }
    db_res = await manager_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json=double_book_payload,
    )
    assert db_res.status_code == 409
    db_warnings = db_res.json()["warnings"]
    assert any(
        w["rule_code"] == "SHIFT_CONFLICT" and w["can_override"] is False
        for w in db_warnings
    )

    # 7. PATCH /shifts/{id} returning 409 when break is reduced below 30m on >=6h shift
    patch_fail = await manager_client.patch(
        f"/api/v1/shifts/{late_shift_id}",
        json={
            "shift_type_id": shift_types["LUKKEVAGT"],
            "employee_id": str(freja_id),
            "starts_at": "2027-08-09T14:00:00+02:00",
            "ends_at": "2027-08-09T22:00:00+02:00",
            "break_minutes": 15,
        },
    )
    assert patch_fail.status_code == 409
    assert patch_fail.json()["code"] == "COMPLIANCE_VIOLATION"
    assert any(w["rule_code"] == "MANDATORY_BREAK_6H" for w in patch_fail.json()["warnings"])


@pytest.mark.asyncio
async def test_us05_override_validation_immutable_audit_log_and_confirmation_notification(
    manager_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """T055: Short/blank override justifications fail (422); valid override logs & notifies."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])

    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    sched_res = await manager_client.post(
        "/api/v1/schedules",
        json={
            "name": "Override Audit Test",
            "start_date": "2027-08-16",
            "end_date": "2027-08-16",
        },
    )
    assert sched_res.status_code == 201
    schedule_id = UUID(sched_res.json()["id"])

    base_shift = {
        "shift_type_id": shift_types["AABNEVAGT"],
        "employee_id": str(freja_id),
        "starts_at": "2027-08-16T10:00:00+02:00",
        "ends_at": "2027-08-16T16:00:00+02:00",
        "break_minutes": 15,  # Violates MANDATORY_BREAK_6H
    }

    # 1. Blank justification -> 422 VALIDATION_ERROR
    blank_res = await manager_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json={
            **base_shift,
            "override": {"override_confirmed": True, "justification": "     "},
        },
    )
    assert blank_res.status_code == 422
    assert blank_res.json()["code"] == "VALIDATION_ERROR"

    # 2. Short justification (< 5 non-whitespace chars) -> 422 VALIDATION_ERROR
    short_res = await manager_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json={
            **base_shift,
            "override": {"override_confirmed": True, "justification": "kort"},
        },
    )
    assert short_res.status_code == 422
    assert short_res.json()["code"] == "VALIDATION_ERROR"

    # 3. Unconfirmed override (`override_confirmed=False`) -> 409 COMPLIANCE_VIOLATION
    unconfirmed_res = await manager_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json={
            **base_shift,
            "override": {
                "override_confirmed": False,
                "justification": "Gyldig tekst men ikke bekræftet",
            },
        },
    )
    assert unconfirmed_res.status_code == 409
    assert unconfirmed_res.json()["code"] == "COMPLIANCE_VIOLATION"

    # 4. Valid manager override on POST -> 201 + immutable audit row + confirmation + notif
    justification_1 = "Akut nødbemanding ved sygdom aftalt med Freja."
    override_create = await manager_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json={
            **base_shift,
            "override": {
                "override_confirmed": True,
                "justification": justification_1,
            },
        },
    )
    assert override_create.status_code == 201
    saved = override_create.json()
    shift_id = UUID(saved["id"])
    assert saved["pending_confirmation_id"] is not None

    with db_schema.uow_factory() as uow:
        overrides = uow.schedules.list_overrides_for_schedule(schedule_id)
        assert len(overrides) == 1
        ov = overrides[0]
        assert ov.context_type == "SHIFT_SAVE"
        assert ov.schedule_id == schedule_id
        assert ov.shift_id == shift_id
        assert ov.rule_code == "MANDATORY_BREAK_6H"
        assert ov.justification == justification_1
        assert ov.manager_id == anna_id

        confirmations = uow.schedules.list_change_confirmations(
            employee_id=freja_id,
            status="AFVENTER_MEDARBEJDER",
            shift_ids=[shift_id],
        )
        assert len(confirmations) == 1
        assert confirmations[0].reason_type == "EMERGENCY_OVERRIDE"
        assert confirmations[0].override_id == ov.id
        assert str(confirmations[0].id) == saved["pending_confirmation_id"]

        freja_notifs = uow.notifications.list_for_employee(freja_id, limit=10)
        assert any(
            n.category == "CRITICAL_SHIFT"
            and "nød-override" in n.body_da.lower()
            and n.link_path == "/min-vagtplan"
            for n in freja_notifs
        )

    # 5. Valid manager override on PATCH appends a second immutable row without altering the first
    justification_2 = "Forlænget akut vagt efter aftale med Freja."
    override_patch = await manager_client.patch(
        f"/api/v1/shifts/{shift_id}",
        json={
            **base_shift,
            "ends_at": "2027-08-16T17:00:00+02:00",
            "break_minutes": 10,
            "override": {
                "override_confirmed": True,
                "justification": justification_2,
            },
        },
    )
    assert override_patch.status_code == 200
    with db_schema.uow_factory() as uow:
        overrides_after = uow.schedules.list_overrides_for_schedule(schedule_id)
        assert len(overrides_after) == 2
        assert {o.justification for o in overrides_after} == {justification_1, justification_2}


# =============================================================================
# US-06 SSOT Publish, Post-Publish Edits, Confirmations & Swap Cancellation (T059)
# =============================================================================


@pytest.mark.asyncio
async def test_us06_publish_blocks_unresolved_rules_and_override_publishes_ssot(
    async_client: httpx.AsyncClient,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """T059: Publish blocks on 409, override logs SCHEDULE_PUBLISH, updates period & notifies."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])

    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    target_day = date(2027, 9, 6)  # Monday, non-holiday
    deadline = (datetime.now(UTC) + timedelta(days=5)).replace(microsecond=0)
    period_res = await manager_client.post(
        "/api/v1/planning-periods",
        json={
            "name": "September 2027 Publish Test",
            "start_date": target_day.isoformat(),
            "end_date": target_day.isoformat(),
            "wish_deadline_at": deadline.isoformat(),
        },
    )
    assert period_res.status_code == 201
    period_id = UUID(period_res.json()["id"])

    sched_res = await manager_client.post(
        "/api/v1/schedules",
        json={
            "planning_period_id": str(period_id),
            "name": "Vagtplan Sept 2027",
            "start_date": target_day.isoformat(),
            "end_date": target_day.isoformat(),
        },
    )
    assert sched_res.status_code == 201
    schedule_id = UUID(sched_res.json()["id"])

    # Incremental KLADDE shift for Freja (non-keyholder) -> 201 with non-blocking WARNING
    shift_res = await manager_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json={
            "shift_type_id": shift_types["AABNEVAGT"],
            "employee_id": str(freja_id),
            "starts_at": _cph_iso(target_day, 10, 0),
            "ends_at": _cph_iso(target_day, 19, 0),
            "break_minutes": 30,
        },
    )
    assert shift_res.status_code == 201
    assert all(w["severity"] == "WARNING" for w in shift_res.json()["warnings"])

    # RBAC checks: unauth -> 401, employee -> 403
    assert (await async_client.post(f"/api/v1/schedules/{schedule_id}/publish")).status_code == 401
    emp_pub = await employee_client.post(f"/api/v1/schedules/{schedule_id}/publish")
    assert emp_pub.status_code == 403

    # 1. Publishing without override -> hard 409 ComplianceConflictError (KEYHOLDER_COVERAGE)
    blocked_pub = await manager_client.post(f"/api/v1/schedules/{schedule_id}/publish")
    assert blocked_pub.status_code == 409
    assert blocked_pub.json()["code"] == "COMPLIANCE_VIOLATION"
    assert any(
        w["rule_code"] == "KEYHOLDER_COVERAGE" and w["severity"] == "BLOCKING"
        for w in blocked_pub.json()["warnings"]
    )
    # Schedule remains KLADDE (still 403 for employees) & period remains OPEN_FOR_WISHES
    assert (await employee_client.get(f"/api/v1/schedules/{schedule_id}")).status_code == 403
    with db_schema.uow_factory() as uow:
        period_before = uow.planning.get_period(period_id)
        assert period_before is not None and period_before.status == "OPEN_FOR_WISHES"

    # 2. Publishing WITH valid manager override -> 200 OK, UDGIVET, audit log, period PUBLISHED
    override_reason = "Nøglebærer dækker via ekstern centeraftale d. 06/09."
    override_pub = await manager_client.post(
        f"/api/v1/schedules/{schedule_id}/publish",
        json={
            "override": {
                "override_confirmed": True,
                "justification": override_reason,
            }
        },
    )
    assert override_pub.status_code == 200
    published_summary = override_pub.json()
    assert published_summary["status"] == "UDGIVET"
    assert published_summary["published_at"] is not None

    # Immediately visible to employees as SSOT
    emp_list = await employee_client.get("/api/v1/schedules")
    assert emp_list.status_code == 200
    assert any(s["id"] == str(schedule_id) for s in emp_list.json())
    emp_detail = await employee_client.get(f"/api/v1/schedules/{schedule_id}")
    assert emp_detail.status_code == 200
    assert emp_detail.json()["status"] == "UDGIVET"

    # Verify DB state: period PUBLISHED, immutable SCHEDULE_PUBLISH overrides, staff notifications
    with db_schema.uow_factory() as uow:
        period_after = uow.planning.get_period(period_id)
        assert period_after is not None and period_after.status == "PUBLISHED"

        overrides = uow.schedules.list_overrides_for_schedule(schedule_id)
        assert len(overrides) == 3  # opening/closing KEYHOLDER_COVERAGE + MIN_STAFFING_2
        assert all(o.context_type == "SCHEDULE_PUBLISH" for o in overrides)
        assert all(o.justification == override_reason for o in overrides)
        assert all(o.manager_id == anna_id for o in overrides)

        freja_notifs = uow.notifications.list_for_employee(freja_id, limit=10)
        assert any(
            n.category == "CRITICAL_SHIFT" and "Vagtplan Sept 2027" in n.title_da
            for n in freja_notifs
        )

    # Re-publishing already published schedule -> 409 SCHEDULE_ALREADY_PUBLISHED
    repub = await manager_client.post(f"/api/v1/schedules/{schedule_id}/publish")
    assert repub.status_code == 409
    assert repub.json()["code"] == "SCHEDULE_ALREADY_PUBLISHED"


def test_us06_clean_publish_ws_broadcast_and_post_publish_edit_delete_swaps_tombstones(
    sync_client: TestClient,
    create_employee_session: Any,
    db_schema: DbHandle,
) -> None:
    """T059: Clean publish emits WS event; edits/deletes cancel swaps & insert tombstones."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    maja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["maja"])

    anna_token = create_employee_session(anna_id)
    freja_token = create_employee_session(freja_id)

    mgr_cookies = {"bodyshift_session": anna_token}
    settings = sync_client.get("/api/v1/store-settings", cookies=mgr_cookies).json()
    shift_types = {st["code"]: st["id"] for st in settings["shift_types"]}

    target_day = date(2027, 10, 4)  # Monday, > 4 weeks away
    sched = sync_client.post(
        "/api/v1/schedules",
        cookies=mgr_cookies,
        json={
            "name": "Oktober 2027 SSOT",
            "start_date": target_day.isoformat(),
            "end_date": target_day.isoformat(),
        },
    ).json()
    schedule_id = UUID(sched["id"])

    # Clean coverage: Anna (sole keyholder) 10-19 + Sofie 10-19 + Freja 11-16
    sofie_id = _lookup_employee_id(db_schema, DEMO_EMAILS["sofie"])
    anna_shift = sync_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        cookies=mgr_cookies,
        json={
            "shift_type_id": shift_types["AABNEVAGT"],
            "employee_id": str(anna_id),
            "starts_at": _cph_iso(target_day, 10, 0),
            "ends_at": _cph_iso(target_day, 19, 0),
            "break_minutes": 30,
        },
    )
    assert anna_shift.status_code == 201
    anna_shift_id = UUID(anna_shift.json()["id"])

    sofie_shift = sync_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        cookies=mgr_cookies,
        json={
            "shift_type_id": shift_types["LUKKEVAGT"],
            "employee_id": str(sofie_id),
            "starts_at": _cph_iso(target_day, 10, 0),
            "ends_at": _cph_iso(target_day, 19, 0),
            "break_minutes": 30,
        },
    )
    assert sofie_shift.status_code == 201

    freja_shift = sync_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        cookies=mgr_cookies,
        json={
            "shift_type_id": shift_types["MELLEMVAGT"],
            "employee_id": str(freja_id),
            "starts_at": _cph_iso(target_day, 11, 0),
            "ends_at": _cph_iso(target_day, 16, 0),
            "break_minutes": 0,
        },
    )
    assert freja_shift.status_code == 201
    freja_shift_id = UUID(freja_shift.json()["id"])

    # Connect Freja to /ws and publish with one click (empty body) -> receives schedule.published
    sync_client.cookies.set("bodyshift_session", freja_token)
    with sync_client.websocket_connect("/ws") as ws:
        pub_res = sync_client.post(
            f"/api/v1/schedules/{schedule_id}/publish",
            cookies=mgr_cookies,
        )
        assert pub_res.status_code == 200
        assert pub_res.json()["status"] == "UDGIVET"

        received_events = [ws.receive_json() for _ in range(2)]
        event_names = {evt["event"] for evt in received_events}
        assert "schedule.published" in event_names
        assert "notification.created" in event_names
        pub_evt = next(evt for evt in received_events if evt["event"] == "schedule.published")
        assert pub_evt["data"]["schedule_id"] == str(schedule_id)

    # Insert a pending swap request on Freja's published shift, then reassign shift to Maja
    with db_schema.uow_factory() as uow, uow.conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO swap_requests (
                request_type, source_shift_id, requester_id, target_employee_id,
                status, expires_at
            )
            VALUES ('DIRECT_HANDOVER', %s, %s, %s, 'AFVENTER_KOLLEGA', NOW() + INTERVAL '1 day')
            RETURNING id
            """,
            (freja_shift_id, freja_id, maja_id),
        )
        swap_id = cur.fetchone()["id"]

    reassign_res = sync_client.patch(
        f"/api/v1/shifts/{freja_shift_id}",
        cookies=mgr_cookies,
        json={
            "shift_type_id": shift_types["MELLEMVAGT"],
            "employee_id": str(maja_id),
            "starts_at": _cph_iso(target_day, 11, 0),
            "ends_at": _cph_iso(target_day, 16, 0),
            "break_minutes": 0,
        },
    )
    assert reassign_res.status_code == 200
    assert reassign_res.json()["version"] == 2

    with db_schema.uow_factory() as uow:
        # Pending swap MUST be automatically cancelled (ANNULLERET)
        with uow.conn.cursor() as cur:
            cur.execute("SELECT status FROM swap_requests WHERE id = %s", (swap_id,))
            assert cur.fetchone()["status"] == "ANNULLERET"

        # Tombstone inserted for Freja with sequence == 2
        freja_tombstones = uow.schedules.list_tombstones_for_employee(freja_id)
        assert any(
            t.shift_id == freja_shift_id and t.sequence == 2 for t in freja_tombstones
        )

        # Both Freja (removed + swap cancelled) and Maja (assigned + swap cancelled) notified
        freja_notifs = uow.notifications.list_for_employee(freja_id, limit=20)
        assert any("fjernet" in n.title_da.lower() for n in freja_notifs)
        assert any(n.category == "SWAP_AND_SICK" for n in freja_notifs)
        maja_notifs = uow.notifications.list_for_employee(maja_id, limit=20)
        assert any("ny vagt tildelt" in n.title_da.lower() for n in maja_notifs)

    # Deleting Anna's sole keyholder shift on a published open day MUST fail with 409
    del_kh = sync_client.delete(f"/api/v1/shifts/{anna_shift_id}", cookies=mgr_cookies)
    assert del_kh.status_code == 409
    assert del_kh.json()["code"] == "COMPLIANCE_VIOLATION"

    # Insert another pending swap on Maja's shift, then DELETE Maja's shift -> 204 + tombstone
    with db_schema.uow_factory() as uow, uow.conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO swap_requests (
                request_type, source_shift_id, requester_id, target_employee_id,
                status, expires_at
            )
            VALUES ('DIRECT_HANDOVER', %s, %s, %s, 'AFVENTER_CHEF', NOW() + INTERVAL '1 day')
            """,
            (freja_shift_id, maja_id, freja_id),
        )

    del_maja = sync_client.delete(f"/api/v1/shifts/{freja_shift_id}", cookies=mgr_cookies)
    assert del_maja.status_code == 204

    with db_schema.uow_factory() as uow:
        maja_tombstones = uow.schedules.list_tombstones_for_employee(maja_id)
        assert any(
            t.shift_id == freja_shift_id and t.sequence == 3 for t in maja_tombstones
        )
        maja_notifs_after = uow.notifications.list_for_employee(maja_id, limit=20)
        assert any("slettet" in n.title_da.lower() for n in maja_notifs_after)


@pytest.mark.asyncio
async def test_us06_short_notice_and_override_confirmations_accept_and_decline_outcomes(
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """T059: <4w notice & override confirmations support Accepter + Afvis (revert & unassign)."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])

    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    near_day = _next_open_weekday(min_days_ahead=5)  # < 28 days notice
    far_day = _next_open_weekday(min_days_ahead=42)  # >= 28 days notice

    # Clear pre-seeded full-month shifts on near_day so this isolated 1-day test has a clean slate
    with db_schema.uow_factory() as uow, uow.conn.cursor() as cur:
        cur.execute("DELETE FROM shifts WHERE local_date = %s", (near_day,))

    # 1. Create and publish a 1-day schedule within < 4 weeks
    near_sched = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "Kort Varsel Plan",
                "start_date": near_day.isoformat(),
                "end_date": near_day.isoformat(),
            },
        )
    ).json()
    near_schedule_id = near_sched["id"]

    # Anna (keyholder) 10:00-19:00 + Maja 10:00-19:00; Freja has 11:00-16:00
    maja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["maja"])
    assert (
        await manager_client.post(
            f"/api/v1/schedules/{near_schedule_id}/shifts",
            json={
                "shift_type_id": shift_types["AABNEVAGT"],
                "employee_id": str(anna_id),
                "starts_at": _cph_iso(near_day, 10, 0),
                "ends_at": _cph_iso(near_day, 19, 0),
                "break_minutes": 30,
            },
        )
    ).status_code == 201
    assert (
        await manager_client.post(
            f"/api/v1/schedules/{near_schedule_id}/shifts",
            json={
                "shift_type_id": shift_types["LUKKEVAGT"],
                "employee_id": str(maja_id),
                "starts_at": _cph_iso(near_day, 10, 0),
                "ends_at": _cph_iso(near_day, 19, 0),
                "break_minutes": 30,
            },
        )
    ).status_code == 201

    freja_shift_res = await manager_client.post(
        f"/api/v1/schedules/{near_schedule_id}/shifts",
        json={
            "shift_type_id": shift_types["MELLEMVAGT"],
            "employee_id": str(freja_id),
            "starts_at": _cph_iso(near_day, 11, 0),
            "ends_at": _cph_iso(near_day, 16, 0),
            "break_minutes": 0,
        },
    )
    assert freja_shift_res.status_code == 201
    freja_shift_id = UUID(freja_shift_res.json()["id"])

    pub_near = await manager_client.post(f"/api/v1/schedules/{near_schedule_id}/publish")
    assert pub_near.status_code == 200

    # 2. Edit Freja's <4w published shift times (11-16 -> 12-17) -> SHORT_NOTICE_EDIT confirmation
    edit_short = await manager_client.patch(
        f"/api/v1/shifts/{freja_shift_id}",
        json={
            "shift_type_id": shift_types["MELLEMVAGT"],
            "employee_id": str(freja_id),
            "starts_at": _cph_iso(near_day, 12, 0),
            "ends_at": _cph_iso(near_day, 17, 0),
            "break_minutes": 0,
        },
    )
    assert edit_short.status_code == 200
    conf_1_id = edit_short.json()["pending_confirmation_id"]
    assert conf_1_id is not None

    # List confirmations: Freja sees hers, manager sees all
    freja_confs = (await employee_client.get("/api/v1/shift-change-confirmations")).json()
    assert any(
        c["id"] == conf_1_id
        and c["reason_type"] == "SHORT_NOTICE_EDIT"
        and c["status"] == "AFVENTER_MEDARBEJDER"
        for c in freja_confs
    )

    # Manager cannot respond on Freja's behalf -> 403 FORBIDDEN_OWNERSHIP
    wrong_actor = await manager_client.post(
        f"/api/v1/shift-change-confirmations/{conf_1_id}/respond",
        json={"decision": "ACCEPTER"},
    )
    assert wrong_actor.status_code == 403
    assert wrong_actor.json()["code"] == "FORBIDDEN_OWNERSHIP"

    # 3. Freja DECLINES (AFVIS) short-notice edit -> reverts to 11:00-16:00 & notifies Anna
    decline_1 = await employee_client.post(
        f"/api/v1/shift-change-confirmations/{conf_1_id}/respond",
        json={"decision": "AFVIS", "note": "Jeg har CBS-forelæsning kl. 16"},
    )
    assert decline_1.status_code == 200
    assert decline_1.json()["status"] == "AFVIST"
    assert decline_1.json()["employee_note"] == "Jeg har CBS-forelæsning kl. 16"

    with db_schema.uow_factory() as uow:
        reverted_shift = uow.schedules.get_shift(freja_shift_id)
        assert reverted_shift is not None
        assert reverted_shift.employee_id == freja_id
        assert reverted_shift.starts_at.astimezone(CPH).hour == 11
        assert reverted_shift.ends_at.astimezone(CPH).hour == 16

        anna_notifs = uow.notifications.list_for_employee(anna_id, limit=15)
        assert any("tilbageført" in n.body_da.lower() for n in anna_notifs)

    # Responding again -> 409 CONFIRMATION_ALREADY_DECIDED
    dup_resp = await employee_client.post(
        f"/api/v1/shift-change-confirmations/{conf_1_id}/respond",
        json={"decision": "ACCEPTER"},
    )
    assert dup_resp.status_code == 409
    assert dup_resp.json()["code"] == "CONFIRMATION_ALREADY_DECIDED"

    # 4. Edit again (11-16 -> 13-18) and Freja ACCEPTS (ACCEPTER) -> keeps 13-18, clears pending ID
    edit_short_2 = await manager_client.patch(
        f"/api/v1/shifts/{freja_shift_id}",
        json={
            "shift_type_id": shift_types["MELLEMVAGT"],
            "employee_id": str(freja_id),
            "starts_at": _cph_iso(near_day, 13, 0),
            "ends_at": _cph_iso(near_day, 18, 0),
            "break_minutes": 0,
        },
    )
    assert edit_short_2.status_code == 200
    conf_2_id = edit_short_2.json()["pending_confirmation_id"]
    assert conf_2_id is not None

    accept_2 = await employee_client.post(
        f"/api/v1/shift-change-confirmations/{conf_2_id}/respond",
        json={"decision": "ACCEPTER", "note": "Det passer fint"},
    )
    assert accept_2.status_code == 200
    assert accept_2.json()["status"] == "ACCEPTERET"

    detail_after_accept = (await manager_client.get(f"/api/v1/schedules/{near_schedule_id}")).json()
    accepted_shift = next(
        s for s in detail_after_accept["shifts"] if s["id"] == str(freja_shift_id)
    )
    assert accepted_shift["pending_confirmation_id"] is None

    # 5. >= 4 weeks notice edit does NOT create SHORT_NOTICE_EDIT confirmation
    far_sched = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "Langt Varsel Plan",
                "start_date": far_day.isoformat(),
                "end_date": far_day.isoformat(),
            },
        )
    ).json()
    far_schedule_id = far_sched["id"]
    assert (
        await manager_client.post(
            f"/api/v1/schedules/{far_schedule_id}/shifts",
            json={
                "shift_type_id": shift_types["AABNEVAGT"],
                "employee_id": str(anna_id),
                "starts_at": _cph_iso(far_day, 10, 0),
                "ends_at": _cph_iso(far_day, 19, 0),
                "break_minutes": 30,
            },
        )
    ).status_code == 201
    assert (
        await manager_client.post(
            f"/api/v1/schedules/{far_schedule_id}/shifts",
            json={
                "shift_type_id": shift_types["LUKKEVAGT"],
                "employee_id": str(maja_id),
                "starts_at": _cph_iso(far_day, 10, 0),
                "ends_at": _cph_iso(far_day, 19, 0),
                "break_minutes": 30,
            },
        )
    ).status_code == 201
    far_freja = (
        await manager_client.post(
            f"/api/v1/schedules/{far_schedule_id}/shifts",
            json={
                "shift_type_id": shift_types["MELLEMVAGT"],
                "employee_id": str(freja_id),
                "starts_at": _cph_iso(far_day, 11, 0),
                "ends_at": _cph_iso(far_day, 16, 0),
                "break_minutes": 0,
            },
        )
    ).json()
    pub_far = await manager_client.post(f"/api/v1/schedules/{far_schedule_id}/publish")
    assert pub_far.status_code == 200

    far_edit = await manager_client.patch(
        f"/api/v1/shifts/{far_freja['id']}",
        json={
            "shift_type_id": shift_types["MELLEMVAGT"],
            "employee_id": str(freja_id),
            "starts_at": _cph_iso(far_day, 12, 0),
            "ends_at": _cph_iso(far_day, 17, 0),
            "break_minutes": 0,
        },
    )
    assert far_edit.status_code == 200
    assert far_edit.json()["pending_confirmation_id"] is None

    # 6. EMERGENCY_OVERRIDE on published shift -> Freja DECLINES -> unassigns + .ics tombstone
    override_edit = await manager_client.patch(
        f"/api/v1/shifts/{far_freja['id']}",
        json={
            "shift_type_id": shift_types["MELLEMVAGT"],
            "employee_id": str(freja_id),
            "starts_at": _cph_iso(far_day, 12, 0),
            "ends_at": _cph_iso(far_day, 18, 0),
            "break_minutes": 10,  # 6h with 10m break -> requires override
            "override": {
                "override_confirmed": True,
                "justification": "Akut travlhed ved kampagnestart aftalt med teamet.",
            },
        },
    )
    assert override_edit.status_code == 200
    ov_conf_id = override_edit.json()["pending_confirmation_id"]
    assert ov_conf_id is not None

    decline_ov = await employee_client.post(
        f"/api/v1/shift-change-confirmations/{ov_conf_id}/respond",
        json={"decision": "AFVIS", "note": "Kan ikke arbejde uden pause"},
    )
    assert decline_ov.status_code == 200
    assert decline_ov.json()["status"] == "AFVIST"

    with db_schema.uow_factory() as uow:
        unassigned = uow.schedules.get_shift(UUID(far_freja["id"]))
        assert unassigned is not None
        assert unassigned.employee_id is None
        tombstones = uow.schedules.list_tombstones_for_employee(freja_id)
        assert any(t.shift_id == UUID(far_freja["id"]) for t in tombstones)


# =============================================================================
# US-07: Mobile "Min vagtplan", GDPR-safe "Teamoversigt" & RFC 5545 .ics Sync (T066)
# =============================================================================


@pytest.mark.asyncio
async def test_us07_my_shifts_coworkers_and_gdpr_safe_team_overview(
    async_client: httpx.AsyncClient,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """US-07: /shifts/mine returns published shifts + GDPR-safe co-workers; team hides wages."""
    # Unauthenticated caller -> 401
    assert (await async_client.get("/api/v1/shifts/mine")).status_code == 401

    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])

    settings_res = await manager_client.get("/api/v1/store-settings")
    assert settings_res.status_code == 200
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    pub_day = _next_open_weekday(40)
    draft_day = _next_open_weekday(45)

    # Create a KLADDE schedule containing a shift for Freja — must NEVER appear in /shifts/mine
    draft_sched = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "US07 Kladde Skjult",
                "start_date": draft_day.isoformat(),
                "end_date": draft_day.isoformat(),
            },
        )
    ).json()
    draft_shift = (
        await manager_client.post(
            f"/api/v1/schedules/{draft_sched['id']}/shifts",
            json={
                "shift_type_id": shift_types["MELLEMVAGT"],
                "employee_id": str(freja_id),
                "starts_at": _cph_iso(draft_day, 11, 0),
                "ends_at": _cph_iso(draft_day, 16, 0),
                "break_minutes": 0,
            },
        )
    ).json()

    # Create and publish a schedule where Freja overlaps Anna (10-19) and Jasmina (12-18)
    pub_sched = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "US07 Udgivet Team",
                "start_date": pub_day.isoformat(),
                "end_date": pub_day.isoformat(),
            },
        )
    ).json()
    assert (
        await manager_client.post(
            f"/api/v1/schedules/{pub_sched['id']}/shifts",
            json={
                "shift_type_id": shift_types["AABNEVAGT"],
                "employee_id": str(anna_id),
                "starts_at": _cph_iso(pub_day, 10, 0),
                "ends_at": _cph_iso(pub_day, 19, 0),
                "break_minutes": 30,
            },
        )
    ).status_code == 201
    assert (
        await manager_client.post(
            f"/api/v1/schedules/{pub_sched['id']}/shifts",
            json={
                "shift_type_id": shift_types["MELLEMVAGT"],
                "employee_id": str(jasmina_id),
                "starts_at": _cph_iso(pub_day, 10, 0),
                "ends_at": _cph_iso(pub_day, 19, 0),
                "break_minutes": 30,
            },
        )
    ).status_code == 201
    freja_pub_shift = (
        await manager_client.post(
            f"/api/v1/schedules/{pub_sched['id']}/shifts",
            json={
                "shift_type_id": shift_types["MELLEMVAGT"],
                "employee_id": str(freja_id),
                "starts_at": _cph_iso(pub_day, 11, 0),
                "ends_at": _cph_iso(pub_day, 16, 0),
                "break_minutes": 0,
            },
        )
    ).json()
    assert (
        await manager_client.post(f"/api/v1/schedules/{pub_sched['id']}/publish")
    ).status_code == 200

    # Freja calls GET /api/v1/shifts/mine
    mine_res = await employee_client.get("/api/v1/shifts/mine")
    assert mine_res.status_code == 200
    my_shifts = mine_res.json()

    my_ids = {s["id"] for s in my_shifts}
    assert freja_pub_shift["id"] in my_ids
    assert draft_shift["id"] not in my_ids

    target = next(s for s in my_shifts if s["id"] == freja_pub_shift["id"])
    coworker_ids = {c["id"] for c in target["co_workers"]}
    assert str(anna_id) in coworker_ids
    assert str(jasmina_id) in coworker_ids
    assert str(freja_id) not in coworker_ids

    # Strict GDPR field check on co_workers and employee projections
    forbidden_keys = {
        "hourly_wage_dkk",
        "contract_weekly_hours",
        "email",
        "phone",
        "phone_number",
        "password_hash",
        "calendar_token",
    }
    for colleague in target["co_workers"]:
        assert set(colleague.keys()) == {"id", "full_name", "role", "competencies", "is_active"}
        assert forbidden_keys.isdisjoint(colleague.keys())

    # Teamoversigt: employee fetches GET /api/v1/schedules/{pub_sched_id}
    team_res = await employee_client.get(f"/api/v1/schedules/{pub_sched['id']}")
    assert team_res.status_code == 200
    team_body = team_res.json()
    assert team_body["status"] == "UDGIVET"
    assert len(team_body["shifts"]) == 3
    assert team_body["unavailability"] == []
    for shift in team_body["shifts"]:
        if shift["employee"] is not None:
            assert set(shift["employee"].keys()) == {
                "id",
                "full_name",
                "role",
                "competencies",
                "is_active",
            }
            assert forbidden_keys.isdisjoint(shift["employee"].keys())


@pytest.mark.asyncio
async def test_us07_ics_feed_sequence_tombstones_token_rotation_and_deactivation(
    async_client: httpx.AsyncClient,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """US-07: .ics feed emits shifts, SEQUENCE, tombstones, rotates & revokes on deactivation."""
    # Auth required to retrieve or rotate calendar token
    assert (await async_client.get("/api/v1/calendar/token")).status_code == 401
    assert (await async_client.post("/api/v1/calendar/token")).status_code == 401
    # Unknown token returns 404 without auth
    assert (await async_client.get("/api/v1/calendar/nonexistent-token-xyz.ics")).status_code == 404

    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])

    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    day = _next_open_weekday(50)
    sched = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "US07 Kalender Sync",
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
            },
        )
    ).json()
    maja_id_ics = _lookup_employee_id(db_schema, DEMO_EMAILS["maja"])
    assert (
        await manager_client.post(
            f"/api/v1/schedules/{sched['id']}/shifts",
            json={
                "shift_type_id": shift_types["AABNEVAGT"],
                "employee_id": str(anna_id),
                "starts_at": _cph_iso(day, 10, 0),
                "ends_at": _cph_iso(day, 19, 0),
                "break_minutes": 30,
            },
        )
    ).status_code == 201
    assert (
        await manager_client.post(
            f"/api/v1/schedules/{sched['id']}/shifts",
            json={
                "shift_type_id": shift_types["LUKKEVAGT"],
                "employee_id": str(maja_id_ics),
                "starts_at": _cph_iso(day, 10, 0),
                "ends_at": _cph_iso(day, 19, 0),
                "break_minutes": 30,
            },
        )
    ).status_code == 201
    freja_shift = (
        await manager_client.post(
            f"/api/v1/schedules/{sched['id']}/shifts",
            json={
                "shift_type_id": shift_types["MELLEMVAGT"],
                "employee_id": str(freja_id),
                "starts_at": _cph_iso(day, 11, 0),
                "ends_at": _cph_iso(day, 17, 0),
                "break_minutes": 30,
            },
        )
    ).json()
    pub_res = await manager_client.post(f"/api/v1/schedules/{sched['id']}/publish")
    assert pub_res.status_code == 200

    # 1. Freja fetches her calendar token (lazily initialised)
    tok_res = await employee_client.get("/api/v1/calendar/token")
    assert tok_res.status_code == 200
    tok_body = tok_res.json()
    token_v1 = tok_body["calendar_token"]
    assert len(token_v1) >= 32
    assert tok_body["subscription_url"].endswith(f"/api/v1/calendar/{token_v1}.ics")
    assert tok_body["download_url"].endswith(f"/api/v1/calendar/{token_v1}.ics")

    # Repeated GET returns the same token (stable until rotated)
    tok_res_again = await employee_client.get("/api/v1/calendar/token")
    assert tok_res_again.status_code == 200
    assert tok_res_again.json()["calendar_token"] == token_v1

    # 2. Unauthenticated calendar client polls /api/v1/calendar/{token_v1}.ics
    ics_res = await async_client.get(f"/api/v1/calendar/{token_v1}.ics")
    assert ics_res.status_code == 200
    assert ics_res.headers["content-type"].startswith("text/calendar")
    assert "charset=utf-8" in ics_res.headers["content-type"].lower()
    assert "no-store" in ics_res.headers["cache-control"].lower()

    ics_v1 = ics_res.text.replace("\r\n ", "")
    shift_uid = f"UID:shift-{freja_shift['id']}@bodyshift.local"
    assert "PRODID:-//BodyShift//The Body Shop//DA" in ics_v1
    assert "X-WR-CALNAME:BodyShift Vagter" in ics_v1
    assert "BEGIN:VTIMEZONE" in ics_v1
    assert "TZID:Europe/Copenhagen" in ics_v1
    assert shift_uid in ics_v1
    assert "SEQUENCE:1" in ics_v1
    assert "SUMMARY:Mellemvagt – The Body Shop" in ics_v1
    assert "Pause: 30 min" in ics_v1
    assert "Anna" in ics_v1
    # Zero private data leaked into .ics feed
    assert "anna@bodyshift.dk" not in ics_v1
    assert "freja@bodyshift.dk" not in ics_v1
    assert "Jacobsen" not in ics_v1

    # 3. Manager edits Freja's published shift -> same UID, incremented SEQUENCE:2
    edit_res = await manager_client.patch(
        f"/api/v1/shifts/{freja_shift['id']}",
        json={
            "shift_type_id": shift_types["MELLEMVAGT"],
            "employee_id": str(freja_id),
            "starts_at": _cph_iso(day, 12, 0),
            "ends_at": _cph_iso(day, 18, 0),
            "break_minutes": 30,
        },
    )
    assert edit_res.status_code == 200

    ics_v2_res = await async_client.get(f"/api/v1/calendar/{token_v1}.ics")
    assert ics_v2_res.status_code == 200
    ics_v2 = ics_v2_res.text.replace("\r\n ", "")
    assert shift_uid in ics_v2
    assert "SEQUENCE:2" in ics_v2

    # 4. Manager reassigns shift Freja -> Jasmina -> Freja's .ics emits STATUS:CANCELLED tombstone
    reassign_res = await manager_client.patch(
        f"/api/v1/shifts/{freja_shift['id']}",
        json={
            "shift_type_id": shift_types["MELLEMVAGT"],
            "employee_id": str(jasmina_id),
            "starts_at": _cph_iso(day, 12, 0),
            "ends_at": _cph_iso(day, 18, 0),
            "break_minutes": 30,
        },
    )
    assert reassign_res.status_code == 200

    ics_v3_res = await async_client.get(f"/api/v1/calendar/{token_v1}.ics")
    assert ics_v3_res.status_code == 200
    ics_v3_lines = [line for line in ics_v3_res.text.replace("\r\n ", "").split("\r\n") if line]
    uid_idx = ics_v3_lines.index(shift_uid)
    tomb_block = ics_v3_lines[uid_idx : uid_idx + 8]
    assert "STATUS:CANCELLED" in tomb_block
    assert "SEQUENCE:3" in tomb_block

    # 5. Token rotation invalidates old URL immediately (404) and serves feed on new URL (200)
    rot_res = await employee_client.post("/api/v1/calendar/token")
    assert rot_res.status_code == 200
    token_v2 = rot_res.json()["calendar_token"]
    assert token_v2 != token_v1
    assert (await async_client.get(f"/api/v1/calendar/{token_v1}.ics")).status_code == 404
    assert (await async_client.get(f"/api/v1/calendar/{token_v2}.ics")).status_code == 200

    # 6. Deactivating Freja immediately revokes her .ics calendar feed (404, US-01 / SC-005)
    deact_res = await manager_client.post(f"/api/v1/employees/{freja_id}/deactivate")
    assert deact_res.status_code == 200
    assert (await async_client.get(f"/api/v1/calendar/{token_v2}.ics")).status_code == 404




