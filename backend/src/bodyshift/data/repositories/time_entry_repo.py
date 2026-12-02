"""PostgreSQL repository for time entries, immutable audit logs & payroll exports (T105, US-18/19).

Layer 3 (data) ONLY: zero imports from bodyshift.business or bodyshift.presentation.
Invariants:
- `pay_period` strictly matches `YYYY-MM` (`^[0-9]{4}-(0[1-9]|1[0-2])$`)
- `uq_time_entries_single_open_clockin` prevents simultaneous double clock-in per employee
- `time_entry_audit_logs` and `payroll_exports` are strictly immutable (insert-only).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from bodyshift.data.db import DataError, run_db_operation
from bodyshift.data.records import (
    PayrollExportRecord,
    TimeEntryAuditLogRecord,
    TimeEntryRecord,
)

ConnectionSource = psycopg.Connection[Any] | Callable[[], psycopg.Connection[Any]]

_UNSET: Any = object()

PAY_PERIOD_PATTERN = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")
VALID_TIME_ENTRY_STATUSES = frozenset(
    {"REGISTRERET", "AFVENTER_GODKENDELSE", "GODKENDT", "AFVIST_RETUR"}
)
VALID_APPROVAL_SOURCES = frozenset({"AUTO_WITHIN_5M", "MANAGER_APPROVED"})
VALID_AUDIT_ACTIONS = frozenset(
    {
        "CLOCK_IN",
        "CLOCK_OUT_AUTO_APPROVED",
        "CLOCK_OUT_DEVIATION",
        "DEVIATION_SUBMITTED",
        "MANAGER_APPROVED",
        "MANAGER_ADJUSTED_APPROVED",
        "MANAGER_REJECTED_RETURN",
    }
)

_TIME_ENTRY_COLUMNS = """
    id, employee_id, shift_id, pay_period, clock_in_at, clock_out_at,
    break_minutes, requested_clock_in_at, requested_clock_out_at,
    deviation_comment, manager_note, status, approved_by, approval_source,
    approved_at, created_at, updated_at
"""


def _validate_pay_period(pay_period: str) -> str:
    cleaned = pay_period.strip()
    if not PAY_PERIOD_PATTERN.match(cleaned):
        raise ValueError(f"Invalid pay_period format (expected YYYY-MM): {pay_period!r}")
    return cleaned


def _row_to_time_entry(row: dict[str, Any]) -> TimeEntryRecord:
    return TimeEntryRecord(
        id=row["id"],
        employee_id=row["employee_id"],
        shift_id=row["shift_id"],
        pay_period=row["pay_period"],
        clock_in_at=row["clock_in_at"],
        clock_out_at=row["clock_out_at"],
        break_minutes=row["break_minutes"],
        requested_clock_in_at=row["requested_clock_in_at"],
        requested_clock_out_at=row["requested_clock_out_at"],
        deviation_comment=row["deviation_comment"],
        manager_note=row["manager_note"],
        status=row["status"],
        approved_by=row["approved_by"],
        approval_source=row["approval_source"],
        approved_at=row["approved_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_audit_log(row: dict[str, Any]) -> TimeEntryAuditLogRecord:
    return TimeEntryAuditLogRecord(
        id=row["id"],
        time_entry_id=row["time_entry_id"],
        actor_id=row["actor_id"],
        action=row["action"],
        previous_snapshot=row["previous_snapshot"],
        new_snapshot=row["new_snapshot"],
        created_at=row["created_at"],
    )


def _row_to_payroll_export(row: dict[str, Any]) -> PayrollExportRecord:
    return PayrollExportRecord(
        id=row["id"],
        pay_period=row["pay_period"],
        exported_by=row["exported_by"],
        employee_count=row["employee_count"],
        total_gross_dkk=row["total_gross_dkk"],
        csv_content=row["csv_content"],
        csv_sha256=row["csv_sha256"],
        exported_at=row["exported_at"],
    )


class TimeEntryRepository:
    """Parameterised SQL repository for time entries, audit logs & payroll exports."""

    def __init__(self, conn: ConnectionSource) -> None:
        self._conn_source = conn

    @property
    def _conn(self) -> psycopg.Connection[Any]:
        return (
            self._conn_source()
            if callable(self._conn_source)
            else self._conn_source
        )

    def get_open_entry_for_employee(self, employee_id: UUID) -> TimeEntryRecord | None:
        """Return the employee's active open clock-in (`clock_out_at IS NULL`), if any."""

        def _exec() -> TimeEntryRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_TIME_ENTRY_COLUMNS}
                    FROM time_entries
                    WHERE employee_id = %s AND clock_out_at IS NULL
                    LIMIT 1
                    """,
                    (employee_id,),
                )
                row = cur.fetchone()
                return _row_to_time_entry(row) if row is not None else None

        return run_db_operation(_exec)

    def get_by_id(
        self,
        entry_id: UUID,
        *,
        for_update: bool = False,
    ) -> TimeEntryRecord | None:
        """Fetch a single time entry by ID, optionally acquiring `FOR UPDATE` row lock."""
        lock_sql = " FOR UPDATE" if for_update else ""

        def _exec() -> TimeEntryRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_TIME_ENTRY_COLUMNS}
                    FROM time_entries
                    WHERE id = %s{lock_sql}
                    """,
                    (entry_id,),
                )
                row = cur.fetchone()
                return _row_to_time_entry(row) if row is not None else None

        return run_db_operation(_exec)

    def list_by_period(
        self,
        pay_period: str,
        *,
        employee_id: UUID | None = None,
    ) -> list[TimeEntryRecord]:
        """List all time entries in `pay_period` (`YYYY-MM`), optionally scoped to one employee."""
        period = _validate_pay_period(pay_period)

        def _exec() -> list[TimeEntryRecord]:
            with self._conn.cursor() as cur:
                if employee_id is not None:
                    cur.execute(
                        f"""
                        SELECT {_TIME_ENTRY_COLUMNS}
                        FROM time_entries
                        WHERE pay_period = %s AND employee_id = %s
                        ORDER BY clock_in_at DESC, id DESC
                        """,
                        (period, employee_id),
                    )
                else:
                    cur.execute(
                        f"""
                        SELECT {_TIME_ENTRY_COLUMNS}
                        FROM time_entries
                        WHERE pay_period = %s
                        ORDER BY clock_in_at DESC, id DESC
                        """,
                        (period,),
                    )
                return [_row_to_time_entry(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def create_clock_in(
        self,
        *,
        employee_id: UUID,
        shift_id: UUID | None,
        pay_period: str,
        clock_in_at: datetime,
        break_minutes: int = 0,
        status: str = "REGISTRERET",
    ) -> TimeEntryRecord:
        """Insert a new open clock-in row (unique partial index prevents double clock-in)."""
        period = _validate_pay_period(pay_period)
        if status not in VALID_TIME_ENTRY_STATUSES:
            raise ValueError(f"Unsupported time_entry status: {status!r}")
        if break_minutes < 0:
            raise ValueError(f"break_minutes must be >= 0, got {break_minutes}")

        def _exec() -> TimeEntryRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    INSERT INTO time_entries (
                        employee_id, shift_id, pay_period, clock_in_at,
                        break_minutes, status
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING {_TIME_ENTRY_COLUMNS}
                    """,
                    (employee_id, shift_id, period, clock_in_at, break_minutes, status),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to create clock-in time entry.")
                return _row_to_time_entry(row)

        return run_db_operation(_exec)

    def update_clock_out(
        self,
        entry_id: UUID,
        *,
        clock_out_at: datetime,
        break_minutes: int,
        status: str,
        approval_source: str | None = None,
        approved_at: datetime | None = None,
    ) -> TimeEntryRecord | None:
        """Close an open clock-in with clock-out timestamp, break minutes, and evaluated status."""
        if status not in VALID_TIME_ENTRY_STATUSES:
            raise ValueError(f"Unsupported time_entry status: {status!r}")
        if approval_source is not None and approval_source not in VALID_APPROVAL_SOURCES:
            raise ValueError(f"Unsupported approval_source: {approval_source!r}")
        if break_minutes < 0:
            raise ValueError(f"break_minutes must be >= 0, got {break_minutes}")

        def _exec() -> TimeEntryRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE time_entries
                    SET clock_out_at = %s,
                        break_minutes = %s,
                        status = %s,
                        approval_source = %s,
                        approved_at = %s,
                        updated_at = NOW()
                    WHERE id = %s
                    RETURNING {_TIME_ENTRY_COLUMNS}
                    """,
                    (
                        clock_out_at,
                        break_minutes,
                        status,
                        approval_source,
                        approved_at,
                        entry_id,
                    ),
                )
                row = cur.fetchone()
                return _row_to_time_entry(row) if row is not None else None

        return run_db_operation(_exec)

    def submit_deviation(
        self,
        entry_id: UUID,
        *,
        requested_clock_in_at: datetime,
        requested_clock_out_at: datetime,
        break_minutes: int,
        deviation_comment: str,
        clock_in_at: Any = _UNSET,
        clock_out_at: Any = _UNSET,
    ) -> TimeEntryRecord | None:
        """Record an employee deviation correction and transition entry to AFVENTER_GODKENDELSE."""
        if break_minutes < 0:
            raise ValueError(f"break_minutes must be >= 0, got {break_minutes}")

        assignments = [
            "requested_clock_in_at = %s",
            "requested_clock_out_at = %s",
            "break_minutes = %s",
            "deviation_comment = %s",
            "status = 'AFVENTER_GODKENDELSE'",
            "approval_source = NULL",
            "approved_by = NULL",
            "approved_at = NULL",
            "updated_at = NOW()",
        ]
        params: list[Any] = [
            requested_clock_in_at,
            requested_clock_out_at,
            break_minutes,
            deviation_comment,
        ]
        if clock_in_at is not _UNSET:
            assignments.append("clock_in_at = %s")
            params.append(clock_in_at)
        if clock_out_at is not _UNSET:
            assignments.append("clock_out_at = %s")
            params.append(clock_out_at)
        params.append(entry_id)

        def _exec() -> TimeEntryRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE time_entries
                    SET {", ".join(assignments)}
                    WHERE id = %s
                    RETURNING {_TIME_ENTRY_COLUMNS}
                    """,
                    tuple(params),
                )
                row = cur.fetchone()
                return _row_to_time_entry(row) if row is not None else None

        return run_db_operation(_exec)

    def apply_manager_decision(
        self,
        entry_id: UUID,
        *,
        status: str,
        approved_by: UUID | None,
        approval_source: str | None,
        approved_at: datetime | None,
        manager_note: str | None = None,
        clock_in_at: Any = _UNSET,
        clock_out_at: Any = _UNSET,
        break_minutes: Any = _UNSET,
    ) -> TimeEntryRecord | None:
        """Apply manager approve, adjust-and-approve, or return decision (`US-19`)."""
        if status not in VALID_TIME_ENTRY_STATUSES:
            raise ValueError(f"Unsupported time_entry status: {status!r}")
        if approval_source is not None and approval_source not in VALID_APPROVAL_SOURCES:
            raise ValueError(f"Unsupported approval_source: {approval_source!r}")

        assignments = [
            "status = %s",
            "approved_by = %s",
            "approval_source = %s",
            "approved_at = %s",
            "manager_note = %s",
            "updated_at = NOW()",
        ]
        params: list[Any] = [
            status,
            approved_by,
            approval_source,
            approved_at,
            manager_note,
        ]
        if clock_in_at is not _UNSET:
            assignments.append("clock_in_at = %s")
            params.append(clock_in_at)
        if clock_out_at is not _UNSET:
            assignments.append("clock_out_at = %s")
            params.append(clock_out_at)
        if break_minutes is not _UNSET:
            if break_minutes < 0:
                raise ValueError(f"break_minutes must be >= 0, got {break_minutes}")
            assignments.append("break_minutes = %s")
            params.append(break_minutes)
        params.append(entry_id)

        def _exec() -> TimeEntryRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE time_entries
                    SET {", ".join(assignments)}
                    WHERE id = %s
                    RETURNING {_TIME_ENTRY_COLUMNS}
                    """,
                    tuple(params),
                )
                row = cur.fetchone()
                return _row_to_time_entry(row) if row is not None else None

        return run_db_operation(_exec)

    def insert_audit_log(
        self,
        *,
        time_entry_id: UUID,
        actor_id: UUID | None,
        action: str,
        previous_snapshot: dict[str, Any] | None,
        new_snapshot: dict[str, Any],
    ) -> TimeEntryAuditLogRecord:
        """Insert an immutable audit snapshot into `time_entry_audit_logs` (insert-only)."""
        if action not in VALID_AUDIT_ACTIONS:
            raise ValueError(f"Unsupported time_entry audit action: {action!r}")

        def _exec() -> TimeEntryAuditLogRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO time_entry_audit_logs (
                        time_entry_id, actor_id, action, previous_snapshot, new_snapshot
                    )
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING
                        id, time_entry_id, actor_id, action,
                        previous_snapshot, new_snapshot, created_at
                    """,
                    (
                        time_entry_id,
                        actor_id,
                        action,
                        Jsonb(previous_snapshot) if previous_snapshot is not None else None,
                        Jsonb(new_snapshot),
                    ),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to insert time entry audit log.")
                return _row_to_audit_log(row)

        return run_db_operation(_exec)

    def list_audit_logs(self, time_entry_id: UUID) -> list[TimeEntryAuditLogRecord]:
        """List immutable audit log snapshots for `time_entry_id` chronologically."""

        def _exec() -> list[TimeEntryAuditLogRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        id, time_entry_id, actor_id, action,
                        previous_snapshot, new_snapshot, created_at
                    FROM time_entry_audit_logs
                    WHERE time_entry_id = %s
                    ORDER BY created_at ASC, id ASC
                    """,
                    (time_entry_id,),
                )
                return [_row_to_audit_log(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def list_blocking_entries_for_period(self, pay_period: str) -> list[TimeEntryRecord]:
        """Return all open clock-ins and non-approved entries blocking payroll export (`FR-032`)."""
        period = _validate_pay_period(pay_period)

        def _exec() -> list[TimeEntryRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_TIME_ENTRY_COLUMNS}
                    FROM time_entries
                    WHERE pay_period = %s
                      AND (
                          clock_out_at IS NULL
                          OR status IN ('REGISTRERET', 'AFVENTER_GODKENDELSE', 'AFVIST_RETUR')
                      )
                    ORDER BY clock_in_at ASC, id ASC
                    """,
                    (period,),
                )
                return [_row_to_time_entry(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def get_payroll_export(self, pay_period: str) -> PayrollExportRecord | None:
        """Return frozen `payroll_exports` snapshot for `pay_period`, or `None` if unexported."""
        period = _validate_pay_period(pay_period)

        def _exec() -> PayrollExportRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        id, pay_period, exported_by, employee_count,
                        total_gross_dkk, csv_content, csv_sha256, exported_at
                    FROM payroll_exports
                    WHERE pay_period = %s
                    """,
                    (period,),
                )
                row = cur.fetchone()
                return _row_to_payroll_export(row) if row is not None else None

        return run_db_operation(_exec)

    def insert_payroll_export(
        self,
        *,
        pay_period: str,
        exported_by: UUID,
        employee_count: int,
        total_gross_dkk: Decimal,
        csv_content: str,
        csv_sha256: str,
    ) -> PayrollExportRecord:
        """Persist an immutable frozen `salary.dk` CSV export snapshot for `pay_period`."""
        period = _validate_pay_period(pay_period)

        def _exec() -> PayrollExportRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO payroll_exports (
                        pay_period, exported_by, employee_count,
                        total_gross_dkk, csv_content, csv_sha256
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING
                        id, pay_period, exported_by, employee_count,
                        total_gross_dkk, csv_content, csv_sha256, exported_at
                    """,
                    (
                        period,
                        exported_by,
                        employee_count,
                        total_gross_dkk,
                        csv_content,
                        csv_sha256,
                    ),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to insert payroll export snapshot.")
                return _row_to_payroll_export(row)

        return run_db_operation(_exec)
