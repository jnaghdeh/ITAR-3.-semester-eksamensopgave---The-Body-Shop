"""PostgreSQL repository for acute sickness reports (T077, US-12, US-13).

Layer 3 (data) ONLY: zero imports from bodyshift.business or bodyshift.presentation.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg

from bodyshift.data.db import DataError, run_db_operation
from bodyshift.data.records import SickReportRecord

ConnectionSource = psycopg.Connection[Any] | Callable[[], psycopg.Connection[Any]]

VALID_SICK_REPORT_STATUSES = frozenset({"AFVENTER_CHEF", "GODKENDT", "AFVIST"})

_SICK_REPORT_SELECT = """
    sr.id,
    sr.shift_id,
    sr.employee_id,
    sr.note,
    sr.status,
    sr.reviewed_by,
    sr.reviewed_at,
    sr.released_as_open_at,
    sr.released_by,
    sr.reported_at,
    e.full_name AS employee_name
"""


def _row_to_sick_report(row: dict[str, Any]) -> SickReportRecord:
    return SickReportRecord(
        id=row["id"],
        shift_id=row["shift_id"],
        employee_id=row["employee_id"],
        note=row["note"],
        status=row["status"],
        reviewed_by=row["reviewed_by"],
        reviewed_at=row["reviewed_at"],
        released_as_open_at=row["released_as_open_at"],
        released_by=row["released_by"],
        reported_at=row["reported_at"],
        employee_name=row.get("employee_name"),
    )


class SickReportRepository:
    """Parameterised SQL repository for `sick_reports`."""

    def __init__(self, conn: ConnectionSource) -> None:
        self._conn_source = conn

    @property
    def _conn(self) -> psycopg.Connection[Any]:
        return (
            self._conn_source()
            if callable(self._conn_source)
            else self._conn_source
        )

    def create_sick_report(
        self,
        *,
        shift_id: UUID,
        employee_id: UUID,
        note: str | None = None,
        status: str = "AFVENTER_CHEF",
        reviewed_by: UUID | None = None,
        reviewed_at: datetime | None = None,
    ) -> SickReportRecord:
        if status not in VALID_SICK_REPORT_STATUSES:
            raise ValueError(f"Unsupported sick report status: {status!r}")

        def _exec() -> SickReportRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    WITH inserted AS (
                        INSERT INTO sick_reports (
                            shift_id, employee_id, note, status, reviewed_by, reviewed_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s)
                        RETURNING
                            id, shift_id, employee_id, note, status,
                            reviewed_by, reviewed_at, released_as_open_at,
                            released_by, reported_at
                    )
                    SELECT {_SICK_REPORT_SELECT}
                    FROM inserted sr
                    JOIN employees e ON e.id = sr.employee_id
                    """,
                    (shift_id, employee_id, note, status, reviewed_by, reviewed_at),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to create sick report.")
                return _row_to_sick_report(row)

        return run_db_operation(_exec)

    def get_by_id(
        self,
        sick_report_id: UUID,
        *,
        for_update: bool = False,
    ) -> SickReportRecord | None:
        lock_sql = " FOR UPDATE OF sr" if for_update else ""

        def _exec() -> SickReportRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_SICK_REPORT_SELECT}
                    FROM sick_reports sr
                    JOIN employees e ON e.id = sr.employee_id
                    WHERE sr.id = %s{lock_sql}
                    """,
                    (sick_report_id,),
                )
                row = cur.fetchone()
                return _row_to_sick_report(row) if row is not None else None

        return run_db_operation(_exec)

    def get_active_for_shift(
        self,
        shift_id: UUID,
        *,
        exclude_report_id: UUID | None = None,
    ) -> SickReportRecord | None:
        """Return an active (`AFVENTER_CHEF` or `GODKENDT`) sick report for `shift_id`, if any."""

        def _exec() -> SickReportRecord | None:
            with self._conn.cursor() as cur:
                if exclude_report_id is not None:
                    cur.execute(
                        f"""
                        SELECT {_SICK_REPORT_SELECT}
                        FROM sick_reports sr
                        JOIN employees e ON e.id = sr.employee_id
                        WHERE sr.shift_id = %s
                          AND sr.status IN ('AFVENTER_CHEF', 'GODKENDT')
                          AND sr.id <> %s
                        ORDER BY sr.reported_at DESC, sr.id DESC
                        LIMIT 1
                        """,
                        (shift_id, exclude_report_id),
                    )
                else:
                    cur.execute(
                        f"""
                        SELECT {_SICK_REPORT_SELECT}
                        FROM sick_reports sr
                        JOIN employees e ON e.id = sr.employee_id
                        WHERE sr.shift_id = %s
                          AND sr.status IN ('AFVENTER_CHEF', 'GODKENDT')
                        ORDER BY sr.reported_at DESC, sr.id DESC
                        LIMIT 1
                        """,
                        (shift_id,),
                    )
                row = cur.fetchone()
                return _row_to_sick_report(row) if row is not None else None

        return run_db_operation(_exec)

    def list_for_employee(self, employee_id: UUID) -> list[SickReportRecord]:
        """List all sick reports submitted for `employee_id`, newest first."""

        def _exec() -> list[SickReportRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_SICK_REPORT_SELECT}
                    FROM sick_reports sr
                    JOIN employees e ON e.id = sr.employee_id
                    WHERE sr.employee_id = %s
                    ORDER BY sr.reported_at DESC, sr.id DESC
                    """,
                    (employee_id,),
                )
                return [_row_to_sick_report(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def list_all_store(self, *, status: str | None = None) -> list[SickReportRecord]:
        """List all store sick reports, optionally filtered by status, newest first."""
        if status is not None and status not in VALID_SICK_REPORT_STATUSES:
            raise ValueError(f"Unsupported sick report status: {status!r}")

        def _exec() -> list[SickReportRecord]:
            with self._conn.cursor() as cur:
                if status is not None:
                    cur.execute(
                        f"""
                        SELECT {_SICK_REPORT_SELECT}
                        FROM sick_reports sr
                        JOIN employees e ON e.id = sr.employee_id
                        WHERE sr.status = %s
                        ORDER BY sr.reported_at DESC, sr.id DESC
                        """,
                        (status,),
                    )
                else:
                    cur.execute(
                        f"""
                        SELECT {_SICK_REPORT_SELECT}
                        FROM sick_reports sr
                        JOIN employees e ON e.id = sr.employee_id
                        ORDER BY sr.reported_at DESC, sr.id DESC
                        """
                    )
                return [_row_to_sick_report(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def list_for_shifts(self, shift_ids: Sequence[UUID]) -> list[SickReportRecord]:
        """List all sick reports linked to any shift ID in `shift_ids`."""
        if not shift_ids:
            return []

        def _exec() -> list[SickReportRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_SICK_REPORT_SELECT}
                    FROM sick_reports sr
                    JOIN employees e ON e.id = sr.employee_id
                    WHERE sr.shift_id = ANY(%s)
                    ORDER BY sr.reported_at DESC, sr.id DESC
                    """,
                    (list(shift_ids),),
                )
                return [_row_to_sick_report(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def update_review_status(
        self,
        sick_report_id: UUID,
        *,
        status: str,
        reviewed_by: UUID,
        reviewed_at: datetime,
    ) -> SickReportRecord | None:
        if status not in VALID_SICK_REPORT_STATUSES:
            raise ValueError(f"Unsupported sick report status: {status!r}")

        def _exec() -> SickReportRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    WITH updated AS (
                        UPDATE sick_reports
                        SET status = %s,
                            reviewed_by = %s,
                            reviewed_at = %s
                        WHERE id = %s
                        RETURNING
                            id, shift_id, employee_id, note, status,
                            reviewed_by, reviewed_at, released_as_open_at,
                            released_by, reported_at
                    )
                    SELECT {_SICK_REPORT_SELECT}
                    FROM updated sr
                    JOIN employees e ON e.id = sr.employee_id
                    """,
                    (status, reviewed_by, reviewed_at, sick_report_id),
                )
                row = cur.fetchone()
                return _row_to_sick_report(row) if row is not None else None

        return run_db_operation(_exec)

    def mark_released(
        self,
        sick_report_id: UUID,
        *,
        released_by: UUID | None,
        released_as_open_at: datetime | None,
    ) -> SickReportRecord | None:
        """Record (or clear on reversal) manager release of an approved sick shift (US-13, T162)."""

        def _exec() -> SickReportRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    WITH updated AS (
                        UPDATE sick_reports
                        SET released_by = %s,
                            released_as_open_at = %s
                        WHERE id = %s
                        RETURNING
                            id, shift_id, employee_id, note, status,
                            reviewed_by, reviewed_at, released_as_open_at,
                            released_by, reported_at
                    )
                    SELECT {_SICK_REPORT_SELECT}
                    FROM updated sr
                    JOIN employees e ON e.id = sr.employee_id
                    """,
                    (released_by, released_as_open_at, sick_report_id),
                )
                row = cur.fetchone()
                return _row_to_sick_report(row) if row is not None else None

        return run_db_operation(_exec)
