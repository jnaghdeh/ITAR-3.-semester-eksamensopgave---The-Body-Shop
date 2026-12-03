"""Integration tests for digital time tracking, ±5 min auto-approval & deviations (T110, US-18).

Covers `FR-029` & `FR-030`:
- Unauthenticated `401` enforcement & `YYYY-MM` period validation (`422`)
- Active clock-in linked to published shift inheriting `shift.break_minutes`,
  ownership/draft guards (`403`), simultaneous double clock-in block (`409 ALREADY_CLOCKED_IN`),
  and immutable `time_entry_audit_logs` (`CLOCK_IN`)
- Clock-out within ±5 minutes (`<= 300s` start & end) auto-approving (`GODKENDT` /
  `AUTO_WITHIN_5M`), `> 5` minutes routing to `AFVENTER_GODKENDELSE`, `>= 6h` break auto-reset
  when actual clocked duration drops `< 6h`, and unscheduled `>= 6h` default `30` min break
- Post-shift deviation allowed on `AUTO_WITHIN_5M`, open missed clock-out (releasing open lock),
  and `AFVIST_RETUR`, notifying `BUTIKSCHEF` (`TIME_AND_PAYROLL`), while blocked (`409`) once
  `MANAGER_APPROVED` or period exported in `payroll_exports`
- Cross-employee `403 FORBIDDEN_OWNERSHIP` isolation and role-scoped `GET /api/v1/time-entries`
"""

from __future__ import annotations

import time as monotonic_time
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI

from bodyshift.business.exceptions import ConflictError, ValidationError
from bodyshift.business.exporters.salary_csv import UTF8_BOM_BYTES
from bodyshift.business.models import AuthenticatedUser
from tests.conftest import DEMO_EMAILS
from tests.conftest import TestDatabaseHandle as DbHandle

CPH_TZ = ZoneInfo("Europe/Copenhagen")


def _lookup_employee(db_schema: DbHandle, email: str) -> AuthenticatedUser:
    with db_schema.uow_factory() as uow:
        emp = uow.employees.get_by_email(email)
        assert emp is not None, f"Seeded employee missing: {email}"
        return AuthenticatedUser(
            id=emp.id,
            full_name=emp.full_name,
            email=emp.email,
            role=emp.role,
            competencies=emp.competencies,
            contract_weekly_hours=emp.contract_weekly_hours,
            hourly_wage_dkk=emp.hourly_wage_dkk,
            is_active=emp.is_active,
            must_change_password=emp.must_change_password,
            calendar_token=emp.calendar_token,
            deactivated_at=emp.deactivated_at,
            created_at=emp.created_at,
            updated_at=emp.updated_at,
        )


def _lookup_shift_type_id(db_schema: DbHandle, code: str = "MELLEMVAGT") -> UUID:
    with db_schema.uow_factory() as uow:
        for st in uow.store_settings.list_shift_types():
            if st.code == code:
                return st.id
    raise AssertionError(f"Shift type {code} not found in seeded store settings")


def _create_shift(
    db_schema: DbHandle,
    *,
    employee_id: UUID,
    starts_at: datetime,
    ends_at: datetime,
    break_minutes: int = 30,
    published: bool = True,
    is_sick_reported: bool = False,
) -> UUID:
    local_day = starts_at.astimezone(CPH_TZ).date()
    shift_type_id = _lookup_shift_type_id(db_schema)
    anna = _lookup_employee(db_schema, DEMO_EMAILS["anna"])

    with db_schema.uow_factory() as uow:
        sched = uow.schedules.create_schedule(
            name=f"Timer-test {local_day.isoformat()}",
            start_date=local_day,
            end_date=local_day,
            planning_period_id=None,
        )
        if published:
            uow.schedules.update_schedule_status(
                sched.id,
                status="UDGIVET",
                published_by=anna.id,
                published_at=datetime.now(UTC),
            )
        shift = uow.schedules.create_shift(
            schedule_id=sched.id,
            shift_type_id=shift_type_id,
            employee_id=employee_id,
            local_date=local_day,
            starts_at=starts_at,
            ends_at=ends_at,
            break_minutes=break_minutes,
            open_status="NONE",
            notes=None,
        )
        if is_sick_reported:
            uow.schedules.update_shift(
                shift.id,
                expected_version=shift.version,
                is_sick_reported=True,
            )
        return shift.id


@pytest.mark.asyncio
async def test_time_entries_require_authentication_and_valid_period(
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    fake_id = str(uuid4())
    assert (await async_client.get("/api/v1/time-entries?period=2026-12")).status_code == 401
    assert (await async_client.post("/api/v1/time-entries/clock-in", json={})).status_code == 401
    assert (
        await async_client.post(f"/api/v1/time-entries/{fake_id}/clock-out", json={})
    ).status_code == 401
    assert (
        await async_client.post(
            f"/api/v1/time-entries/{fake_id}/deviation",
            json={
                "requested_clock_in_at": "2026-12-02T09:00:00Z",
                "requested_clock_out_at": "2026-12-02T17:00:00Z",
                "deviation_comment": "Glemte stempel",
            },
        )
    ).status_code == 401

    await login_as(async_client, DEMO_EMAILS["freja"])
    bad_period = await async_client.get("/api/v1/time-entries?period=2026-13")
    assert bad_period.status_code == 422
    assert bad_period.json()["code"] == "VALIDATION_ERROR"


@pytest.mark.asyncio
async def test_clock_in_inherits_shift_break_blocks_double_clock_in_and_audits(
    db_schema: DbHandle,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    freja = _lookup_employee(db_schema, DEMO_EMAILS["freja"])
    maja = _lookup_employee(db_schema, DEMO_EMAILS["maja"])

    now_utc = datetime.now(UTC)
    freja_shift_id = _create_shift(
        db_schema,
        employee_id=freja.id,
        starts_at=now_utc - timedelta(minutes=2),
        ends_at=now_utc + timedelta(hours=7),
        break_minutes=30,
        published=True,
    )
    freja_draft_shift_id = _create_shift(
        db_schema,
        employee_id=freja.id,
        starts_at=now_utc + timedelta(days=1),
        ends_at=now_utc + timedelta(days=1, hours=6),
        break_minutes=30,
        published=False,
    )
    maja_shift_id = _create_shift(
        db_schema,
        employee_id=maja.id,
        starts_at=now_utc,
        ends_at=now_utc + timedelta(hours=6),
        break_minutes=30,
        published=True,
    )

    await login_as(async_client, DEMO_EMAILS["freja"])

    # Cannot clock in on another employee's shift (403)
    other_resp = await async_client.post(
        "/api/v1/time-entries/clock-in",
        json={"shift_id": str(maja_shift_id)},
    )
    assert other_resp.status_code == 403
    assert other_resp.json()["code"] == "FORBIDDEN_OWNERSHIP"

    # Cannot clock in on a draft shift (403 FORBIDDEN_DRAFT)
    draft_resp = await async_client.post(
        "/api/v1/time-entries/clock-in",
        json={"shift_id": str(freja_draft_shift_id)},
    )
    assert draft_resp.status_code == 403
    assert draft_resp.json()["code"] == "FORBIDDEN_DRAFT"

    # Valid active clock-in inherits shift.break_minutes (30)
    clock_in_resp = await async_client.post(
        "/api/v1/time-entries/clock-in",
        json={"shift_id": str(freja_shift_id)},
    )
    assert clock_in_resp.status_code == 201
    entry = clock_in_resp.json()
    assert entry["employee_id"] == str(freja.id)
    assert entry["shift_id"] == str(freja_shift_id)
    assert entry["status"] == "REGISTRERET"
    assert entry["break_minutes"] == 30
    assert entry["clock_out_at"] is None
    assert entry["approval_source"] is None

    # Simultaneous double clock-in is blocked with 409 ALREADY_CLOCKED_IN
    double_resp = await async_client.post(
        "/api/v1/time-entries/clock-in",
        json={},
    )
    assert double_resp.status_code == 409
    assert double_resp.json()["code"] == "ALREADY_CLOCKED_IN"

    # Immutable CLOCK_IN audit log recorded
    with db_schema.uow_factory() as uow:
        logs = uow.time_entries.list_audit_logs(UUID(entry["id"]))
        assert len(logs) == 1
        assert logs[0].action == "CLOCK_IN"
        assert logs[0].actor_id == freja.id
        assert logs[0].previous_snapshot is None
        assert logs[0].new_snapshot["status"] == "REGISTRERET"
        assert logs[0].new_snapshot["break_minutes"] == 30


@pytest.mark.asyncio
async def test_clock_out_auto_approval_within_5m_vs_deviation_and_break_rules(
    db_schema: DbHandle,
    started_app: FastAPI,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    freja = _lookup_employee(db_schema, DEMO_EMAILS["freja"])
    svc = started_app.state.time_tracking_service

    # 1. Exact ±5 minute boundary on a 7h shift -> AUTO_WITHIN_5M & inherited 30 min break
    day_1 = date(2026, 12, 3)
    planned_start_1 = datetime.combine(day_1, time(9, 30), tzinfo=CPH_TZ).astimezone(UTC)
    planned_end_1 = datetime.combine(day_1, time(16, 30), tzinfo=CPH_TZ).astimezone(UTC)
    shift_1 = _create_shift(
        db_schema,
        employee_id=freja.id,
        starts_at=planned_start_1,
        ends_at=planned_end_1,
        break_minutes=30,
    )

    ci_1 = svc.clock_in(
        freja,
        shift_id=shift_1,
        now_utc=planned_start_1 - timedelta(minutes=4),
    )
    co_1 = svc.clock_out(
        freja,
        ci_1.id,
        now_utc=planned_end_1 + timedelta(minutes=5),
    )
    assert co_1.status == "GODKENDT"
    assert co_1.approval_source == "AUTO_WITHIN_5M"
    assert co_1.approved_at == planned_end_1 + timedelta(minutes=5)
    assert co_1.break_minutes == 30

    with db_schema.uow_factory() as uow:
        logs_1 = uow.time_entries.list_audit_logs(co_1.id)
        assert [log.action for log in logs_1] == ["CLOCK_IN", "CLOCK_OUT_AUTO_APPROVED"]
        assert logs_1[1].previous_snapshot is not None
        assert logs_1[1].previous_snapshot["status"] == "REGISTRERET"
        assert logs_1[1].new_snapshot["status"] == "GODKENDT"
        assert logs_1[1].new_snapshot["approval_source"] == "AUTO_WITHIN_5M"

    # 2. > 5 minutes deviation (+6 min) -> AFVENTER_GODKENDELSE + CLOCK_OUT_DEVIATION
    day_2 = date(2026, 12, 4)
    planned_start_2 = datetime.combine(day_2, time(10, 0), tzinfo=CPH_TZ).astimezone(UTC)
    planned_end_2 = datetime.combine(day_2, time(17, 0), tzinfo=CPH_TZ).astimezone(UTC)
    shift_2 = _create_shift(
        db_schema,
        employee_id=freja.id,
        starts_at=planned_start_2,
        ends_at=planned_end_2,
        break_minutes=30,
    )

    ci_2 = svc.clock_in(freja, shift_id=shift_2, now_utc=planned_start_2)
    co_2 = svc.clock_out(freja, ci_2.id, now_utc=planned_end_2 + timedelta(minutes=6))
    assert co_2.status == "AFVENTER_GODKENDELSE"
    assert co_2.approval_source is None
    assert co_2.break_minutes == 30

    with db_schema.uow_factory() as uow:
        logs_2 = uow.time_entries.list_audit_logs(co_2.id)
        assert [log.action for log in logs_2] == ["CLOCK_IN", "CLOCK_OUT_DEVIATION"]

    # 3. Planned >= 6h shift clocking < 6h auto-resets inherited 30 min break to 0
    day_3 = date(2026, 12, 5)
    planned_start_3 = datetime.combine(day_3, time(9, 30), tzinfo=CPH_TZ).astimezone(UTC)
    planned_end_3 = datetime.combine(day_3, time(16, 30), tzinfo=CPH_TZ).astimezone(UTC)
    shift_3 = _create_shift(
        db_schema,
        employee_id=freja.id,
        starts_at=planned_start_3,
        ends_at=planned_end_3,
        break_minutes=30,
    )
    ci_3 = svc.clock_in(freja, shift_id=shift_3, now_utc=planned_start_3)
    co_3 = svc.clock_out(freja, ci_3.id, now_utc=planned_start_3 + timedelta(hours=4, minutes=30))
    assert co_3.status == "AFVENTER_GODKENDELSE"
    assert co_3.break_minutes == 0

    # 4. Regular staff unscheduled clock-in blocked with NO_SHIFT_TODAY (T158);
    #    manager unscheduled shift >= 6h defaults break_minutes to 30 -> AFVENTER_GODKENDELSE
    anna = _lookup_employee(db_schema, DEMO_EMAILS["anna"])
    day_4 = date(2026, 10, 6)  # Unseeded day: Freja has no published shift
    unsched_start = datetime.combine(day_4, time(9, 0), tzinfo=CPH_TZ).astimezone(UTC)
    with pytest.raises(ConflictError) as exc_info:
        svc.clock_in(freja, shift_id=None, now_utc=unsched_start)
    assert exc_info.value.code == "NO_SHIFT_TODAY"

    ci_4 = svc.clock_in(anna, shift_id=None, now_utc=unsched_start)
    assert ci_4.break_minutes == 0
    # Break >= gross duration rejected with ValidationError
    with pytest.raises(ValidationError):
        svc.clock_out(
            anna,
            ci_4.id,
            break_minutes=60,
            now_utc=unsched_start + timedelta(minutes=45),
        )
    co_4 = svc.clock_out(anna, ci_4.id, now_utc=unsched_start + timedelta(hours=6, minutes=15))
    assert co_4.break_minutes == 30
    assert co_4.status == "AFVENTER_GODKENDELSE"

    # 5. End-to-end REST POST /clock-out on an open shift
    now_utc = datetime.now(UTC)
    rest_shift = _create_shift(
        db_schema,
        employee_id=freja.id,
        starts_at=now_utc - timedelta(hours=2),
        ends_at=now_utc,
        break_minutes=0,
    )
    rest_ci = svc.clock_in(freja, shift_id=rest_shift, now_utc=now_utc - timedelta(hours=2))

    await login_as(async_client, DEMO_EMAILS["freja"])
    rest_co = await async_client.post(
        f"/api/v1/time-entries/{rest_ci.id}/clock-out",
        json={},
    )
    assert rest_co.status_code == 200
    body = rest_co.json()
    assert body["status"] == "GODKENDT"
    assert body["approval_source"] == "AUTO_WITHIN_5M"

    # Second clock-out on already closed entry -> 409 ALREADY_CLOCKED_OUT
    repeat_co = await async_client.post(
        f"/api/v1/time-entries/{rest_ci.id}/clock-out",
        json={},
    )
    assert repeat_co.status_code == 409
    assert repeat_co.json()["code"] == "ALREADY_CLOCKED_OUT"


@pytest.mark.asyncio
async def test_deviation_lifecycle_locks_and_manager_notification(
    db_schema: DbHandle,
    started_app: FastAPI,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    freja = _lookup_employee(db_schema, DEMO_EMAILS["freja"])
    anna = _lookup_employee(db_schema, DEMO_EMAILS["anna"])
    svc = started_app.state.time_tracking_service

    # Setup an AUTO_WITHIN_5M entry in 2026-11
    day_nov = date(2026, 11, 10)
    s_start = datetime.combine(day_nov, time(10, 0), tzinfo=CPH_TZ).astimezone(UTC)
    s_end = datetime.combine(day_nov, time(18, 0), tzinfo=CPH_TZ).astimezone(UTC)
    shift_nov = _create_shift(
        db_schema,
        employee_id=freja.id,
        starts_at=s_start,
        ends_at=s_end,
        break_minutes=30,
    )
    ci_auto = svc.clock_in(freja, shift_id=shift_nov, now_utc=s_start)
    co_auto = svc.clock_out(freja, ci_auto.id, now_utc=s_end)
    assert co_auto.status == "GODKENDT"
    assert co_auto.approval_source == "AUTO_WITHIN_5M"

    await login_as(async_client, DEMO_EMAILS["freja"])

    # A. Post-shift deviation on AUTO_WITHIN_5M allowed before payroll export
    dev_resp = await async_client.post(
        f"/api/v1/time-entries/{co_auto.id}/deviation",
        json={
            "requested_clock_in_at": s_start.isoformat(),
            "requested_clock_out_at": (s_end + timedelta(minutes=25)).isoformat(),
            "break_minutes": 30,
            "deviation_comment": "Kasseoptælling tog 25 min ekstra efter luk",
        },
    )
    assert dev_resp.status_code == 200
    dev_body = dev_resp.json()
    assert dev_body["status"] == "AFVENTER_GODKENDELSE"
    assert dev_body["approval_source"] is None
    assert dev_body["deviation_comment"] == "Kasseoptælling tog 25 min ekstra efter luk"

    # Verify audit trail & manager notification
    with db_schema.uow_factory() as uow:
        logs = uow.time_entries.list_audit_logs(co_auto.id)
        assert [log.action for log in logs] == [
            "CLOCK_IN",
            "CLOCK_OUT_AUTO_APPROVED",
            "DEVIATION_SUBMITTED",
        ]
        assert logs[2].previous_snapshot is not None
        assert logs[2].previous_snapshot["approval_source"] == "AUTO_WITHIN_5M"
        assert logs[2].new_snapshot["status"] == "AFVENTER_GODKENDELSE"

        anna_notifs = uow.notifications.list_for_employee(anna.id)
        assert any(
            n.category == "TIME_AND_PAYROLL" and n.link_path == "/loenkontrol"
            for n in anna_notifs
        )

    # B. Returned entry (AFVIST_RETUR) can be corrected & resubmitted
    with db_schema.uow_factory() as uow:
        uow.time_entries.apply_manager_decision(
            co_auto.id,
            status="AFVIST_RETUR",
            approved_by=None,
            approval_source=None,
            approved_at=None,
            manager_note="Angiv venligst præcis sluttid for optælling.",
        )

    resubmit_resp = await async_client.post(
        f"/api/v1/time-entries/{co_auto.id}/deviation",
        json={
            "requested_clock_in_at": s_start.isoformat(),
            "requested_clock_out_at": (s_end + timedelta(minutes=20)).isoformat(),
            "break_minutes": 30,
            "deviation_comment": "Færdig kl. 18:20 efter ekstra kassetjek",
        },
    )
    assert resubmit_resp.status_code == 200
    assert resubmit_resp.json()["status"] == "AFVENTER_GODKENDELSE"

    # C. Once MANAGER_APPROVED, further employee deviation is blocked with 409
    with db_schema.uow_factory() as uow:
        uow.time_entries.apply_manager_decision(
            co_auto.id,
            status="GODKENDT",
            approved_by=anna.id,
            approval_source="MANAGER_APPROVED",
            approved_at=datetime.now(UTC),
            manager_note="Godkendt",
        )

    locked_mgr = await async_client.post(
        f"/api/v1/time-entries/{co_auto.id}/deviation",
        json={
            "requested_clock_in_at": s_start.isoformat(),
            "requested_clock_out_at": (s_end + timedelta(minutes=30)).isoformat(),
            "deviation_comment": "Forsøg på ændring efter godkendelse",
        },
    )
    assert locked_mgr.status_code == 409
    assert locked_mgr.json()["code"] == "ENTRY_MANAGER_LOCKED"

    # D. Missed clock-out (open entry) closed via deviation releases the open clock-in lock
    day_missed = date(2026, 11, 12)
    missed_start = datetime.combine(day_missed, time(10, 0), tzinfo=CPH_TZ).astimezone(UTC)
    missed_shift = _create_shift(
        db_schema,
        employee_id=freja.id,
        starts_at=missed_start,
        ends_at=missed_start + timedelta(hours=5),
        break_minutes=0,
    )
    open_missed = svc.clock_in(freja, shift_id=None, now_utc=missed_start)
    assert open_missed.shift_id == missed_shift
    assert open_missed.clock_out_at is None

    close_via_dev = await async_client.post(
        f"/api/v1/time-entries/{open_missed.id}/deviation",
        json={
            "requested_clock_in_at": missed_start.isoformat(),
            "requested_clock_out_at": (missed_start + timedelta(hours=5)).isoformat(),
            "break_minutes": 0,
            "deviation_comment": "Glemte at stemple ud kl. 15:00",
        },
    )
    assert close_via_dev.status_code == 200
    assert close_via_dev.json()["status"] == "AFVENTER_GODKENDELSE"
    assert close_via_dev.json()["clock_out_at"] is not None

    # Freja can now clock in again without hitting ALREADY_CLOCKED_IN
    day_next = date(2026, 11, 13)
    next_start = datetime.combine(day_next, time(10, 0), tzinfo=CPH_TZ).astimezone(UTC)
    next_end = datetime.combine(day_next, time(15, 0), tzinfo=CPH_TZ).astimezone(UTC)
    next_shift = _create_shift(
        db_schema,
        employee_id=freja.id,
        starts_at=next_start,
        ends_at=next_end,
        break_minutes=0,
    )
    ci_next = svc.clock_in(freja, shift_id=next_shift, now_utc=next_start)
    co_next = svc.clock_out(freja, ci_next.id, now_utc=next_end)
    assert co_next.approval_source == "AUTO_WITHIN_5M"

    # E. Once 2026-11 is exported in payroll_exports, even AUTO_WITHIN_5M is blocked (409)
    with db_schema.uow_factory() as uow:
        uow.time_entries.insert_payroll_export(
            pay_period="2026-11",
            exported_by=anna.id,
            employee_count=1,
            total_gross_dkk=Decimal("1500.00"),
            csv_content="medarbejder;timer\n",
            csv_sha256="a" * 64,
        )

    locked_export = await async_client.post(
        f"/api/v1/time-entries/{co_next.id}/deviation",
        json={
            "requested_clock_in_at": next_start.isoformat(),
            "requested_clock_out_at": (next_end + timedelta(minutes=10)).isoformat(),
            "deviation_comment": "Forsøg efter løneksport",
        },
    )
    assert locked_export.status_code == 409
    assert locked_export.json()["code"] == "PAYROLL_PERIOD_LOCKED"


@pytest.mark.asyncio
async def test_cross_employee_isolation_and_role_scoped_period_overview(
    db_schema: DbHandle,
    started_app: FastAPI,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    freja = _lookup_employee(db_schema, DEMO_EMAILS["freja"])
    svc = started_app.state.time_tracking_service

    day_sep = date(2026, 9, 8)
    s_start = datetime.combine(day_sep, time(10, 0), tzinfo=CPH_TZ).astimezone(UTC)
    s_end = datetime.combine(day_sep, time(17, 0), tzinfo=CPH_TZ).astimezone(UTC)
    shift_freja = _create_shift(
        db_schema,
        employee_id=freja.id,
        starts_at=s_start,
        ends_at=s_end,
        break_minutes=30,
    )
    freja_entry = svc.clock_in(freja, shift_id=shift_freja, now_utc=s_start)

    # Jasmina cannot clock out or submit deviation on Freja's entry (403)
    await login_as(async_client, DEMO_EMAILS["jasmina"])
    co_forbidden = await async_client.post(
        f"/api/v1/time-entries/{freja_entry.id}/clock-out",
        json={},
    )
    assert co_forbidden.status_code == 403
    assert co_forbidden.json()["code"] == "FORBIDDEN_OWNERSHIP"

    dev_forbidden = await async_client.post(
        f"/api/v1/time-entries/{freja_entry.id}/deviation",
        json={
            "requested_clock_in_at": s_start.isoformat(),
            "requested_clock_out_at": s_end.isoformat(),
            "deviation_comment": "Uautoriseret afvigelse",
        },
    )
    assert dev_forbidden.status_code == 403
    assert dev_forbidden.json()["code"] == "FORBIDDEN_OWNERSHIP"

    # Jasmina's period overview sees zero entries in 2026-09 (isolated from Freja)
    jasmina_overview = await async_client.get("/api/v1/time-entries?period=2026-09")
    assert jasmina_overview.status_code == 200
    j_data = jasmina_overview.json()
    assert j_data["pay_period"] == "2026-09"
    assert j_data["entries"] == []
    assert j_data["blocking_count"] == 0
    assert j_data["can_export_payroll"] is True

    # Freja's overview includes her own enriched entry with planned shift timestamps
    await login_as(async_client, DEMO_EMAILS["freja"])
    freja_overview = await async_client.get("/api/v1/time-entries?period=2026-09")
    assert freja_overview.status_code == 200
    f_data = freja_overview.json()
    assert len(f_data["entries"]) == 1
    assert f_data["entries"][0]["id"] == str(freja_entry.id)
    assert f_data["entries"][0]["employee_name"] == freja.full_name
    assert f_data["entries"][0]["planned_starts_at"] is not None
    assert f_data["entries"][0]["planned_break_minutes"] == 30
    assert f_data["blocking_count"] == 1
    assert f_data["can_export_payroll"] is False

    # Manager Anna sees store-wide entries & blocking count
    await login_as(async_client, DEMO_EMAILS["anna"])
    anna_overview = await async_client.get("/api/v1/time-entries?period=2026-09")
    assert anna_overview.status_code == 200
    a_data = anna_overview.json()
    assert len(a_data["entries"]) == 1
    assert a_data["entries"][0]["employee_id"] == str(freja.id)
    assert a_data["blocking_count"] == 1
    assert a_data["can_export_payroll"] is False


@pytest.mark.asyncio
async def test_manager_approve_adjust_return_and_payroll_export_gate_and_csv(
    db_schema: DbHandle,
    started_app: FastAPI,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    """US-19 (T117): hard-block 409, approve/adjust/return audit trail, RBAC 403 & <3s CSV."""
    freja = _lookup_employee(db_schema, DEMO_EMAILS["freja"])
    jasmina = _lookup_employee(db_schema, DEMO_EMAILS["jasmina"])
    anna = _lookup_employee(db_schema, DEMO_EMAILS["anna"])
    svc = started_app.state.time_tracking_service

    # Use an unseeded month 2026-10 for deterministic payroll totals
    # 1. Freja: open clock-in (missing clock-out) on Wed 2026-10-07 14:00
    open_day = date(2026, 10, 7)
    open_start = datetime.combine(open_day, time(14, 0), tzinfo=CPH_TZ).astimezone(UTC)
    _create_shift(
        db_schema,
        employee_id=freja.id,
        starts_at=open_start,
        ends_at=open_start + timedelta(hours=5),
        break_minutes=0,
    )
    open_entry = svc.clock_in(freja, shift_id=None, now_utc=open_start)

    # 2. Jasmina: closed >=6h shift with 0 min break (triggers break_warning_da) + deviation
    sat_day = date(2026, 10, 10)  # Saturday
    sat_start = datetime.combine(sat_day, time(12, 0), tzinfo=CPH_TZ).astimezone(UTC)
    sat_end = datetime.combine(sat_day, time(18, 0), tzinfo=CPH_TZ).astimezone(UTC)
    _create_shift(
        db_schema,
        employee_id=jasmina.id,
        starts_at=sat_start,
        ends_at=sat_end - timedelta(minutes=15),
        break_minutes=30,
    )
    jasmina_ci = svc.clock_in(jasmina, shift_id=None, now_utc=sat_start)
    jasmina_co = svc.clock_out(
        jasmina,
        jasmina_ci.id,
        break_minutes=0,
        now_utc=sat_end,
    )
    assert jasmina_co.status == "AFVENTER_GODKENDELSE"

    # 3. Deactivate Jasmina later AFTER approving her shift to confirm deactivated-with-hours export
    # First verify unauthenticated 401 & employee 403 on approve & export
    assert (
        await async_client.post(
            f"/api/v1/time-entries/{jasmina_co.id}/approve",
            json={"decision": "GODKEND"},
        )
    ).status_code == 401
    assert (await async_client.get("/api/v1/payroll/export?period=2026-10")).status_code == 401

    await login_as(async_client, DEMO_EMAILS["freja"])
    emp_approve = await async_client.post(
        f"/api/v1/time-entries/{jasmina_co.id}/approve",
        json={"decision": "GODKEND"},
    )
    assert emp_approve.status_code == 403
    assert emp_approve.json()["code"] == "FORBIDDEN_ROLE"

    emp_export = await async_client.get("/api/v1/payroll/export?period=2026-10")
    assert emp_export.status_code == 403
    assert emp_export.json()["code"] == "FORBIDDEN_ROLE"

    # Manager Anna views 2026-10 time control with supplements & break warning
    await login_as(async_client, DEMO_EMAILS["anna"])
    overview_resp = await async_client.get("/api/v1/time-entries?period=2026-10")
    assert overview_resp.status_code == 200
    overview = overview_resp.json()
    assert overview["blocking_count"] == 2
    assert overview["can_export_payroll"] is False

    by_id = {row["id"]: row for row in overview["entries"]}
    assert by_id[str(jasmina_co.id)]["supplements"] is not None
    assert by_id[str(jasmina_co.id)]["supplements"]["saturday_hours"] == 3.0
    assert by_id[str(jasmina_co.id)]["break_warning_da"] is not None
    assert by_id[str(open_entry.id)]["supplements"] is None

    # Export is hard-blocked (409 PAYROLL_EXPORT_BLOCKED) listing both unresolved entries
    blocked_resp = await async_client.get("/api/v1/payroll/export?period=2026-10")
    assert blocked_resp.status_code == 409
    blocked_body = blocked_resp.json()
    assert blocked_body["code"] == "PAYROLL_EXPORT_BLOCKED"
    blocked_ids = {item["entry_id"] for item in blocked_body["blocking_entries"]}
    assert blocked_ids == {str(open_entry.id), str(jasmina_co.id)}

    # Manager returns Jasmina's entry (AFVIST_RETUR) -> audit log + employee notification
    return_resp = await async_client.post(
        f"/api/v1/time-entries/{jasmina_co.id}/approve",
        json={
            "decision": "RETURNER",
            "manager_note": "Bekræft venligst 30 min. pause på lørdagsvagten.",
        },
    )
    assert return_resp.status_code == 200
    assert return_resp.json()["status"] == "AFVIST_RETUR"

    with db_schema.uow_factory() as uow:
        jasmina_notifs = uow.notifications.list_for_employee(jasmina.id)
        assert any(
            n.category == "TIME_AND_PAYROLL" and n.link_path == "/timer"
            for n in jasmina_notifs
        )

    # Export STILL blocked while Jasmina's entry is AFVIST_RETUR
    still_blocked = await async_client.get("/api/v1/payroll/export?period=2026-10")
    assert still_blocked.status_code == 409

    # Manager adjusts & approves Jasmina's shift (sets 30 min break) -> MANAGER_ADJUSTED_APPROVED
    adj_jasmina = await async_client.post(
        f"/api/v1/time-entries/{jasmina_co.id}/approve",
        json={
            "decision": "GODKEND",
            "adjusted_break_minutes": 30,
            "manager_note": "Tilføjet 30 min. pause efter aftale",
        },
    )
    assert adj_jasmina.status_code == 200
    assert adj_jasmina.json()["status"] == "GODKENDT"
    assert adj_jasmina.json()["approval_source"] == "MANAGER_APPROVED"
    assert adj_jasmina.json()["break_minutes"] == 30

    # Open entry cannot be 1-click approved without end time (422)
    open_no_end = await async_client.post(
        f"/api/v1/time-entries/{open_entry.id}/approve",
        json={"decision": "GODKEND"},
    )
    assert open_no_end.status_code == 422

    # Manager adjusts & approves Freja's open entry (14:00–20:00, 30 min break)
    open_end = datetime.combine(open_day, time(20, 0), tzinfo=CPH_TZ).astimezone(UTC)
    adj_freja = await async_client.post(
        f"/api/v1/time-entries/{open_entry.id}/approve",
        json={
            "decision": "GODKEND",
            "adjusted_clock_in_at": open_start.isoformat(),
            "adjusted_clock_out_at": open_end.isoformat(),
            "adjusted_break_minutes": 30,
            "manager_note": "Manuel lukning af glemt udstempling",
        },
    )
    assert adj_freja.status_code == 200
    assert adj_freja.json()["status"] == "GODKENDT"
    assert adj_freja.json()["approval_source"] == "MANAGER_APPROVED"

    # Verify immutable audit trails for both entries
    with db_schema.uow_factory() as uow:
        j_logs = uow.time_entries.list_audit_logs(jasmina_co.id)
        assert [log.action for log in j_logs] == [
            "CLOCK_IN",
            "CLOCK_OUT_DEVIATION",
            "MANAGER_REJECTED_RETURN",
            "MANAGER_ADJUSTED_APPROVED",
        ]
        f_logs = uow.time_entries.list_audit_logs(open_entry.id)
        assert [log.action for log in f_logs] == ["CLOCK_IN", "MANAGER_ADJUSTED_APPROVED"]
        assert f_logs[1].actor_id == anna.id

    # Deactivate Jasmina before export -> must still be included in CSV (>0 approved hours)
    deact_resp = await async_client.post(f"/api/v1/employees/{jasmina.id}/deactivate")
    assert deact_resp.status_code == 200

    # Period is now unblocked -> export CSV in < 3 seconds
    t0 = monotonic_time.perf_counter()
    export_resp = await async_client.get("/api/v1/payroll/export?period=2026-10")
    elapsed = monotonic_time.perf_counter() - t0
    assert export_resp.status_code == 200
    assert elapsed < 3.0
    assert export_resp.headers["content-type"].startswith("text/csv")
    assert (
        export_resp.headers["content-disposition"]
        == 'attachment; filename="bodyshift-loengrundlag-2026-10.csv"'
    )
    assert export_resp.content.startswith(UTF8_BOM_BYTES)

    decoded = export_resp.content.decode("utf-8-sig")
    lines = [line for line in decoded.split("\r\n") if line]
    assert lines[0] == (
        "MedarbejderID;Navn;E-mail;Lønperiode;Normaltimer;Aftentimer;"
        "Lørdagstimer;Søn- og helligdagstimer;Timeløn (DKK);Tillæg (DKK);Bruttoløn (DKK)"
    )
    assert len(lines) == 3  # Header + Freja + deactivated Jasmina (0-hour employees excluded)
    assert freja.email in decoded
    assert jasmina.email in decoded
    assert anna.email not in decoded  # 0 approved hours in 2026-10

    # Verify immutable payroll_exports audit row persisted
    with db_schema.uow_factory() as uow:
        export_row = uow.time_entries.get_payroll_export("2026-10")
        assert export_row is not None
        assert export_row.exported_by == anna.id
        assert export_row.employee_count == 2
        assert export_row.total_gross_dkk > Decimal("0.00")
        assert export_row.csv_sha256 == export_resp.headers["x-payroll-sha256"]

    # Re-exporting returns byte-identical frozen snapshot
    second_export = await async_client.get("/api/v1/payroll/export?period=2026-10")
    assert second_export.status_code == 200
    assert second_export.content == export_resp.content

    # Post-export manager modification is locked with 409 PAYROLL_PERIOD_LOCKED
    post_export_edit = await async_client.post(
        f"/api/v1/time-entries/{open_entry.id}/approve",
        json={"decision": "RETURNER", "manager_note": "For sent"},
    )
    assert post_export_edit.status_code == 409
    assert post_export_edit.json()["code"] == "PAYROLL_PERIOD_LOCKED"


@pytest.mark.asyncio
async def test_t167_t168_butikschef_excluded_and_schedule_preview_csv_includes_all_8_staff(
    db_schema: DbHandle,
    started_app: FastAPI,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    """T167 & T168: Exclude Butikschef from Lønkontrol/CSV; prototype schedule_preview CSV."""
    anna = _lookup_employee(db_schema, DEMO_EMAILS["anna"])
    freja = _lookup_employee(db_schema, DEMO_EMAILS["freja"])
    svc = started_app.state.time_tracking_service

    # 1. Manager clock-in in an isolated period (2026-08) must NOT appear in Lønkontrol or block CSV
    aug_day = date(2026, 8, 12)
    aug_start = datetime.combine(aug_day, time(10, 0), tzinfo=CPH_TZ).astimezone(UTC)
    aug_end = datetime.combine(aug_day, time(16, 0), tzinfo=CPH_TZ).astimezone(UTC)
    svc.clock_in(anna, shift_id=None, now_utc=aug_start)

    freja_shift = _create_shift(
        db_schema,
        employee_id=freja.id,
        starts_at=aug_start,
        ends_at=aug_end,
        break_minutes=30,
    )
    f_ci = svc.clock_in(freja, shift_id=freja_shift, now_utc=aug_start)
    f_co = svc.clock_out(freja, f_ci.id, now_utc=aug_end)
    assert f_co.status == "GODKENDT"

    await login_as(async_client, DEMO_EMAILS["anna"])
    aug_overview = await async_client.get("/api/v1/time-entries?period=2026-08")
    assert aug_overview.status_code == 200
    aug_body = aug_overview.json()
    assert aug_body["blocking_count"] == 0
    assert aug_body["can_export_payroll"] is True
    assert all(e["employee_id"] != str(anna.id) for e in aug_body["entries"])
    assert [e["employee_id"] for e in aug_body["entries"]] == [str(freja.id)]

    # Standard payroll export succeeds (not blocked by Anna's open clock-in) and excludes Anna
    aug_export = await async_client.get("/api/v1/payroll/export?period=2026-08")
    assert aug_export.status_code == 200
    aug_csv = aug_export.content.decode("utf-8-sig")
    assert freja.email in aug_csv
    assert anna.email not in aug_csv

    # 2. Schedule-preview CSV requires BUTIKSCHEF (403 for employee)
    await login_as(async_client, DEMO_EMAILS["freja"])
    forbidden_preview = await async_client.get(
        "/api/v1/payroll/export?period=2026-12&source=schedule_preview"
    )
    assert forbidden_preview.status_code == 403

    # 3. Schedule-preview CSV for the seeded published month contains all 8 floor employees,
    #    excludes Butikschef Anna, and does NOT lock the pay period or bypass FR-032.
    await login_as(async_client, DEMO_EMAILS["anna"])
    scheds = (await async_client.get("/api/v1/schedules")).json()
    pub_sched = next(s for s in scheds if s["status"] == "UDGIVET")
    curr_period = pub_sched["start_date"][:7]

    preview_resp = await async_client.get(
        f"/api/v1/payroll/export?period={curr_period}&source=schedule_preview"
    )
    assert preview_resp.status_code == 200, preview_resp.text
    assert preview_resp.content.startswith(UTF8_BOM_BYTES)
    assert (
        preview_resp.headers["content-disposition"]
        == f'attachment; filename="bodyshift-loengrundlag-{curr_period}-vagtplan-eksempel.csv"'
    )

    decoded = preview_resp.content.decode("utf-8-sig")
    lines = [line for line in decoded.split("\r\n") if line]
    assert len(lines) == 9  # Header + all 8 BUTIKSMEDARBEJDER employees
    assert anna.email not in decoded
    for expected_email in (
        "maja@bodyshift.dk",
        "camilla@bodyshift.dk",
        "jasmina@bodyshift.dk",
        "emilie@bodyshift.dk",
        "freja@bodyshift.dk",
        "laura@bodyshift.dk",
        "nadia@bodyshift.dk",
        "sofie@bodyshift.dk",
    ):
        assert expected_email in decoded

    # Period must NOT be locked by preview export
    with db_schema.uow_factory() as uow:
        assert uow.time_entries.get_payroll_export(curr_period) is None
        pending_in_period = uow.time_entries.list_blocking_entries_for_period(curr_period)

    # FR-032 hard-block remains intact when pending time entries exist in period
    if pending_in_period:
        real_export = await async_client.get(f"/api/v1/payroll/export?period={curr_period}")
        assert real_export.status_code == 409
        assert real_export.json()["code"] == "PAYROLL_EXPORT_BLOCKED"
