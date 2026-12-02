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

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest

from tests.conftest import DEMO_EMAILS
from tests.conftest import TestDatabaseHandle as DbHandle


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
    assert rec["status"] == "REGISTRERET"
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

    # 1. Incremental KLADDE shift for Freja (non-keyholder) -> 201 with non-blocking WARNING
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
    assert len(shift["warnings"]) == 2
    assert all(w["rule_code"] == "KEYHOLDER_COVERAGE" for w in shift["warnings"])
    assert all(w["severity"] == "WARNING" for w in shift["warnings"])

    # 2. Full schedule validation escalates missing keyholder to BLOCKING (is_valid=False)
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
    assert [g["gap_type"] for g in report_fail["coverage_gaps"]] == [
        "MISSING_KEYHOLDER",
        "MISSING_KEYHOLDER",
    ]

    # 3. Assign keyholder (Anna) -> shift saves cleanly & /validate returns is_valid=True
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
    assert patch_res.json()["warnings"] == []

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


