"""PostgreSQL repository for schedules, shifts, tombstones, overrides & confirmations (T039).

Layer 3 (data) ONLY: zero imports from bodyshift.business or bodyshift.presentation.
Invariant (Principle VI): `compliance_overrides` is strictly immutable (insert-only).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import Any
from uuid import UUID

import psycopg

from bodyshift.data.db import DataError, run_db_operation
from bodyshift.data.records import (
    ComplianceOverrideRecord,
    ScheduleRecord,
    ShiftAssignmentTombstoneRecord,
    ShiftChangeConfirmationRecord,
    ShiftRecord,
    TimeEntryRecord,
)

ConnectionSource = psycopg.Connection[Any] | Callable[[], psycopg.Connection[Any]]

_UNSET: Any = object()

VALID_SCHEDULE_STATUSES = frozenset({"KLADDE", "UDGIVET"})
VALID_OPEN_STATUSES = frozenset({"NONE", "LEDIG_VAGT", "LEDIG_GRUNDET_SYGDOM"})
VALID_OVERRIDE_CONTEXTS = frozenset({"SHIFT_SAVE", "SCHEDULE_PUBLISH", "SWAP_APPROVAL"})
VALID_CONFIRMATION_REASONS = frozenset({"EMERGENCY_OVERRIDE", "SHORT_NOTICE_EDIT"})
VALID_CONFIRMATION_STATUSES = frozenset({"AFVENTER_MEDARBEJDER", "ACCEPTERET", "AFVIST"})


def _row_to_schedule(row: dict[str, Any]) -> ScheduleRecord:
    return ScheduleRecord(
        id=row["id"],
        planning_period_id=row["planning_period_id"],
        name=row["name"],
        start_date=row["start_date"],
        end_date=row["end_date"],
        status=row["status"],
        published_at=row["published_at"],
        published_by=row["published_by"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_shift(row: dict[str, Any]) -> ShiftRecord:
    return ShiftRecord(
        id=row["id"],
        schedule_id=row["schedule_id"],
        shift_type_id=row["shift_type_id"],
        employee_id=row["employee_id"],
        local_date=row["local_date"],
        starts_at=row["starts_at"],
        ends_at=row["ends_at"],
        break_minutes=row["break_minutes"],
        open_status=row["open_status"],
        is_sick_reported=row["is_sick_reported"],
        version=row["version"],
        notes=row["notes"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_tombstone(row: dict[str, Any]) -> ShiftAssignmentTombstoneRecord:
    return ShiftAssignmentTombstoneRecord(
        id=row["id"],
        shift_id=row["shift_id"],
        employee_id=row["employee_id"],
        starts_at=row["starts_at"],
        ends_at=row["ends_at"],
        sequence=row["sequence"],
        cancelled_at=row["cancelled_at"],
    )


def _row_to_override(row: dict[str, Any]) -> ComplianceOverrideRecord:
    return ComplianceOverrideRecord(
        id=row["id"],
        context_type=row["context_type"],
        schedule_id=row["schedule_id"],
        shift_id=row["shift_id"],
        swap_request_id=row["swap_request_id"],
        rule_code=row["rule_code"],
        warning_message_da=row["warning_message_da"],
        justification=row["justification"],
        manager_id=row["manager_id"],
        created_at=row["created_at"],
    )


def _row_to_confirmation(row: dict[str, Any]) -> ShiftChangeConfirmationRecord:
    return ShiftChangeConfirmationRecord(
        id=row["id"],
        shift_id=row["shift_id"],
        employee_id=row["employee_id"],
        reason_type=row["reason_type"],
        override_id=row["override_id"],
        previous_starts_at=row["previous_starts_at"],
        previous_ends_at=row["previous_ends_at"],
        new_starts_at=row["new_starts_at"],
        new_ends_at=row["new_ends_at"],
        status=row["status"],
        employee_note=row["employee_note"],
        responded_at=row["responded_at"],
        created_at=row["created_at"],
    )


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


_SHIFT_COLUMNS = """
    id, schedule_id, shift_type_id, employee_id, local_date,
    starts_at, ends_at, break_minutes, open_status, is_sick_reported,
    version, notes, created_at, updated_at
"""


class ScheduleRepository:
    """Parameterised SQL repository for schedules, shifts, tombstones & compliance logs."""

    def __init__(self, conn: ConnectionSource) -> None:
        self._conn_source = conn

    @property
    def _conn(self) -> psycopg.Connection[Any]:
        return (
            self._conn_source()
            if callable(self._conn_source)
            else self._conn_source
        )

    def list_schedules(self, *, status: str | None = None) -> list[ScheduleRecord]:
        if status is not None and status not in VALID_SCHEDULE_STATUSES:
            raise ValueError(f"Unsupported schedule status: {status!r}")

        def _exec() -> list[ScheduleRecord]:
            with self._conn.cursor() as cur:
                if status is not None:
                    cur.execute(
                        """
                        SELECT
                            id, planning_period_id, name, start_date, end_date,
                            status, published_at, published_by, created_at, updated_at
                        FROM schedules
                        WHERE status = %s
                        ORDER BY start_date DESC, created_at DESC
                        """,
                        (status,),
                    )
                else:
                    cur.execute(
                        """
                        SELECT
                            id, planning_period_id, name, start_date, end_date,
                            status, published_at, published_by, created_at, updated_at
                        FROM schedules
                        ORDER BY start_date DESC, created_at DESC
                        """
                    )
                return [_row_to_schedule(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def get_schedule(self, schedule_id: UUID) -> ScheduleRecord | None:
        def _exec() -> ScheduleRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        id, planning_period_id, name, start_date, end_date,
                        status, published_at, published_by, created_at, updated_at
                    FROM schedules
                    WHERE id = %s
                    """,
                    (schedule_id,),
                )
                row = cur.fetchone()
                return _row_to_schedule(row) if row is not None else None

        return run_db_operation(_exec)

    def create_schedule(
        self,
        *,
        name: str,
        start_date: date,
        end_date: date,
        planning_period_id: UUID | None = None,
        status: str = "KLADDE",
    ) -> ScheduleRecord:
        if status not in VALID_SCHEDULE_STATUSES:
            raise ValueError(f"Unsupported schedule status: {status!r}")

        def _exec() -> ScheduleRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO schedules (
                        planning_period_id, name, start_date, end_date, status
                    )
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING
                        id, planning_period_id, name, start_date, end_date,
                        status, published_at, published_by, created_at, updated_at
                    """,
                    (planning_period_id, name.strip(), start_date, end_date, status),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to create schedule.")
                return _row_to_schedule(row)

        return run_db_operation(_exec)

    def update_schedule_status(
        self,
        schedule_id: UUID,
        *,
        status: str,
        published_by: UUID | None = None,
        published_at: datetime | None = None,
    ) -> ScheduleRecord | None:
        if status not in VALID_SCHEDULE_STATUSES:
            raise ValueError(f"Unsupported schedule status: {status!r}")

        def _exec() -> ScheduleRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE schedules
                    SET status = %s,
                        published_by = COALESCE(%s, published_by),
                        published_at = COALESCE(%s, published_at),
                        updated_at = NOW()
                    WHERE id = %s
                    RETURNING
                        id, planning_period_id, name, start_date, end_date,
                        status, published_at, published_by, created_at, updated_at
                    """,
                    (status, published_by, published_at, schedule_id),
                )
                row = cur.fetchone()
                return _row_to_schedule(row) if row is not None else None

        return run_db_operation(_exec)

    def list_shifts_for_schedule(self, schedule_id: UUID) -> list[ShiftRecord]:
        def _exec() -> list[ShiftRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_SHIFT_COLUMNS}
                    FROM shifts
                    WHERE schedule_id = %s
                    ORDER BY starts_at ASC, id ASC
                    """,
                    (schedule_id,),
                )
                return [_row_to_shift(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def list_published_shifts_for_employee(
        self,
        employee_id: UUID,
    ) -> list[ShiftRecord]:
        """Return all published (`UDGIVET`) shifts assigned to `employee_id`, chronological."""

        def _exec() -> list[ShiftRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        s.id, s.schedule_id, s.shift_type_id, s.employee_id, s.local_date,
                        s.starts_at, s.ends_at, s.break_minutes, s.open_status,
                        s.is_sick_reported, s.version, s.notes, s.created_at, s.updated_at
                    FROM shifts s
                    JOIN schedules sc ON sc.id = s.schedule_id
                    WHERE s.employee_id = %s
                      AND sc.status = 'UDGIVET'
                    ORDER BY s.starts_at ASC, s.id ASC
                    """,
                    (employee_id,),
                )
                return [_row_to_shift(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def list_open_published_shifts(self, now_utc: datetime) -> list[ShiftRecord]:
        """Return upcoming published shifts posted as `LEDIG_VAGT` or `LEDIG_GRUNDET_SYGDOM`."""

        def _exec() -> list[ShiftRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        s.id, s.schedule_id, s.shift_type_id, s.employee_id, s.local_date,
                        s.starts_at, s.ends_at, s.break_minutes, s.open_status,
                        s.is_sick_reported, s.version, s.notes, s.created_at, s.updated_at
                    FROM shifts s
                    JOIN schedules sc ON sc.id = s.schedule_id
                    WHERE sc.status = 'UDGIVET'
                      AND s.open_status IN ('LEDIG_VAGT', 'LEDIG_GRUNDET_SYGDOM')
                      AND s.starts_at > %s
                    ORDER BY s.starts_at ASC, s.id ASC
                    """,
                    (now_utc,),
                )
                return [_row_to_shift(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def list_shifts_in_window(
        self,
        window_start: datetime,
        window_end: datetime,
        *,
        employee_id: UUID | None = None,
        schedule_status: str | None = None,
    ) -> list[ShiftRecord]:
        """Return shifts overlapping [window_start, window_end) optionally filtered."""
        clauses = ["s.starts_at < %s", "s.ends_at > %s"]
        params: list[Any] = [window_end, window_start]
        join_sql = ""
        if employee_id is not None:
            clauses.append("s.employee_id = %s")
            params.append(employee_id)
        if schedule_status is not None:
            if schedule_status not in VALID_SCHEDULE_STATUSES:
                raise ValueError(f"Unsupported schedule status: {schedule_status!r}")
            join_sql = "JOIN schedules sc ON sc.id = s.schedule_id"
            clauses.append("sc.status = %s")
            params.append(schedule_status)

        def _exec() -> list[ShiftRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT
                        s.id, s.schedule_id, s.shift_type_id, s.employee_id, s.local_date,
                        s.starts_at, s.ends_at, s.break_minutes, s.open_status,
                        s.is_sick_reported, s.version, s.notes, s.created_at, s.updated_at
                    FROM shifts s
                    {join_sql}
                    WHERE {' AND '.join(clauses)}
                    ORDER BY s.starts_at ASC, s.id ASC
                    """,
                    tuple(params),
                )
                return [_row_to_shift(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def list_closed_time_entries_in_window(
        self,
        window_start: datetime,
        window_end: datetime,
        *,
        employee_id: UUID | None = None,
    ) -> list[TimeEntryRecord]:
        """Return closed `time_entries` (`clock_out_at IS NOT NULL`) overlapping window."""
        clauses = [
            "clock_out_at IS NOT NULL",
            "clock_in_at < %s",
            "clock_out_at > %s",
        ]
        params: list[Any] = [window_end, window_start]
        if employee_id is not None:
            clauses.append("employee_id = %s")
            params.append(employee_id)

        def _exec() -> list[TimeEntryRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT
                        id, employee_id, shift_id, pay_period, clock_in_at, clock_out_at,
                        break_minutes, requested_clock_in_at, requested_clock_out_at,
                        deviation_comment, manager_note, status, approved_by,
                        approval_source, approved_at, created_at, updated_at
                    FROM time_entries
                    WHERE {' AND '.join(clauses)}
                    ORDER BY clock_in_at ASC, id ASC
                    """,
                    tuple(params),
                )
                return [_row_to_time_entry(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def get_shift(self, shift_id: UUID, *, for_update: bool = False) -> ShiftRecord | None:
        lock_sql = " FOR UPDATE" if for_update else ""

        def _exec() -> ShiftRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_SHIFT_COLUMNS}
                    FROM shifts
                    WHERE id = %s{lock_sql}
                    """,
                    (shift_id,),
                )
                row = cur.fetchone()
                return _row_to_shift(row) if row is not None else None

        return run_db_operation(_exec)

    def create_shift(
        self,
        *,
        schedule_id: UUID,
        shift_type_id: UUID,
        employee_id: UUID | None,
        local_date: date,
        starts_at: datetime,
        ends_at: datetime,
        break_minutes: int,
        open_status: str = "NONE",
        is_sick_reported: bool = False,
        notes: str | None = None,
    ) -> ShiftRecord:
        if open_status not in VALID_OPEN_STATUSES:
            raise ValueError(f"Unsupported open_status: {open_status!r}")

        def _exec() -> ShiftRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    INSERT INTO shifts (
                        schedule_id, shift_type_id, employee_id, local_date,
                        starts_at, ends_at, break_minutes, open_status,
                        is_sick_reported, notes
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING {_SHIFT_COLUMNS}
                    """,
                    (
                        schedule_id,
                        shift_type_id,
                        employee_id,
                        local_date,
                        starts_at,
                        ends_at,
                        break_minutes,
                        open_status,
                        is_sick_reported,
                        notes,
                    ),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to create shift.")
                return _row_to_shift(row)

        return run_db_operation(_exec)

    def update_shift(
        self,
        shift_id: UUID,
        *,
        shift_type_id: UUID | None = None,
        employee_id: Any = _UNSET,
        local_date: date | None = None,
        starts_at: datetime | None = None,
        ends_at: datetime | None = None,
        break_minutes: int | None = None,
        open_status: str | None = None,
        is_sick_reported: bool | None = None,
        notes: Any = _UNSET,
        increment_version: bool = True,
    ) -> ShiftRecord | None:
        assignments: list[str] = []
        params: list[Any] = []

        if shift_type_id is not None:
            assignments.append("shift_type_id = %s")
            params.append(shift_type_id)
        if employee_id is not _UNSET:
            assignments.append("employee_id = %s")
            params.append(employee_id)
        if local_date is not None:
            assignments.append("local_date = %s")
            params.append(local_date)
        if starts_at is not None:
            assignments.append("starts_at = %s")
            params.append(starts_at)
        if ends_at is not None:
            assignments.append("ends_at = %s")
            params.append(ends_at)
        if break_minutes is not None:
            assignments.append("break_minutes = %s")
            params.append(break_minutes)
        if open_status is not None:
            if open_status not in VALID_OPEN_STATUSES:
                raise ValueError(f"Unsupported open_status: {open_status!r}")
            assignments.append("open_status = %s")
            params.append(open_status)
        if is_sick_reported is not None:
            assignments.append("is_sick_reported = %s")
            params.append(is_sick_reported)
        if notes is not _UNSET:
            assignments.append("notes = %s")
            params.append(notes)
        if increment_version:
            assignments.append("version = version + 1")

        def _exec() -> ShiftRecord | None:
            if not assignments:
                return self.get_shift(shift_id)
            assignments.append("updated_at = NOW()")
            params.append(shift_id)
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE shifts
                    SET {', '.join(assignments)}
                    WHERE id = %s
                    RETURNING {_SHIFT_COLUMNS}
                    """,
                    tuple(params),
                )
                row = cur.fetchone()
                return _row_to_shift(row) if row is not None else None

        return run_db_operation(_exec)

    def delete_shift(self, shift_id: UUID) -> bool:
        def _exec() -> bool:
            with self._conn.cursor() as cur:
                cur.execute("DELETE FROM shifts WHERE id = %s", (shift_id,))
                return cur.rowcount > 0

        return run_db_operation(_exec)

    def delete_shifts_in_date_range(
        self,
        schedule_id: UUID,
        *,
        start_date: date,
        end_date: date,
    ) -> int:
        """Delete all shifts in `schedule_id` falling on `local_date` within [start, end]."""

        def _exec() -> int:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    DELETE FROM shifts
                    WHERE schedule_id = %s
                      AND local_date BETWEEN %s AND %s
                    """,
                    (schedule_id, start_date, end_date),
                )
                return cur.rowcount

        return run_db_operation(_exec)

    def create_tombstone(
        self,
        *,
        shift_id: UUID,
        employee_id: UUID,
        starts_at: datetime,
        ends_at: datetime,
        sequence: int,
    ) -> ShiftAssignmentTombstoneRecord:
        def _exec() -> ShiftAssignmentTombstoneRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO shift_assignment_tombstones (
                        shift_id, employee_id, starts_at, ends_at, sequence
                    )
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING id, shift_id, employee_id, starts_at, ends_at, sequence, cancelled_at
                    """,
                    (shift_id, employee_id, starts_at, ends_at, sequence),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to create shift assignment tombstone.")
                return _row_to_tombstone(row)

        return run_db_operation(_exec)

    def list_tombstones_for_employee(
        self,
        employee_id: UUID,
        *,
        since: datetime | None = None,
    ) -> list[ShiftAssignmentTombstoneRecord]:
        def _exec() -> list[ShiftAssignmentTombstoneRecord]:
            with self._conn.cursor() as cur:
                if since is not None:
                    cur.execute(
                        """
                        SELECT id, shift_id, employee_id, starts_at, ends_at, sequence, cancelled_at
                        FROM shift_assignment_tombstones
                        WHERE employee_id = %s AND cancelled_at >= %s
                        ORDER BY cancelled_at DESC
                        """,
                        (employee_id, since),
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, shift_id, employee_id, starts_at, ends_at, sequence, cancelled_at
                        FROM shift_assignment_tombstones
                        WHERE employee_id = %s
                        ORDER BY cancelled_at DESC
                        """,
                        (employee_id,),
                    )
                return [_row_to_tombstone(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def insert_compliance_override(
        self,
        *,
        context_type: str,
        schedule_id: UUID | None,
        shift_id: UUID | None,
        swap_request_id: UUID | None,
        rule_code: str,
        warning_message_da: str,
        justification: str,
        manager_id: UUID,
    ) -> ComplianceOverrideRecord:
        """Insert an immutable audit record into `compliance_overrides` (no update/delete)."""
        if context_type not in VALID_OVERRIDE_CONTEXTS:
            raise ValueError(f"Unsupported override context_type: {context_type!r}")

        def _exec() -> ComplianceOverrideRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO compliance_overrides (
                        context_type, schedule_id, shift_id, swap_request_id,
                        rule_code, warning_message_da, justification, manager_id
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING
                        id, context_type, schedule_id, shift_id, swap_request_id,
                        rule_code, warning_message_da, justification, manager_id, created_at
                    """,
                    (
                        context_type,
                        schedule_id,
                        shift_id,
                        swap_request_id,
                        rule_code,
                        warning_message_da,
                        justification.strip(),
                        manager_id,
                    ),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to insert compliance override.")
                return _row_to_override(row)

        return run_db_operation(_exec)

    def list_overrides_for_schedule(self, schedule_id: UUID) -> list[ComplianceOverrideRecord]:
        def _exec() -> list[ComplianceOverrideRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        id, context_type, schedule_id, shift_id, swap_request_id,
                        rule_code, warning_message_da, justification, manager_id, created_at
                    FROM compliance_overrides
                    WHERE schedule_id = %s
                    ORDER BY created_at DESC
                    """,
                    (schedule_id,),
                )
                return [_row_to_override(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def create_change_confirmation(
        self,
        *,
        shift_id: UUID,
        employee_id: UUID,
        reason_type: str,
        override_id: UUID | None,
        previous_starts_at: datetime | None,
        previous_ends_at: datetime | None,
        new_starts_at: datetime,
        new_ends_at: datetime,
    ) -> ShiftChangeConfirmationRecord:
        if reason_type not in VALID_CONFIRMATION_REASONS:
            raise ValueError(f"Unsupported confirmation reason_type: {reason_type!r}")

        def _exec() -> ShiftChangeConfirmationRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO shift_change_confirmations (
                        shift_id, employee_id, reason_type, override_id,
                        previous_starts_at, previous_ends_at, new_starts_at, new_ends_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING
                        id, shift_id, employee_id, reason_type, override_id,
                        previous_starts_at, previous_ends_at, new_starts_at, new_ends_at,
                        status, employee_note, responded_at, created_at
                    """,
                    (
                        shift_id,
                        employee_id,
                        reason_type,
                        override_id,
                        previous_starts_at,
                        previous_ends_at,
                        new_starts_at,
                        new_ends_at,
                    ),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to create shift change confirmation.")
                return _row_to_confirmation(row)

        return run_db_operation(_exec)

    def list_change_confirmations(
        self,
        *,
        employee_id: UUID | None = None,
        status: str | None = None,
        shift_ids: Sequence[UUID] | None = None,
    ) -> list[ShiftChangeConfirmationRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if employee_id is not None:
            clauses.append("employee_id = %s")
            params.append(employee_id)
        if status is not None:
            if status not in VALID_CONFIRMATION_STATUSES:
                raise ValueError(f"Unsupported confirmation status: {status!r}")
            clauses.append("status = %s")
            params.append(status)
        if shift_ids is not None:
            if not shift_ids:
                return []
            clauses.append("shift_id = ANY(%s)")
            params.append(list(shift_ids))

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        def _exec() -> list[ShiftChangeConfirmationRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT
                        id, shift_id, employee_id, reason_type, override_id,
                        previous_starts_at, previous_ends_at, new_starts_at, new_ends_at,
                        status, employee_note, responded_at, created_at
                    FROM shift_change_confirmations
                    {where_sql}
                    ORDER BY created_at DESC
                    """,
                    tuple(params),
                )
                return [_row_to_confirmation(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def get_change_confirmation(
        self,
        confirmation_id: UUID,
    ) -> ShiftChangeConfirmationRecord | None:
        def _exec() -> ShiftChangeConfirmationRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        id, shift_id, employee_id, reason_type, override_id,
                        previous_starts_at, previous_ends_at, new_starts_at, new_ends_at,
                        status, employee_note, responded_at, created_at
                    FROM shift_change_confirmations
                    WHERE id = %s
                    """,
                    (confirmation_id,),
                )
                row = cur.fetchone()
                return _row_to_confirmation(row) if row is not None else None

        return run_db_operation(_exec)

    def update_change_confirmation_status(
        self,
        confirmation_id: UUID,
        *,
        status: str,
        employee_note: str | None = None,
    ) -> ShiftChangeConfirmationRecord | None:
        if status not in VALID_CONFIRMATION_STATUSES:
            raise ValueError(f"Unsupported confirmation status: {status!r}")

        def _exec() -> ShiftChangeConfirmationRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE shift_change_confirmations
                    SET status = %s,
                        employee_note = %s,
                        responded_at = NOW()
                    WHERE id = %s
                    RETURNING
                        id, shift_id, employee_id, reason_type, override_id,
                        previous_starts_at, previous_ends_at, new_starts_at, new_ends_at,
                        status, employee_note, responded_at, created_at
                    """,
                    (status, employee_note, confirmation_id),
                )
                row = cur.fetchone()
                return _row_to_confirmation(row) if row is not None else None

        return run_db_operation(_exec)

    def cancel_pending_swaps_for_shift(
        self,
        shift_id: UUID,
    ) -> list[tuple[UUID, UUID, UUID]]:
        """Cancel all pending swaps involving `shift_id` and return affected `(id, req, target)`."""

        def _exec() -> list[tuple[UUID, UUID, UUID]]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE swap_requests
                    SET status = 'ANNULLERET'
                    WHERE status IN ('AFVENTER_KOLLEGA', 'AFVENTER_CHEF')
                      AND (source_shift_id = %s OR counter_shift_id = %s)
                    RETURNING id, requester_id, target_employee_id
                    """,
                    (shift_id, shift_id),
                )
                return [
                    (row["id"], row["requester_id"], row["target_employee_id"])
                    for row in cur.fetchall()
                ]

        return run_db_operation(_exec)
