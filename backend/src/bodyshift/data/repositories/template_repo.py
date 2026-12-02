"""PostgreSQL repository for reusable 1/2/4-week shift templates (T118, US-08).

Layer 3 (data) ONLY: zero imports from bodyshift.business or bodyshift.presentation.
Enforces:
- `weeks_count IN (1, 2, 4)`
- `week_offset BETWEEN 0 AND 3` (and `< weeks_count`)
- `weekday BETWEEN 0 AND 6`
- `end_time > start_time`
- `0 <= break_minutes < 240`
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import time
from typing import Any
from uuid import UUID

import psycopg

from bodyshift.data.db import DataError, run_db_operation
from bodyshift.data.records import ShiftTemplateItemRecord, ShiftTemplateRecord

ConnectionSource = psycopg.Connection[Any] | Callable[[], psycopg.Connection[Any]]

VALID_WEEKS_COUNTS = frozenset({1, 2, 4})


@dataclass(frozen=True, slots=True)
class NewShiftTemplateItem:
    """Validated input tuple for inserting a child row in `shift_template_items`."""

    week_offset: int
    weekday: int
    shift_type_id: UUID
    employee_id: UUID | None
    start_time: time
    end_time: time
    break_minutes: int = 0


def _row_to_template(row: dict[str, Any]) -> ShiftTemplateRecord:
    return ShiftTemplateRecord(
        id=row["id"],
        name=row["name"],
        weeks_count=row["weeks_count"],
        created_by=row["created_by"],
        created_at=row["created_at"],
    )


def _row_to_template_item(row: dict[str, Any]) -> ShiftTemplateItemRecord:
    return ShiftTemplateItemRecord(
        id=row["id"],
        template_id=row["template_id"],
        week_offset=row["week_offset"],
        weekday=row["weekday"],
        shift_type_id=row["shift_type_id"],
        employee_id=row["employee_id"],
        start_time=row["start_time"],
        end_time=row["end_time"],
        break_minutes=row["break_minutes"],
    )


def _validate_template_inputs(
    *,
    name: str,
    weeks_count: int,
    items: Sequence[NewShiftTemplateItem],
) -> str:
    cleaned_name = name.strip()
    if not cleaned_name:
        raise ValueError("Template name must not be empty.")
    if weeks_count not in VALID_WEEKS_COUNTS:
        raise ValueError(f"weeks_count must be 1, 2, or 4, got {weeks_count}")
    for item in items:
        if not (0 <= item.week_offset <= 3) or item.week_offset >= weeks_count:
            raise ValueError(
                f"week_offset must be in [0, {weeks_count - 1}], got {item.week_offset}"
            )
        if not (0 <= item.weekday <= 6):
            raise ValueError(f"weekday must be in [0, 6], got {item.weekday}")
        if item.end_time <= item.start_time:
            raise ValueError(
                f"end_time ({item.end_time}) must be strictly after start_time ({item.start_time})"
            )
        if not (0 <= item.break_minutes < 240):
            raise ValueError(f"break_minutes must be in [0, 239], got {item.break_minutes}")
    return cleaned_name


class TemplateRepository:
    """Parameterised SQL repository for `shift_templates` and `shift_template_items`."""

    def __init__(self, conn: ConnectionSource) -> None:
        self._conn_source = conn

    @property
    def _conn(self) -> psycopg.Connection[Any]:
        return (
            self._conn_source()
            if callable(self._conn_source)
            else self._conn_source
        )

    def list_templates(
        self,
    ) -> list[tuple[ShiftTemplateRecord, list[ShiftTemplateItemRecord]]]:
        """Return all saved shift templates with their ordered child items."""

        def _exec() -> list[tuple[ShiftTemplateRecord, list[ShiftTemplateItemRecord]]]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, name, weeks_count, created_by, created_at
                    FROM shift_templates
                    ORDER BY created_at DESC, id DESC
                    """
                )
                templates = [_row_to_template(row) for row in cur.fetchall()]
                if not templates:
                    return []

                template_ids = [t.id for t in templates]
                cur.execute(
                    """
                    SELECT
                        id, template_id, week_offset, weekday, shift_type_id,
                        employee_id, start_time, end_time, break_minutes
                    FROM shift_template_items
                    WHERE template_id = ANY(%s)
                    ORDER BY week_offset ASC, weekday ASC, start_time ASC, id ASC
                    """,
                    (template_ids,),
                )
                items_by_template: dict[UUID, list[ShiftTemplateItemRecord]] = {
                    t.id: [] for t in templates
                }
                for row in cur.fetchall():
                    item = _row_to_template_item(row)
                    items_by_template[item.template_id].append(item)

                return [(t, items_by_template[t.id]) for t in templates]

        return run_db_operation(_exec)

    def get_template_with_items(
        self,
        template_id: UUID,
    ) -> tuple[ShiftTemplateRecord, list[ShiftTemplateItemRecord]] | None:
        """Fetch one template and its ordered items, or `None` if not found."""

        def _exec() -> tuple[ShiftTemplateRecord, list[ShiftTemplateItemRecord]] | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, name, weeks_count, created_by, created_at
                    FROM shift_templates
                    WHERE id = %s
                    """,
                    (template_id,),
                )
                row = cur.fetchone()
                if row is None:
                    return None
                template = _row_to_template(row)

                cur.execute(
                    """
                    SELECT
                        id, template_id, week_offset, weekday, shift_type_id,
                        employee_id, start_time, end_time, break_minutes
                    FROM shift_template_items
                    WHERE template_id = %s
                    ORDER BY week_offset ASC, weekday ASC, start_time ASC, id ASC
                    """,
                    (template_id,),
                )
                items = [_row_to_template_item(item_row) for item_row in cur.fetchall()]
                return (template, items)

        return run_db_operation(_exec)

    def create_template_with_items(
        self,
        *,
        name: str,
        weeks_count: int,
        created_by: UUID,
        items: Sequence[NewShiftTemplateItem],
    ) -> tuple[ShiftTemplateRecord, list[ShiftTemplateItemRecord]]:
        """Persist a new `shift_templates` parent row and all child `shift_template_items`."""
        cleaned_name = _validate_template_inputs(
            name=name,
            weeks_count=weeks_count,
            items=items,
        )

        def _exec() -> tuple[ShiftTemplateRecord, list[ShiftTemplateItemRecord]]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO shift_templates (name, weeks_count, created_by)
                    VALUES (%s, %s, %s)
                    RETURNING id, name, weeks_count, created_by, created_at
                    """,
                    (cleaned_name, weeks_count, created_by),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to create shift template.")
                template = _row_to_template(row)

                created_items: list[ShiftTemplateItemRecord] = []
                for item in items:
                    cur.execute(
                        """
                        INSERT INTO shift_template_items (
                            template_id, week_offset, weekday, shift_type_id,
                            employee_id, start_time, end_time, break_minutes
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING
                            id, template_id, week_offset, weekday, shift_type_id,
                            employee_id, start_time, end_time, break_minutes
                        """,
                        (
                            template.id,
                            item.week_offset,
                            item.weekday,
                            item.shift_type_id,
                            item.employee_id,
                            item.start_time,
                            item.end_time,
                            item.break_minutes,
                        ),
                    )
                    item_row = cur.fetchone()
                    if item_row is None:
                        raise DataError("Failed to create shift template item.")
                    created_items.append(_row_to_template_item(item_row))

                created_items.sort(
                    key=lambda rec: (rec.week_offset, rec.weekday, rec.start_time, str(rec.id))
                )
                return (template, created_items)

        return run_db_operation(_exec)

    def delete_template(self, template_id: UUID) -> bool:
        """Delete a saved template (cascades to `shift_template_items`)."""

        def _exec() -> bool:
            with self._conn.cursor() as cur:
                cur.execute("DELETE FROM shift_templates WHERE id = %s", (template_id,))
                return cur.rowcount > 0

        return run_db_operation(_exec)
