"""PostgreSQL repository for shift swap & open-shift claim requests (T067, US-10, US-11).

Layer 3 (data) ONLY: zero imports from bodyshift.business or bodyshift.presentation.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg

from bodyshift.data.db import DataError, run_db_operation
from bodyshift.data.records import SwapRequestRecord

ConnectionSource = psycopg.Connection[Any] | Callable[[], psycopg.Connection[Any]]

VALID_SWAP_REQUEST_TYPES = frozenset(
    {
        "DIRECT_SWAP_1_TO_1",
        "DIRECT_HANDOVER",
        "OPEN_SHIFT_CLAIM",
        "SICK_SHIFT_CLAIM",
    }
)

VALID_SWAP_STATUSES = frozenset(
    {
        "AFVENTER_KOLLEGA",
        "AFVENTER_CHEF",
        "GODKENDT",
        "AFVIST_KOLLEGA",
        "AFVIST_CHEF",
        "UDLOEBET",
        "ANNULLERET",
    }
)

_SWAP_COLUMNS = """
    id, request_type, source_shift_id, counter_shift_id, requester_id,
    target_employee_id, status, initiated_from_chat_message_id, note,
    expires_at, colleague_responded_at, reviewed_by, reviewed_at, created_at
"""


def _row_to_swap_request(row: dict[str, Any]) -> SwapRequestRecord:
    return SwapRequestRecord(
        id=row["id"],
        request_type=row["request_type"],
        source_shift_id=row["source_shift_id"],
        counter_shift_id=row["counter_shift_id"],
        requester_id=row["requester_id"],
        target_employee_id=row["target_employee_id"],
        status=row["status"],
        initiated_from_chat_message_id=row["initiated_from_chat_message_id"],
        note=row["note"],
        expires_at=row["expires_at"],
        colleague_responded_at=row["colleague_responded_at"],
        reviewed_by=row["reviewed_by"],
        reviewed_at=row["reviewed_at"],
        created_at=row["created_at"],
    )


class SwapRepository:
    """Parameterised SQL repository for `swap_requests`."""

    def __init__(self, conn: ConnectionSource) -> None:
        self._conn_source = conn

    @property
    def _conn(self) -> psycopg.Connection[Any]:
        return (
            self._conn_source()
            if callable(self._conn_source)
            else self._conn_source
        )

    def create_swap_request(
        self,
        *,
        request_type: str,
        source_shift_id: UUID,
        counter_shift_id: UUID | None,
        requester_id: UUID,
        target_employee_id: UUID,
        status: str,
        expires_at: datetime,
        note: str | None = None,
        initiated_from_chat_message_id: UUID | None = None,
        colleague_responded_at: datetime | None = None,
    ) -> SwapRequestRecord:
        if request_type not in VALID_SWAP_REQUEST_TYPES:
            raise ValueError(f"Unsupported swap request_type: {request_type!r}")
        if status not in VALID_SWAP_STATUSES:
            raise ValueError(f"Unsupported swap status: {status!r}")

        def _exec() -> SwapRequestRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    INSERT INTO swap_requests (
                        request_type, source_shift_id, counter_shift_id,
                        requester_id, target_employee_id, status,
                        initiated_from_chat_message_id, note,
                        expires_at, colleague_responded_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING {_SWAP_COLUMNS}
                    """,
                    (
                        request_type,
                        source_shift_id,
                        counter_shift_id,
                        requester_id,
                        target_employee_id,
                        status,
                        initiated_from_chat_message_id,
                        note,
                        expires_at,
                        colleague_responded_at,
                    ),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to create swap request.")
                return _row_to_swap_request(row)

        return run_db_operation(_exec)

    def get_swap_request(
        self,
        swap_id: UUID,
        *,
        for_update: bool = False,
    ) -> SwapRequestRecord | None:
        lock_sql = " FOR UPDATE" if for_update else ""

        def _exec() -> SwapRequestRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_SWAP_COLUMNS}
                    FROM swap_requests
                    WHERE id = %s{lock_sql}
                    """,
                    (swap_id,),
                )
                row = cur.fetchone()
                return _row_to_swap_request(row) if row is not None else None

        return run_db_operation(_exec)

    def list_for_employee(self, employee_id: UUID) -> list[SwapRequestRecord]:
        """List all incoming and outgoing swap/claim requests for `employee_id`."""

        def _exec() -> list[SwapRequestRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_SWAP_COLUMNS}
                    FROM swap_requests
                    WHERE requester_id = %s OR target_employee_id = %s
                    ORDER BY created_at DESC, id DESC
                    """,
                    (employee_id, employee_id),
                )
                return [_row_to_swap_request(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def list_all_store(self, *, status: str | None = None) -> list[SwapRequestRecord]:
        """List all store swap/claim requests, optionally filtered by status."""
        if status is not None and status not in VALID_SWAP_STATUSES:
            raise ValueError(f"Unsupported swap status: {status!r}")

        def _exec() -> list[SwapRequestRecord]:
            with self._conn.cursor() as cur:
                if status is not None:
                    cur.execute(
                        f"""
                        SELECT {_SWAP_COLUMNS}
                        FROM swap_requests
                        WHERE status = %s
                        ORDER BY created_at DESC, id DESC
                        """,
                        (status,),
                    )
                else:
                    cur.execute(
                        f"""
                        SELECT {_SWAP_COLUMNS}
                        FROM swap_requests
                        ORDER BY created_at DESC, id DESC
                        """
                    )
                return [_row_to_swap_request(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def list_pending_for_shift(self, shift_id: UUID) -> list[SwapRequestRecord]:
        """Return active (`AFVENTER_KOLLEGA`, `AFVENTER_CHEF`) requests referencing `shift_id`."""

        def _exec() -> list[SwapRequestRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_SWAP_COLUMNS}
                    FROM swap_requests
                    WHERE status IN ('AFVENTER_KOLLEGA', 'AFVENTER_CHEF')
                      AND (source_shift_id = %s OR counter_shift_id = %s)
                    ORDER BY created_at DESC, id DESC
                    """,
                    (shift_id, shift_id),
                )
                return [_row_to_swap_request(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def list_for_shift(
        self,
        shift_id: UUID,
        *,
        statuses: tuple[str, ...] | None = None,
    ) -> list[SwapRequestRecord]:
        """Return swap requests touching `shift_id`, optionally filtered by `statuses`."""
        if statuses is not None:
            for st in statuses:
                if st not in VALID_SWAP_STATUSES:
                    raise ValueError(f"Unsupported swap status: {st!r}")

        def _exec() -> list[SwapRequestRecord]:
            with self._conn.cursor() as cur:
                if statuses is not None:
                    cur.execute(
                        f"""
                        SELECT {_SWAP_COLUMNS}
                        FROM swap_requests
                        WHERE status = ANY(%s)
                          AND (source_shift_id = %s OR counter_shift_id = %s)
                        ORDER BY created_at DESC, id DESC
                        """,
                        (list(statuses), shift_id, shift_id),
                    )
                else:
                    cur.execute(
                        f"""
                        SELECT {_SWAP_COLUMNS}
                        FROM swap_requests
                        WHERE source_shift_id = %s OR counter_shift_id = %s
                        ORDER BY created_at DESC, id DESC
                        """,
                        (shift_id, shift_id),
                    )
                return [_row_to_swap_request(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def update_status(
        self,
        swap_id: UUID,
        *,
        status: str,
        expires_at: datetime | None = None,
        colleague_responded_at: datetime | None = None,
        reviewed_by: UUID | None = None,
        reviewed_at: datetime | None = None,
    ) -> SwapRequestRecord | None:
        if status not in VALID_SWAP_STATUSES:
            raise ValueError(f"Unsupported swap status: {status!r}")

        assignments = ["status = %s"]
        params: list[Any] = [status]

        if expires_at is not None:
            assignments.append("expires_at = %s")
            params.append(expires_at)
        if colleague_responded_at is not None:
            assignments.append("colleague_responded_at = %s")
            params.append(colleague_responded_at)
        if reviewed_by is not None:
            assignments.append("reviewed_by = %s")
            params.append(reviewed_by)
        if reviewed_at is not None:
            assignments.append("reviewed_at = %s")
            params.append(reviewed_at)

        params.append(swap_id)

        def _exec() -> SwapRequestRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE swap_requests
                    SET {', '.join(assignments)}
                    WHERE id = %s
                    RETURNING {_SWAP_COLUMNS}
                    """,
                    tuple(params),
                )
                row = cur.fetchone()
                return _row_to_swap_request(row) if row is not None else None

        return run_db_operation(_exec)

    def expire_overdue_requests(self, now_utc: datetime) -> list[SwapRequestRecord]:
        """Transition overdue `AFVENTER_KOLLEGA` and `AFVENTER_CHEF` requests to `UDLOEBET`.

        - `AFVENTER_KOLLEGA`: expires when `expires_at <= now_utc` (which stores
          `LEAST(created_at + 24h, earliest_shift.starts_at - 2h)`) or when any
          involved shift has already started.
        - `AFVENTER_CHEF`: expires when `expires_at <= now_utc` or when any
          involved shift has reached `starts_at <= now_utc`.
        """

        def _exec() -> list[SwapRequestRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE swap_requests sr
                    SET status = 'UDLOEBET'
                    WHERE sr.status IN ('AFVENTER_KOLLEGA', 'AFVENTER_CHEF')
                      AND (
                          sr.expires_at <= %s
                          OR EXISTS (
                              SELECT 1
                              FROM shifts s
                              WHERE s.id = sr.source_shift_id
                                AND s.starts_at <= %s
                          )
                          OR (
                              sr.counter_shift_id IS NOT NULL
                              AND EXISTS (
                                  SELECT 1
                                  FROM shifts cs
                                  WHERE cs.id = sr.counter_shift_id
                                    AND cs.starts_at <= %s
                              )
                          )
                      )
                    RETURNING {_SWAP_COLUMNS}
                    """,
                    (now_utc, now_utc, now_utc),
                )
                return [_row_to_swap_request(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def cancel_competing_requests_for_shift(
        self,
        shift_id: UUID,
        *,
        exclude_swap_id: UUID | None = None,
    ) -> list[SwapRequestRecord]:
        """Cancel all competing pending requests touching `shift_id` (`ANNULLERET`)."""

        def _exec() -> list[SwapRequestRecord]:
            with self._conn.cursor() as cur:
                if exclude_swap_id is not None:
                    cur.execute(
                        f"""
                        UPDATE swap_requests
                        SET status = 'ANNULLERET'
                        WHERE status IN ('AFVENTER_KOLLEGA', 'AFVENTER_CHEF')
                          AND (source_shift_id = %s OR counter_shift_id = %s)
                          AND id <> %s
                        RETURNING {_SWAP_COLUMNS}
                        """,
                        (shift_id, shift_id, exclude_swap_id),
                    )
                else:
                    cur.execute(
                        f"""
                        UPDATE swap_requests
                        SET status = 'ANNULLERET'
                        WHERE status IN ('AFVENTER_KOLLEGA', 'AFVENTER_CHEF')
                          AND (source_shift_id = %s OR counter_shift_id = %s)
                        RETURNING {_SWAP_COLUMNS}
                        """,
                        (shift_id, shift_id),
                    )
                return [_row_to_swap_request(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def cancel_pending_for_employee(self, employee_id: UUID) -> list[SwapRequestRecord]:
        """Cancel all pending swap/claim requests involving `employee_id` (`ANNULLERET`)."""

        def _exec() -> list[SwapRequestRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE swap_requests
                    SET status = 'ANNULLERET'
                    WHERE status IN ('AFVENTER_KOLLEGA', 'AFVENTER_CHEF')
                      AND (requester_id = %s OR target_employee_id = %s)
                    RETURNING {_SWAP_COLUMNS}
                    """,
                    (employee_id, employee_id),
                )
                return [_row_to_swap_request(row) for row in cur.fetchall()]

        return run_db_operation(_exec)
