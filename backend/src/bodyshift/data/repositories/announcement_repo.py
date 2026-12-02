"""PostgreSQL repository for operations announcements and read receipts (T093, US-15).

Layer 3 (data) ONLY: zero imports from bodyshift.business or bodyshift.presentation.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any
from uuid import UUID

import psycopg

from bodyshift.data.db import run_db_operation
from bodyshift.data.records import (
    AnnouncementReadReceiptRecord,
    AnnouncementRecord,
)

ConnectionSource = psycopg.Connection[Any] | Callable[[], psycopg.Connection[Any]]

VALID_TARGET_AUDIENCES = frozenset(
    {
        "ALL",
        "AABNE_LUKKEANSVARLIG",
        "ERFAREN",
        "NYANSAT",
    }
)


def _row_to_announcement(row: dict[str, Any]) -> AnnouncementRecord:
    return AnnouncementRecord(
        id=row["id"],
        title=row["title"],
        body=row["body"],
        target_audience=row["target_audience"],
        author_id=row["author_id"],
        created_at=row["created_at"],
        author_name=row.get("author_name"),
    )


def _row_to_receipt(row: dict[str, Any]) -> AnnouncementReadReceiptRecord:
    return AnnouncementReadReceiptRecord(
        announcement_id=row["announcement_id"],
        employee_id=row["employee_id"],
        read_at=row["read_at"],
    )


class AnnouncementRepository:
    """Parameterised SQL repository for store operations announcements and read receipts."""

    def __init__(self, conn: ConnectionSource) -> None:
        self._conn_source = conn

    @property
    def _conn(self) -> psycopg.Connection[Any]:
        return (
            self._conn_source()
            if callable(self._conn_source)
            else self._conn_source
        )

    def create_announcement(
        self,
        *,
        title: str,
        body: str,
        target_audience: str,
        author_id: UUID,
    ) -> AnnouncementRecord:
        """Insert a new official store announcement and return it with author name."""
        cleaned_title = title.strip()
        cleaned_body = body.strip()
        if not cleaned_title:
            raise ValueError("Announcement title must not be empty.")
        if not cleaned_body:
            raise ValueError("Announcement body must not be empty.")
        if target_audience not in VALID_TARGET_AUDIENCES:
            raise ValueError(f"Unsupported target_audience: {target_audience!r}")

        def _exec() -> AnnouncementRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    WITH inserted AS (
                        INSERT INTO announcements (title, body, target_audience, author_id)
                        VALUES (%s, %s, %s, %s)
                        RETURNING id, title, body, target_audience, author_id, created_at
                    )
                    SELECT
                        i.id,
                        i.title,
                        i.body,
                        i.target_audience,
                        i.author_id,
                        i.created_at,
                        e.full_name AS author_name
                    FROM inserted i
                    JOIN employees e ON e.id = i.author_id
                    """,
                    (cleaned_title, cleaned_body, target_audience, author_id),
                )
                row = cur.fetchone()
                assert row is not None
                return _row_to_announcement(row)

        return run_db_operation(_exec)

    def get_announcement(self, announcement_id: UUID) -> AnnouncementRecord | None:
        """Fetch a single announcement with author name, or `None` if not found."""

        def _exec() -> AnnouncementRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        a.id,
                        a.title,
                        a.body,
                        a.target_audience,
                        a.author_id,
                        a.created_at,
                        e.full_name AS author_name
                    FROM announcements a
                    JOIN employees e ON e.id = a.author_id
                    WHERE a.id = %s
                    """,
                    (announcement_id,),
                )
                row = cur.fetchone()
                return _row_to_announcement(row) if row is not None else None

        return run_db_operation(_exec)

    def list_visible_for_employee(
        self,
        employee_id: UUID,
    ) -> list[AnnouncementRecord]:
        """Return announcements targeted to ALL or a competency held by `employee_id`."""

        def _exec() -> list[AnnouncementRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        a.id,
                        a.title,
                        a.body,
                        a.target_audience,
                        a.author_id,
                        a.created_at,
                        e.full_name AS author_name
                    FROM announcements a
                    JOIN employees e ON e.id = a.author_id
                    WHERE a.target_audience = 'ALL'
                       OR EXISTS (
                           SELECT 1
                           FROM employee_competencies ec
                           WHERE ec.employee_id = %s
                             AND ec.competency = a.target_audience
                       )
                    ORDER BY a.created_at DESC, a.id DESC
                    """,
                    (employee_id,),
                )
                return [_row_to_announcement(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def list_receipts_for_announcements(
        self,
        announcement_ids: Sequence[UUID],
    ) -> dict[UUID, list[AnnouncementReadReceiptRecord]]:
        """Batch-fetch read receipts grouped by `announcement_id`."""
        unique_ids = list(dict.fromkeys(announcement_ids))
        if not unique_ids:
            return {}

        def _exec() -> dict[UUID, list[AnnouncementReadReceiptRecord]]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT announcement_id, employee_id, read_at
                    FROM announcement_read_receipts
                    WHERE announcement_id = ANY(%s)
                    ORDER BY read_at ASC, employee_id ASC
                    """,
                    (unique_ids,),
                )
                grouped: dict[UUID, list[AnnouncementReadReceiptRecord]] = {
                    aid: [] for aid in unique_ids
                }
                for row in cur.fetchall():
                    rec = _row_to_receipt(row)
                    grouped.setdefault(rec.announcement_id, []).append(rec)
                return grouped

        return run_db_operation(_exec)

    def list_all_with_receipts(
        self,
    ) -> list[tuple[AnnouncementRecord, list[AnnouncementReadReceiptRecord]]]:
        """Return every store announcement paired with all recorded read receipts."""

        def _exec() -> list[
            tuple[AnnouncementRecord, list[AnnouncementReadReceiptRecord]]
        ]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        a.id,
                        a.title,
                        a.body,
                        a.target_audience,
                        a.author_id,
                        a.created_at,
                        e.full_name AS author_name
                    FROM announcements a
                    JOIN employees e ON e.id = a.author_id
                    ORDER BY a.created_at DESC, a.id DESC
                    """
                )
                announcements = [_row_to_announcement(row) for row in cur.fetchall()]
                if not announcements:
                    return []

                announcement_ids = [item.id for item in announcements]
                cur.execute(
                    """
                    SELECT announcement_id, employee_id, read_at
                    FROM announcement_read_receipts
                    WHERE announcement_id = ANY(%s)
                    ORDER BY read_at ASC, employee_id ASC
                    """,
                    (announcement_ids,),
                )
                receipts_by_id: dict[UUID, list[AnnouncementReadReceiptRecord]] = {
                    aid: [] for aid in announcement_ids
                }
                for row in cur.fetchall():
                    rec = _row_to_receipt(row)
                    receipts_by_id.setdefault(rec.announcement_id, []).append(rec)

                return [
                    (announcement, receipts_by_id.get(announcement.id, []))
                    for announcement in announcements
                ]

        return run_db_operation(_exec)

    def record_read_receipt(
        self,
        announcement_id: UUID,
        employee_id: UUID,
    ) -> AnnouncementReadReceiptRecord:
        """Idempotently record a read receipt (`ON CONFLICT DO NOTHING`) preserving `read_at`."""

        def _exec() -> AnnouncementReadReceiptRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO announcement_read_receipts (announcement_id, employee_id)
                    VALUES (%s, %s)
                    ON CONFLICT (announcement_id, employee_id) DO NOTHING
                    """,
                    (announcement_id, employee_id),
                )
                cur.execute(
                    """
                    SELECT announcement_id, employee_id, read_at
                    FROM announcement_read_receipts
                    WHERE announcement_id = %s AND employee_id = %s
                    """,
                    (announcement_id, employee_id),
                )
                row = cur.fetchone()
                assert row is not None
                return _row_to_receipt(row)

        return run_db_operation(_exec)
