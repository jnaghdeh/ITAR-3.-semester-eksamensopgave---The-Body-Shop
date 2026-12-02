"""PostgreSQL repository for shift checklists and handover notes (T128, US-17, FR-028).

Layer 3 (data) ONLY: parameterised psycopg SQL, zero business or HTTP imports.
Enforces `handover_notes.note_body` `CHECK (char_length(trim(note_body)) BETWEEN 1 AND 1000)`
both in Python pre-checks and via the PostgreSQL table constraint.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from typing import Any
from uuid import UUID

import psycopg

from bodyshift.data.db import DataError, run_db_operation
from bodyshift.data.records import (
    ChecklistCompletionRecord,
    ChecklistTemplateItemRecord,
    HandoverNoteRecord,
)

ConnectionSource = psycopg.Connection[Any] | Callable[[], psycopg.Connection[Any]]


def _row_to_template(row: dict[str, Any]) -> ChecklistTemplateItemRecord:
    return ChecklistTemplateItemRecord(
        id=row["id"],
        shift_type_id=row["shift_type_id"],
        item_text_da=row["item_text_da"],
        sort_order=int(row["sort_order"]),
    )


def _row_to_completion(row: dict[str, Any]) -> ChecklistCompletionRecord:
    return ChecklistCompletionRecord(
        shift_id=row["shift_id"],
        checklist_item_id=row["checklist_item_id"],
        completed_by=row["completed_by"],
        completed_at=row["completed_at"],
        completed_by_name=row.get("completed_by_name"),
    )


def _row_to_handover_note(row: dict[str, Any]) -> HandoverNoteRecord:
    return HandoverNoteRecord(
        id=row["id"],
        shift_id=row["shift_id"],
        local_date=row["local_date"],
        author_id=row["author_id"],
        note_body=row["note_body"],
        created_at=row["created_at"],
        author_name=row.get("author_name"),
    )


class ChecklistRepository:
    """Parameterised SQL persistence for checklist templates, completions, and handover notes."""

    def __init__(self, conn: ConnectionSource) -> None:
        self._conn_source = conn

    @property
    def _conn(self) -> psycopg.Connection[Any]:
        return self._conn_source() if callable(self._conn_source) else self._conn_source

    def list_templates_for_shift_type(
        self,
        shift_type_id: UUID,
    ) -> list[ChecklistTemplateItemRecord]:
        def _exec() -> list[ChecklistTemplateItemRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, shift_type_id, item_text_da, sort_order
                    FROM checklist_templates
                    WHERE shift_type_id = %s
                    ORDER BY sort_order ASC, id ASC
                    """,
                    (shift_type_id,),
                )
                return [_row_to_template(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def get_template_item(self, item_id: UUID) -> ChecklistTemplateItemRecord | None:
        def _exec() -> ChecklistTemplateItemRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, shift_type_id, item_text_da, sort_order
                    FROM checklist_templates
                    WHERE id = %s
                    """,
                    (item_id,),
                )
                row = cur.fetchone()
                return _row_to_template(row) if row is not None else None

        return run_db_operation(_exec)

    def replace_templates_for_shift_type(
        self,
        shift_type_id: UUID,
        items: Sequence[tuple[str, int]],
    ) -> list[ChecklistTemplateItemRecord]:
        """Atomically replace all checklist template items for `shift_type_id`."""

        def _exec() -> list[ChecklistTemplateItemRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    DELETE FROM checklist_templates
                    WHERE shift_type_id = %s
                    """,
                    (shift_type_id,),
                )
                created: list[ChecklistTemplateItemRecord] = []
                for item_text_da, sort_order in items:
                    cur.execute(
                        """
                        INSERT INTO checklist_templates (shift_type_id, item_text_da, sort_order)
                        VALUES (%s, %s, %s)
                        RETURNING id, shift_type_id, item_text_da, sort_order
                        """,
                        (shift_type_id, item_text_da, sort_order),
                    )
                    row = cur.fetchone()
                    if row is None:
                        raise DataError("Failed to insert checklist template item.")
                    created.append(_row_to_template(row))
                created.sort(key=lambda item: (item.sort_order, str(item.id)))
                return created

        return run_db_operation(_exec)

    def list_completions_for_shift(
        self,
        shift_id: UUID,
    ) -> list[ChecklistCompletionRecord]:
        def _exec() -> list[ChecklistCompletionRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        cc.shift_id,
                        cc.checklist_item_id,
                        cc.completed_by,
                        cc.completed_at,
                        e.full_name AS completed_by_name
                    FROM checklist_completions cc
                    JOIN employees e ON e.id = cc.completed_by
                    WHERE cc.shift_id = %s
                    """,
                    (shift_id,),
                )
                return [_row_to_completion(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def toggle_completion(
        self,
        shift_id: UUID,
        checklist_item_id: UUID,
        *,
        completed: bool,
        completed_by: UUID,
    ) -> ChecklistCompletionRecord | None:
        """Mark a shift checklist item completed (upsert) or uncompleted (delete)."""

        def _exec() -> ChecklistCompletionRecord | None:
            with self._conn.cursor() as cur:
                if not completed:
                    cur.execute(
                        """
                        DELETE FROM checklist_completions
                        WHERE shift_id = %s AND checklist_item_id = %s
                        """,
                        (shift_id, checklist_item_id),
                    )
                    return None

                cur.execute(
                    """
                    INSERT INTO checklist_completions (
                        shift_id, checklist_item_id, completed_by, completed_at
                    )
                    VALUES (%s, %s, %s, NOW())
                    ON CONFLICT (shift_id, checklist_item_id) DO UPDATE
                    SET completed_by = EXCLUDED.completed_by,
                        completed_at = NOW()
                    RETURNING shift_id, checklist_item_id, completed_by, completed_at
                    """,
                    (shift_id, checklist_item_id, completed_by),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to toggle checklist completion.")
                cur.execute(
                    "SELECT full_name FROM employees WHERE id = %s",
                    (row["completed_by"],),
                )
                emp_row = cur.fetchone()
                row_with_name = dict(row)
                row_with_name["completed_by_name"] = (
                    emp_row["full_name"] if emp_row is not None else None
                )
                return _row_to_completion(row_with_name)

        return run_db_operation(_exec)

    def list_handover_notes_for_date_or_shift(
        self,
        *,
        shift_id: UUID | None = None,
        local_dates: Sequence[date] | None = None,
    ) -> list[HandoverNoteRecord]:
        """List handover notes matching `shift_id` and/or any date in `local_dates`."""
        clauses: list[str] = []
        params: list[Any] = []
        if shift_id is not None:
            clauses.append("hn.shift_id = %s")
            params.append(shift_id)
        if local_dates:
            clauses.append("hn.local_date = ANY(%s)")
            params.append(list(local_dates))

        if not clauses:
            return []

        where_sql = " OR ".join(clauses)

        def _exec() -> list[HandoverNoteRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT
                        hn.id,
                        hn.shift_id,
                        hn.local_date,
                        hn.author_id,
                        hn.note_body,
                        hn.created_at,
                        e.full_name AS author_name
                    FROM handover_notes hn
                    JOIN employees e ON e.id = hn.author_id
                    WHERE {where_sql}
                    ORDER BY hn.local_date ASC, hn.created_at ASC, hn.id ASC
                    """,
                    tuple(params),
                )
                return [_row_to_handover_note(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def create_handover_note(
        self,
        *,
        shift_id: UUID,
        local_date: date,
        author_id: UUID,
        note_body: str,
    ) -> HandoverNoteRecord:
        """Persist a handover note enforcing `char_length(trim(note_body)) BETWEEN 1 AND 1000`."""
        trimmed = note_body.strip()
        if not (1 <= len(trimmed) <= 1000):
            raise ValueError(
                "handover_notes.note_body must have trimmed length between 1 and 1000."
            )

        def _exec() -> HandoverNoteRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO handover_notes (shift_id, local_date, author_id, note_body)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id, shift_id, local_date, author_id, note_body, created_at
                    """,
                    (shift_id, local_date, author_id, trimmed),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to create handover note.")
                cur.execute(
                    "SELECT full_name FROM employees WHERE id = %s",
                    (author_id,),
                )
                emp_row = cur.fetchone()
                row_with_name = dict(row)
                row_with_name["author_name"] = (
                    emp_row["full_name"] if emp_row is not None else None
                )
                return _row_to_handover_note(row_with_name)

        return run_db_operation(_exec)
