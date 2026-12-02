"""PostgreSQL repository for planning periods and unavailability/vacation records (T033).

Layer 3 (data) ONLY: zero imports from bodyshift.business or bodyshift.presentation.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Any
from uuid import UUID

import psycopg

from bodyshift.data.db import DataError, run_db_operation
from bodyshift.data.records import PlanningPeriodRecord, UnavailabilityRecord

ConnectionSource = psycopg.Connection[Any] | Callable[[], psycopg.Connection[Any]]

_UNSET: Any = object()

VALID_PERIOD_STATUSES = frozenset({"OPEN_FOR_WISHES", "LOCKED", "PUBLISHED"})
VALID_RECORD_TYPES = frozenset({"UTILGAENGELIGHED", "FERIEOENSKE"})
VALID_RECORD_STATUSES = frozenset({"REGISTRERET", "AFVENTER", "GODKENDT", "AFVIST"})


def _row_to_period(row: dict[str, Any]) -> PlanningPeriodRecord:
    return PlanningPeriodRecord(
        id=row["id"],
        name=row["name"],
        start_date=row["start_date"],
        end_date=row["end_date"],
        wish_deadline_at=row["wish_deadline_at"],
        status=row["status"],
        created_by=row["created_by"],
        created_at=row["created_at"],
    )


def _row_to_unavailability(row: dict[str, Any]) -> UnavailabilityRecord:
    return UnavailabilityRecord(
        id=row["id"],
        employee_id=row["employee_id"],
        planning_period_id=row["planning_period_id"],
        record_type=row["record_type"],
        starts_at=row["starts_at"],
        ends_at=row["ends_at"],
        status=row["status"],
        note=row["note"],
        recorded_by=row["recorded_by"],
        reviewed_by=row["reviewed_by"],
        reviewed_at=row["reviewed_at"],
        created_at=row["created_at"],
        employee_name=row.get("employee_name"),
    )


_SELECT_UNAVAILABILITY = """
SELECT
    u.id,
    u.employee_id,
    e.full_name AS employee_name,
    u.planning_period_id,
    u.record_type,
    u.starts_at,
    u.ends_at,
    u.status,
    u.note,
    u.recorded_by,
    u.reviewed_by,
    u.reviewed_at,
    u.created_at
FROM unavailability_records u
JOIN employees e ON e.id = u.employee_id
"""


class PlanningRepository:
    """Parameterised SQL operations on `planning_periods` and `unavailability_records`."""

    def __init__(self, conn: ConnectionSource) -> None:
        self._conn_source = conn

    @property
    def _conn(self) -> psycopg.Connection[Any]:
        return (
            self._conn_source()
            if callable(self._conn_source)
            else self._conn_source
        )

    def list_periods(self) -> list[PlanningPeriodRecord]:
        def _exec() -> list[PlanningPeriodRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        id, name, start_date, end_date, wish_deadline_at,
                        status, created_by, created_at
                    FROM planning_periods
                    ORDER BY start_date DESC, created_at DESC
                    """
                )
                return [_row_to_period(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def get_period(self, period_id: UUID) -> PlanningPeriodRecord | None:
        def _exec() -> PlanningPeriodRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        id, name, start_date, end_date, wish_deadline_at,
                        status, created_by, created_at
                    FROM planning_periods
                    WHERE id = %s
                    """,
                    (period_id,),
                )
                row = cur.fetchone()
                return _row_to_period(row) if row is not None else None

        return run_db_operation(_exec)

    def list_overlapping_periods(
        self,
        start_date: date,
        end_date: date,
    ) -> list[PlanningPeriodRecord]:
        """Return all planning periods overlapping [start_date, end_date] inclusive."""

        def _exec() -> list[PlanningPeriodRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        id, name, start_date, end_date, wish_deadline_at,
                        status, created_by, created_at
                    FROM planning_periods
                    WHERE start_date <= %s AND end_date >= %s
                    ORDER BY start_date ASC
                    """,
                    (end_date, start_date),
                )
                return [_row_to_period(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def create_period(
        self,
        *,
        name: str,
        start_date: date,
        end_date: date,
        wish_deadline_at: datetime,
        created_by: UUID,
        status: str = "OPEN_FOR_WISHES",
    ) -> PlanningPeriodRecord:
        if status not in VALID_PERIOD_STATUSES:
            raise ValueError(f"Unsupported planning period status: {status!r}")

        def _exec() -> PlanningPeriodRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO planning_periods (
                        name, start_date, end_date, wish_deadline_at, status, created_by
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING
                        id, name, start_date, end_date, wish_deadline_at,
                        status, created_by, created_at
                    """,
                    (name.strip(), start_date, end_date, wish_deadline_at, status, created_by),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to create planning period.")
                return _row_to_period(row)

        return run_db_operation(_exec)

    def update_period_status(
        self,
        period_id: UUID,
        status: str,
    ) -> PlanningPeriodRecord | None:
        if status not in VALID_PERIOD_STATUSES:
            raise ValueError(f"Unsupported planning period status: {status!r}")

        def _exec() -> PlanningPeriodRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE planning_periods
                    SET status = %s
                    WHERE id = %s
                    RETURNING
                        id, name, start_date, end_date, wish_deadline_at,
                        status, created_by, created_at
                    """,
                    (status, period_id),
                )
                row = cur.fetchone()
                return _row_to_period(row) if row is not None else None

        return run_db_operation(_exec)

    def list_unavailability(
        self,
        *,
        employee_id: UUID | None = None,
        planning_period_id: UUID | None = None,
    ) -> list[UnavailabilityRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if employee_id is not None:
            clauses.append("u.employee_id = %s")
            params.append(employee_id)
        if planning_period_id is not None:
            clauses.append("u.planning_period_id = %s")
            params.append(planning_period_id)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        def _exec() -> list[UnavailabilityRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    {_SELECT_UNAVAILABILITY}
                    {where_sql}
                    ORDER BY u.starts_at ASC, u.created_at DESC
                    """,
                    tuple(params),
                )
                return [_row_to_unavailability(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def get_unavailability(self, record_id: UUID) -> UnavailabilityRecord | None:
        def _exec() -> UnavailabilityRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    {_SELECT_UNAVAILABILITY}
                    WHERE u.id = %s
                    """,
                    (record_id,),
                )
                row = cur.fetchone()
                return _row_to_unavailability(row) if row is not None else None

        return run_db_operation(_exec)

    def create_unavailability(
        self,
        *,
        employee_id: UUID,
        planning_period_id: UUID | None,
        record_type: str,
        starts_at: datetime,
        ends_at: datetime,
        status: str,
        note: str | None,
        recorded_by: UUID,
    ) -> UnavailabilityRecord:
        if record_type not in VALID_RECORD_TYPES:
            raise ValueError(f"Unsupported unavailability record_type: {record_type!r}")
        if status not in VALID_RECORD_STATUSES:
            raise ValueError(f"Unsupported unavailability status: {status!r}")

        def _exec() -> UnavailabilityRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO unavailability_records (
                        employee_id,
                        planning_period_id,
                        record_type,
                        starts_at,
                        ends_at,
                        status,
                        note,
                        recorded_by
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        employee_id,
                        planning_period_id,
                        record_type,
                        starts_at,
                        ends_at,
                        status,
                        note,
                        recorded_by,
                    ),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to create unavailability record.")
                created = self.get_unavailability(row["id"])
                if created is None:
                    raise DataError("Failed to reload created unavailability record.")
                return created

        return run_db_operation(_exec)

    def update_unavailability(
        self,
        record_id: UUID,
        *,
        record_type: str | None = None,
        starts_at: datetime | None = None,
        ends_at: datetime | None = None,
        status: str | None = None,
        note: Any = _UNSET,
        reviewed_by: Any = _UNSET,
        reviewed_at: Any = _UNSET,
    ) -> UnavailabilityRecord | None:
        assignments: list[str] = []
        params: list[Any] = []

        if record_type is not None:
            if record_type not in VALID_RECORD_TYPES:
                raise ValueError(f"Unsupported unavailability record_type: {record_type!r}")
            assignments.append("record_type = %s")
            params.append(record_type)
        if starts_at is not None:
            assignments.append("starts_at = %s")
            params.append(starts_at)
        if ends_at is not None:
            assignments.append("ends_at = %s")
            params.append(ends_at)
        if status is not None:
            if status not in VALID_RECORD_STATUSES:
                raise ValueError(f"Unsupported unavailability status: {status!r}")
            assignments.append("status = %s")
            params.append(status)
        if note is not _UNSET:
            assignments.append("note = %s")
            params.append(note)
        if reviewed_by is not _UNSET:
            assignments.append("reviewed_by = %s")
            params.append(reviewed_by)
        if reviewed_at is not _UNSET:
            assignments.append("reviewed_at = %s")
            params.append(reviewed_at)

        def _exec() -> UnavailabilityRecord | None:
            if assignments:
                params.append(record_id)
                with self._conn.cursor() as cur:
                    cur.execute(
                        f"""
                        UPDATE unavailability_records
                        SET {', '.join(assignments)}
                        WHERE id = %s
                        RETURNING id
                        """,
                        tuple(params),
                    )
                    if cur.fetchone() is None:
                        return None
            return self.get_unavailability(record_id)

        return run_db_operation(_exec)

    def delete_unavailability(self, record_id: UUID) -> bool:
        def _exec() -> bool:
            with self._conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM unavailability_records WHERE id = %s",
                    (record_id,),
                )
                return cur.rowcount > 0

        return run_db_operation(_exec)
