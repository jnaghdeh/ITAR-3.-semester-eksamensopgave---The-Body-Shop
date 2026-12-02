"""PostgreSQL repository for store_settings, store_opening_hours, and shift_types."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg
from psycopg import sql

from bodyshift.data.db import DataError, run_db_operation
from bodyshift.data.records import (
    ShiftTypeRecord,
    StoreOpeningHourRecord,
    StoreSettingsRecord,
)

ConnectionSource = psycopg.Connection[Any] | Callable[[], psycopg.Connection[Any]]

_UNSET: Any = object()


def _row_to_settings(row: dict[str, Any]) -> StoreSettingsRecord:
    return StoreSettingsRecord(
        id=row["id"],
        store_name=row["store_name"],
        timezone=row["timezone"],
        supplement_evening_dkk=row["supplement_evening_dkk"],
        supplement_saturday_dkk=row["supplement_saturday_dkk"],
        supplement_sunday_holiday_dkk=row["supplement_sunday_holiday_dkk"],
        weekly_wage_budget_dkk=row["weekly_wage_budget_dkk"],
        vapid_public_key=row["vapid_public_key"],
        vapid_private_key=row["vapid_private_key"],
        updated_at=row["updated_at"],
    )


def _row_to_opening_hour(row: dict[str, Any]) -> StoreOpeningHourRecord:
    return StoreOpeningHourRecord(
        weekday=row["weekday"],
        is_open=row["is_open"],
        opens_at=row["opens_at"],
        closes_at=row["closes_at"],
        closed_on_public_holidays=row["closed_on_public_holidays"],
    )


def _row_to_shift_type(row: dict[str, Any]) -> ShiftTypeRecord:
    return ShiftTypeRecord(
        id=row["id"],
        code=row["code"],
        name_da=row["name_da"],
        color_hex=row["color_hex"],
        sort_order=row["sort_order"],
    )


class StoreSettingsRepository:
    """Parameterised SQL operations on store configuration tables."""

    def __init__(self, conn: ConnectionSource) -> None:
        self._conn_source = conn

    @property
    def _conn(self) -> psycopg.Connection[Any]:
        return (
            self._conn_source()
            if callable(self._conn_source)
            else self._conn_source
        )

    def get_settings(self) -> StoreSettingsRecord | None:
        def _exec() -> StoreSettingsRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        id,
                        store_name,
                        timezone,
                        supplement_evening_dkk,
                        supplement_saturday_dkk,
                        supplement_sunday_holiday_dkk,
                        weekly_wage_budget_dkk,
                        vapid_public_key,
                        vapid_private_key,
                        updated_at
                    FROM store_settings
                    WHERE id = 1
                    """
                )
                row = cur.fetchone()
                return _row_to_settings(row) if row is not None else None

        return run_db_operation(_exec)

    def update_settings(
        self,
        *,
        store_name: str | None = None,
        supplement_evening_dkk: Decimal | None = None,
        supplement_saturday_dkk: Decimal | None = None,
        supplement_sunday_holiday_dkk: Decimal | None = None,
        weekly_wage_budget_dkk: Decimal | None = _UNSET,
    ) -> StoreSettingsRecord:
        def _exec() -> StoreSettingsRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO store_settings (id)
                    VALUES (1)
                    ON CONFLICT (id) DO NOTHING
                    """
                )
                assignments: list[sql.Composable] = [sql.SQL("updated_at = NOW()")]
                params: list[Any] = []

                if store_name is not None:
                    assignments.append(sql.SQL("store_name = %s"))
                    params.append(store_name)
                if supplement_evening_dkk is not None:
                    assignments.append(sql.SQL("supplement_evening_dkk = %s"))
                    params.append(supplement_evening_dkk)
                if supplement_saturday_dkk is not None:
                    assignments.append(sql.SQL("supplement_saturday_dkk = %s"))
                    params.append(supplement_saturday_dkk)
                if supplement_sunday_holiday_dkk is not None:
                    assignments.append(sql.SQL("supplement_sunday_holiday_dkk = %s"))
                    params.append(supplement_sunday_holiday_dkk)
                if weekly_wage_budget_dkk is not _UNSET:
                    assignments.append(sql.SQL("weekly_wage_budget_dkk = %s"))
                    params.append(weekly_wage_budget_dkk)

                query = sql.SQL(
                    """
                    UPDATE store_settings
                    SET {assignments}
                    WHERE id = 1
                    RETURNING
                        id,
                        store_name,
                        timezone,
                        supplement_evening_dkk,
                        supplement_saturday_dkk,
                        supplement_sunday_holiday_dkk,
                        weekly_wage_budget_dkk,
                        vapid_public_key,
                        vapid_private_key,
                        updated_at
                    """
                ).format(assignments=sql.SQL(", ").join(assignments))
                cur.execute(query, params)
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to update store_settings singleton row.")
                return _row_to_settings(row)

        return run_db_operation(_exec)

    def save_vapid_keys(
        self,
        vapid_public_key: str,
        vapid_private_key: str,
    ) -> StoreSettingsRecord:
        def _exec() -> StoreSettingsRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO store_settings (id, vapid_public_key, vapid_private_key, updated_at)
                    VALUES (1, %s, %s, NOW())
                    ON CONFLICT (id) DO UPDATE
                    SET
                        vapid_public_key = EXCLUDED.vapid_public_key,
                        vapid_private_key = EXCLUDED.vapid_private_key,
                        updated_at = NOW()
                    RETURNING
                        id,
                        store_name,
                        timezone,
                        supplement_evening_dkk,
                        supplement_saturday_dkk,
                        supplement_sunday_holiday_dkk,
                        weekly_wage_budget_dkk,
                        vapid_public_key,
                        vapid_private_key,
                        updated_at
                    """,
                    (vapid_public_key, vapid_private_key),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to persist VAPID keys into store_settings.")
                return _row_to_settings(row)

        return run_db_operation(_exec)

    def save_vapid_keys_if_missing(
        self,
        vapid_public_key: str,
        vapid_private_key: str,
    ) -> StoreSettingsRecord:
        """Atomically persist VAPID keys only if none are currently stored (concurrency-safe)."""

        def _exec() -> StoreSettingsRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO store_settings (id, vapid_public_key, vapid_private_key, updated_at)
                    VALUES (1, %s, %s, NOW())
                    ON CONFLICT (id) DO UPDATE
                    SET
                        vapid_public_key = CASE
                            WHEN store_settings.vapid_public_key IS NULL
                                AND store_settings.vapid_private_key IS NULL
                            THEN EXCLUDED.vapid_public_key
                            ELSE store_settings.vapid_public_key
                        END,
                        vapid_private_key = CASE
                            WHEN store_settings.vapid_public_key IS NULL
                                AND store_settings.vapid_private_key IS NULL
                            THEN EXCLUDED.vapid_private_key
                            ELSE store_settings.vapid_private_key
                        END,
                        updated_at = CASE
                            WHEN store_settings.vapid_public_key IS NULL
                                AND store_settings.vapid_private_key IS NULL
                            THEN NOW()
                            ELSE store_settings.updated_at
                        END
                    RETURNING
                        id,
                        store_name,
                        timezone,
                        supplement_evening_dkk,
                        supplement_saturday_dkk,
                        supplement_sunday_holiday_dkk,
                        weekly_wage_budget_dkk,
                        vapid_public_key,
                        vapid_private_key,
                        updated_at
                    """,
                    (vapid_public_key, vapid_private_key),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to persist VAPID keys into store_settings.")
                return _row_to_settings(row)

        return run_db_operation(_exec)

    def get_opening_hours(self) -> list[StoreOpeningHourRecord]:
        def _exec() -> list[StoreOpeningHourRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT weekday, is_open, opens_at, closes_at, closed_on_public_holidays
                    FROM store_opening_hours
                    ORDER BY weekday ASC
                    """
                )
                return [_row_to_opening_hour(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def update_opening_hours(
        self,
        hours: Sequence[StoreOpeningHourRecord],
    ) -> list[StoreOpeningHourRecord]:
        def _exec() -> list[StoreOpeningHourRecord]:
            with self._conn.cursor() as cur:
                for item in hours:
                    cur.execute(
                        """
                        INSERT INTO store_opening_hours (
                            weekday, is_open, opens_at, closes_at, closed_on_public_holidays
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT (weekday) DO UPDATE
                        SET
                            is_open = EXCLUDED.is_open,
                            opens_at = EXCLUDED.opens_at,
                            closes_at = EXCLUDED.closes_at,
                            closed_on_public_holidays = EXCLUDED.closed_on_public_holidays
                        """,
                        (
                            item.weekday,
                            item.is_open,
                            item.opens_at,
                            item.closes_at,
                            item.closed_on_public_holidays,
                        ),
                    )
                cur.execute(
                    """
                    SELECT weekday, is_open, opens_at, closes_at, closed_on_public_holidays
                    FROM store_opening_hours
                    ORDER BY weekday ASC
                    """
                )
                return [_row_to_opening_hour(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def list_shift_types(self) -> list[ShiftTypeRecord]:
        def _exec() -> list[ShiftTypeRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, code, name_da, color_hex, sort_order
                    FROM shift_types
                    ORDER BY sort_order ASC, code ASC
                    """
                )
                return [_row_to_shift_type(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def get_shift_type(self, shift_type_id: UUID) -> ShiftTypeRecord | None:
        def _exec() -> ShiftTypeRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, code, name_da, color_hex, sort_order
                    FROM shift_types
                    WHERE id = %s
                    """,
                    (shift_type_id,),
                )
                row = cur.fetchone()
                return _row_to_shift_type(row) if row is not None else None

        return run_db_operation(_exec)
