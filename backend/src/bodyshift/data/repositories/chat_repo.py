"""PostgreSQL repository for shift chat, group chat & 1-to-1 threads (T087, US-14, US-16).

Layer 3 (data) ONLY: zero imports from bodyshift.business or bodyshift.presentation.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg

from bodyshift.data.db import DataError, run_db_operation
from bodyshift.data.records import (
    ChatMessageRecord,
    ChatThreadMemberRecord,
    ChatThreadRecord,
)

ConnectionSource = psycopg.Connection[Any] | Callable[[], psycopg.Connection[Any]]

VALID_THREAD_TYPES = frozenset({"SHIFT", "STORE_GROUP", "DIRECT_1_TO_1"})
VALID_MESSAGE_KINDS = frozenset({"TEXT", "SHIFT_TAKEOVER_REQUEST", "SYSTEM_EVENT"})
DEFAULT_STORE_GROUP_TITLE = "Butiksgruppe – Frederiksberg Centret"
MIN_MESSAGE_LENGTH = 1
MAX_MESSAGE_LENGTH = 2000

_THREAD_COLUMNS = """
    id, thread_type, shift_id, direct_pair_key, title, created_at
"""


def build_direct_pair_key(employee_a_id: UUID, employee_b_id: UUID) -> str:
    """Return canonical `<min_uuid>:<max_uuid>` pair key for a 1-to-1 thread."""
    if employee_a_id == employee_b_id:
        raise ValueError("Cannot create a 1-to-1 chat thread with the same employee.")
    first, second = sorted((str(employee_a_id), str(employee_b_id)))
    return f"{first}:{second}"


def _row_to_thread(row: dict[str, Any]) -> ChatThreadRecord:
    return ChatThreadRecord(
        id=row["id"],
        thread_type=row["thread_type"],
        shift_id=row["shift_id"],
        direct_pair_key=row["direct_pair_key"],
        title=row["title"],
        created_at=row["created_at"],
    )


def _row_to_member(row: dict[str, Any]) -> ChatThreadMemberRecord:
    return ChatThreadMemberRecord(
        thread_id=row["thread_id"],
        employee_id=row["employee_id"],
        last_read_at=row["last_read_at"],
    )


def _row_to_message(row: dict[str, Any]) -> ChatMessageRecord:
    return ChatMessageRecord(
        id=row["id"],
        thread_id=row["thread_id"],
        sender_id=row["sender_id"],
        body=row["body"],
        message_kind=row["message_kind"],
        created_at=row["created_at"],
        sender_name=row.get("sender_name"),
    )


class ChatRepository:
    """Parameterised SQL repository for chat threads, members, and messages."""

    def __init__(self, conn: ConnectionSource) -> None:
        self._conn_source = conn

    @property
    def _conn(self) -> psycopg.Connection[Any]:
        return (
            self._conn_source()
            if callable(self._conn_source)
            else self._conn_source
        )

    def _insert_members_cur(
        self,
        cur: psycopg.Cursor[Any],
        thread_id: UUID,
        employee_ids: Sequence[UUID],
    ) -> None:
        unique_ids = list(dict.fromkeys(employee_ids))
        for emp_id in unique_ids:
            cur.execute(
                """
                INSERT INTO chat_thread_members (thread_id, employee_id)
                VALUES (%s, %s)
                ON CONFLICT (thread_id, employee_id) DO NOTHING
                """,
                (thread_id, emp_id),
            )

    def get_shift_thread_by_shift_id(self, shift_id: UUID) -> ChatThreadRecord | None:
        """Return existing `SHIFT` thread for `shift_id`, or `None` if not yet created."""

        def _exec() -> ChatThreadRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_THREAD_COLUMNS}
                    FROM chat_threads
                    WHERE thread_type = 'SHIFT' AND shift_id = %s
                    """,
                    (shift_id,),
                )
                row = cur.fetchone()
                return _row_to_thread(row) if row is not None else None

        return run_db_operation(_exec)

    def get_or_create_shift_thread(
        self,
        shift_id: UUID,
        *,
        title: str | None = None,
        member_ids: Sequence[UUID] = (),
    ) -> ChatThreadRecord:
        """Idempotently get or create the contextual `SHIFT` thread bound to `shift_id`."""

        def _exec() -> ChatThreadRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    INSERT INTO chat_threads (thread_type, shift_id, title)
                    VALUES ('SHIFT', %s, %s)
                    ON CONFLICT (shift_id) DO NOTHING
                    RETURNING {_THREAD_COLUMNS}
                    """,
                    (shift_id, title),
                )
                row = cur.fetchone()
                if row is None:
                    cur.execute(
                        f"""
                        SELECT {_THREAD_COLUMNS}
                        FROM chat_threads
                        WHERE shift_id = %s
                        """,
                        (shift_id,),
                    )
                    row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to get or create contextual shift chat thread.")
                thread = _row_to_thread(row)
                if member_ids:
                    self._insert_members_cur(cur, thread.id, member_ids)
                return thread

        return run_db_operation(_exec)

    def get_store_group_thread(self) -> ChatThreadRecord:
        """Return the store-wide `STORE_GROUP` chat thread, creating it if absent."""

        def _exec() -> ChatThreadRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_THREAD_COLUMNS}
                    FROM chat_threads
                    WHERE thread_type = 'STORE_GROUP'
                    ORDER BY created_at ASC, id ASC
                    LIMIT 1
                    """
                )
                row = cur.fetchone()
                if row is not None:
                    return _row_to_thread(row)

                cur.execute(
                    f"""
                    INSERT INTO chat_threads (thread_type, title)
                    VALUES ('STORE_GROUP', %s)
                    RETURNING {_THREAD_COLUMNS}
                    """,
                    (DEFAULT_STORE_GROUP_TITLE,),
                )
                created = cur.fetchone()
                if created is None:
                    raise DataError("Failed to create store group chat thread.")
                return _row_to_thread(created)

        return run_db_operation(_exec)

    def get_or_create_direct_thread(
        self,
        employee_a_id: UUID,
        employee_b_id: UUID,
    ) -> ChatThreadRecord:
        """Idempotently get or create a `DIRECT_1_TO_1` thread using canonical pair key."""
        pair_key = build_direct_pair_key(employee_a_id, employee_b_id)

        def _exec() -> ChatThreadRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    INSERT INTO chat_threads (thread_type, direct_pair_key)
                    VALUES ('DIRECT_1_TO_1', %s)
                    ON CONFLICT (direct_pair_key) DO NOTHING
                    RETURNING {_THREAD_COLUMNS}
                    """,
                    (pair_key,),
                )
                row = cur.fetchone()
                if row is None:
                    cur.execute(
                        f"""
                        SELECT {_THREAD_COLUMNS}
                        FROM chat_threads
                        WHERE direct_pair_key = %s
                        """,
                        (pair_key,),
                    )
                    row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to get or create 1-to-1 chat thread.")
                thread = _row_to_thread(row)
                self._insert_members_cur(cur, thread.id, (employee_a_id, employee_b_id))
                return thread

        return run_db_operation(_exec)

    def list_threads_for_employee(
        self,
        employee_id: UUID,
        *,
        include_all_shift_threads: bool = False,
    ) -> list[ChatThreadRecord]:
        """List accessible threads for `employee_id` ordered by latest activity."""

        def _exec() -> list[ChatThreadRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        t.id,
                        t.thread_type,
                        t.shift_id,
                        t.direct_pair_key,
                        t.title,
                        t.created_at
                    FROM chat_threads t
                    LEFT JOIN shifts s ON s.id = t.shift_id
                    LEFT JOIN schedules sc ON sc.id = s.schedule_id
                    WHERE
                        t.thread_type = 'STORE_GROUP'
                        OR (
                            t.thread_type = 'DIRECT_1_TO_1'
                            AND EXISTS (
                                SELECT 1
                                FROM chat_thread_members m
                                WHERE m.thread_id = t.id
                                  AND m.employee_id = %s
                            )
                        )
                        OR (
                            t.thread_type = 'SHIFT'
                            AND s.id IS NOT NULL
                            AND sc.status = 'UDGIVET'
                            AND (
                                %s
                                OR s.open_status <> 'NONE'
                                OR s.employee_id = %s
                                OR EXISTS (
                                    SELECT 1
                                    FROM chat_thread_members m
                                    WHERE m.thread_id = t.id
                                      AND m.employee_id = %s
                                )
                                OR EXISTS (
                                    SELECT 1
                                    FROM swap_requests sr
                                    WHERE (sr.source_shift_id = s.id OR sr.counter_shift_id = s.id)
                                      AND sr.status IN (
                                          'AFVENTER_KOLLEGA',
                                          'AFVENTER_CHEF',
                                          'GODKENDT'
                                      )
                                      AND (
                                          sr.requester_id = %s
                                          OR sr.target_employee_id = %s
                                      )
                                )
                            )
                        )
                    ORDER BY
                        COALESCE(
                            (
                                SELECT MAX(cm.created_at)
                                FROM chat_messages cm
                                WHERE cm.thread_id = t.id
                            ),
                            t.created_at
                        ) DESC,
                        t.created_at DESC,
                        t.id DESC
                    """,
                    (
                        employee_id,
                        include_all_shift_threads,
                        employee_id,
                        employee_id,
                        employee_id,
                        employee_id,
                    ),
                )
                return [_row_to_thread(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def get_thread(self, thread_id: UUID) -> ChatThreadRecord | None:
        """Fetch a single chat thread by ID."""

        def _exec() -> ChatThreadRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_THREAD_COLUMNS}
                    FROM chat_threads
                    WHERE id = %s
                    """,
                    (thread_id,),
                )
                row = cur.fetchone()
                return _row_to_thread(row) if row is not None else None

        return run_db_operation(_exec)

    def is_thread_member(self, thread_id: UUID, employee_id: UUID) -> bool:
        """Return True if `employee_id` is explicitly recorded in `chat_thread_members`."""

        def _exec() -> bool:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT 1
                    FROM chat_thread_members
                    WHERE thread_id = %s AND employee_id = %s
                    """,
                    (thread_id, employee_id),
                )
                return cur.fetchone() is not None

        return run_db_operation(_exec)

    def add_thread_members(self, thread_id: UUID, employee_ids: Sequence[UUID]) -> None:
        """Idempotently add one or more employees to `chat_thread_members`."""
        if not employee_ids:
            return

        def _exec() -> None:
            with self._conn.cursor() as cur:
                self._insert_members_cur(cur, thread_id, employee_ids)

        run_db_operation(_exec)

    def list_thread_members(self, thread_id: UUID) -> list[ChatThreadMemberRecord]:
        """List all explicit members for `thread_id`."""

        def _exec() -> list[ChatThreadMemberRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT thread_id, employee_id, last_read_at
                    FROM chat_thread_members
                    WHERE thread_id = %s
                    ORDER BY employee_id ASC
                    """,
                    (thread_id,),
                )
                return [_row_to_member(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def list_members_for_threads(
        self,
        thread_ids: Sequence[UUID],
    ) -> dict[UUID, list[ChatThreadMemberRecord]]:
        """Batch-load members for multiple threads keyed by `thread_id`."""
        unique_ids = list(dict.fromkeys(thread_ids))
        if not unique_ids:
            return {}

        def _exec() -> dict[UUID, list[ChatThreadMemberRecord]]:
            grouped: dict[UUID, list[ChatThreadMemberRecord]] = {tid: [] for tid in unique_ids}
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT thread_id, employee_id, last_read_at
                    FROM chat_thread_members
                    WHERE thread_id = ANY(%s)
                    ORDER BY thread_id ASC, employee_id ASC
                    """,
                    (unique_ids,),
                )
                for row in cur.fetchall():
                    member = _row_to_member(row)
                    grouped.setdefault(member.thread_id, []).append(member)
            return grouped

        return run_db_operation(_exec)

    def list_latest_messages_for_threads(
        self,
        thread_ids: Sequence[UUID],
    ) -> dict[UUID, ChatMessageRecord]:
        """Batch-load the single newest message per thread keyed by `thread_id`."""
        unique_ids = list(dict.fromkeys(thread_ids))
        if not unique_ids:
            return {}

        def _exec() -> dict[UUID, ChatMessageRecord]:
            latest: dict[UUID, ChatMessageRecord] = {}
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT DISTINCT ON (cm.thread_id)
                        cm.id,
                        cm.thread_id,
                        cm.sender_id,
                        e.full_name AS sender_name,
                        cm.body,
                        cm.message_kind,
                        cm.created_at
                    FROM chat_messages cm
                    JOIN employees e ON e.id = cm.sender_id
                    WHERE cm.thread_id = ANY(%s)
                    ORDER BY cm.thread_id ASC, cm.created_at DESC, cm.id DESC
                    """,
                    (unique_ids,),
                )
                for row in cur.fetchall():
                    msg = _row_to_message(row)
                    latest[msg.thread_id] = msg
            return latest

        return run_db_operation(_exec)

    def list_messages(
        self,
        thread_id: UUID,
        *,
        limit: int = 200,
    ) -> list[ChatMessageRecord]:
        """Return chronologically ordered messages for `thread_id` joined with sender name."""
        if limit < 1:
            raise ValueError("Message limit must be >= 1.")

        def _exec() -> list[ChatMessageRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        cm.id,
                        cm.thread_id,
                        cm.sender_id,
                        e.full_name AS sender_name,
                        cm.body,
                        cm.message_kind,
                        cm.created_at
                    FROM chat_messages cm
                    JOIN employees e ON e.id = cm.sender_id
                    WHERE cm.thread_id = %s
                    ORDER BY cm.created_at ASC, cm.id ASC
                    LIMIT %s
                    """,
                    (thread_id, limit),
                )
                return [_row_to_message(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def create_message(
        self,
        thread_id: UUID,
        sender_id: UUID,
        body: str,
        *,
        message_kind: str = "TEXT",
    ) -> ChatMessageRecord:
        """Persist a validated chat message in `chat_messages` and return it with `sender_name`."""
        if message_kind not in VALID_MESSAGE_KINDS:
            raise ValueError(f"Unsupported chat message_kind: {message_kind!r}")
        cleaned = body.strip()
        if not (MIN_MESSAGE_LENGTH <= len(cleaned) <= MAX_MESSAGE_LENGTH):
            raise ValueError(
                f"Chat message body must be between {MIN_MESSAGE_LENGTH} and "
                f"{MAX_MESSAGE_LENGTH} non-whitespace characters."
            )

        def _exec() -> ChatMessageRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    WITH inserted AS (
                        INSERT INTO chat_messages (thread_id, sender_id, body, message_kind)
                        VALUES (%s, %s, %s, %s)
                        RETURNING id, thread_id, sender_id, body, message_kind, created_at
                    )
                    SELECT
                        i.id,
                        i.thread_id,
                        i.sender_id,
                        e.full_name AS sender_name,
                        i.body,
                        i.message_kind,
                        i.created_at
                    FROM inserted i
                    JOIN employees e ON e.id = i.sender_id
                    """,
                    (thread_id, sender_id, cleaned, message_kind),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to persist chat message.")
                return _row_to_message(row)

        return run_db_operation(_exec)

    def mark_thread_read(
        self,
        thread_id: UUID,
        employee_id: UUID,
        *,
        read_at: datetime | None = None,
    ) -> ChatThreadMemberRecord:
        """Upsert `last_read_at` for `(thread_id, employee_id)` in `chat_thread_members`."""

        def _exec() -> ChatThreadMemberRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO chat_thread_members (thread_id, employee_id, last_read_at)
                    VALUES (%s, %s, COALESCE(%s, NOW()))
                    ON CONFLICT (thread_id, employee_id)
                    DO UPDATE SET last_read_at = COALESCE(EXCLUDED.last_read_at, NOW())
                    RETURNING thread_id, employee_id, last_read_at
                    """,
                    (thread_id, employee_id, read_at),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to update chat thread read timestamp.")
                return _row_to_member(row)

        return run_db_operation(_exec)
