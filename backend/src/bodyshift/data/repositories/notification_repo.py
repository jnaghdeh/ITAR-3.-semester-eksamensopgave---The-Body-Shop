"""PostgreSQL repository for notifications, quiet-mode preferences, and Web Push subscriptions."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from typing import Any
from uuid import UUID

import psycopg
from psycopg import sql

from bodyshift.data.db import DataError, run_db_operation
from bodyshift.data.records import (
    NewNotificationRecord,
    NotificationPreferencesRecord,
    NotificationRecord,
    PushSubscriptionRecord,
)

ConnectionSource = psycopg.Connection[Any] | Callable[[], psycopg.Connection[Any]]


def _row_to_notification(row: dict[str, Any]) -> NotificationRecord:
    return NotificationRecord(
        id=row["id"],
        recipient_id=row["recipient_id"],
        category=row["category"],
        title_da=row["title_da"],
        body_da=row["body_da"],
        link_path=row["link_path"],
        is_read=row["is_read"],
        created_at=row["created_at"],
    )


def _row_to_preferences(row: dict[str, Any]) -> NotificationPreferencesRecord:
    return NotificationPreferencesRecord(
        employee_id=row["employee_id"],
        mute_group_chat=row["mute_group_chat"],
        quiet_on_days_off=row["quiet_on_days_off"],
        receive_critical_shift_alerts=row["receive_critical_shift_alerts"],
        web_push_enabled=row["web_push_enabled"],
        updated_at=row["updated_at"],
    )


def _row_to_push_subscription(row: dict[str, Any]) -> PushSubscriptionRecord:
    return PushSubscriptionRecord(
        id=row["id"],
        employee_id=row["employee_id"],
        endpoint=row["endpoint"],
        p256dh_key=row["p256dh_key"],
        auth_key=row["auth_key"],
        created_at=row["created_at"],
    )


class NotificationRepository:
    """Parameterised SQL operations on notifications, preferences, and push_subscriptions."""

    def __init__(self, conn: ConnectionSource) -> None:
        self._conn_source = conn

    @property
    def _conn(self) -> psycopg.Connection[Any]:
        return (
            self._conn_source()
            if callable(self._conn_source)
            else self._conn_source
        )

    def create_notifications(
        self,
        items: Sequence[NewNotificationRecord],
    ) -> list[NotificationRecord]:
        if not items:
            return []

        def _exec() -> list[NotificationRecord]:
            created: list[NotificationRecord] = []
            with self._conn.cursor() as cur:
                for item in items:
                    cur.execute(
                        """
                        INSERT INTO notifications (
                            recipient_id, category, title_da, body_da, link_path
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        RETURNING
                            id,
                            recipient_id,
                            category,
                            title_da,
                            body_da,
                            link_path,
                            is_read,
                            created_at
                        """,
                        (
                            item.recipient_id,
                            item.category,
                            item.title_da,
                            item.body_da,
                            item.link_path,
                        ),
                    )
                    row = cur.fetchone()
                    if row is None:
                        raise DataError("Failed to create notification record.")
                    created.append(_row_to_notification(row))
            return created

        return run_db_operation(_exec)

    def get_by_id(self, notification_id: UUID) -> NotificationRecord | None:
        """Fetch a notification by ID so services can distinguish 404 vs 403 ownership."""

        def _exec() -> NotificationRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        id,
                        recipient_id,
                        category,
                        title_da,
                        body_da,
                        link_path,
                        is_read,
                        created_at
                    FROM notifications
                    WHERE id = %s
                    """,
                    (notification_id,),
                )
                row = cur.fetchone()
                return _row_to_notification(row) if row is not None else None

        return run_db_operation(_exec)

    def list_for_employee(
        self,
        employee_id: UUID,
        *,
        limit: int = 50,
        unread_only: bool = False,
    ) -> list[NotificationRecord]:
        if limit <= 0:
            raise ValueError(f"limit must be positive, got {limit}")

        def _exec() -> list[NotificationRecord]:
            with self._conn.cursor() as cur:
                if unread_only:
                    cur.execute(
                        """
                        SELECT
                            id,
                            recipient_id,
                            category,
                            title_da,
                            body_da,
                            link_path,
                            is_read,
                            created_at
                        FROM notifications
                        WHERE recipient_id = %s AND is_read = FALSE
                        ORDER BY created_at DESC
                        LIMIT %s
                        """,
                        (employee_id, limit),
                    )
                else:
                    cur.execute(
                        """
                        SELECT
                            id,
                            recipient_id,
                            category,
                            title_da,
                            body_da,
                            link_path,
                            is_read,
                            created_at
                        FROM notifications
                        WHERE recipient_id = %s
                        ORDER BY created_at DESC
                        LIMIT %s
                        """,
                        (employee_id, limit),
                    )
                return [_row_to_notification(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def count_unread(self, employee_id: UUID) -> int:
        def _exec() -> int:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM notifications
                    WHERE recipient_id = %s AND is_read = FALSE
                    """,
                    (employee_id,),
                )
                row = cur.fetchone()
                return int(row["cnt"]) if row is not None else 0

        return run_db_operation(_exec)

    def mark_read(
        self,
        notification_id: UUID,
        employee_id: UUID,
    ) -> NotificationRecord | None:
        def _exec() -> NotificationRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE notifications
                    SET is_read = TRUE
                    WHERE id = %s AND recipient_id = %s
                    RETURNING
                        id,
                        recipient_id,
                        category,
                        title_da,
                        body_da,
                        link_path,
                        is_read,
                        created_at
                    """,
                    (notification_id, employee_id),
                )
                row = cur.fetchone()
                return _row_to_notification(row) if row is not None else None

        return run_db_operation(_exec)

    def mark_all_read(self, employee_id: UUID) -> int:
        """Mark all unread notifications for `employee_id` as read (T164)."""

        def _exec() -> int:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE notifications
                    SET is_read = TRUE
                    WHERE recipient_id = %s AND is_read = FALSE
                    """,
                    (employee_id,),
                )
                return int(cur.rowcount or 0)

        return run_db_operation(_exec)

    def mark_chat_notifications_read(
        self,
        employee_id: UUID,
        *,
        thread_id: UUID | None = None,
    ) -> int:
        """Mark unread chat notifications as read when the employee views a thread (FR-026)."""

        def _exec() -> int:
            with self._conn.cursor() as cur:
                if thread_id is not None:
                    expected_link = f"/chat?threadId={thread_id}"
                    cur.execute(
                        """
                        UPDATE notifications
                        SET is_read = TRUE
                        WHERE recipient_id = %s
                          AND is_read = FALSE
                          AND category IN ('DIRECT_CHAT', 'GROUP_CHAT')
                          AND (link_path = %s OR link_path = '/chat' OR link_path IS NULL)
                        """,
                        (employee_id, expected_link),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE notifications
                        SET is_read = TRUE
                        WHERE recipient_id = %s
                          AND is_read = FALSE
                          AND category IN ('DIRECT_CHAT', 'GROUP_CHAT')
                        """,
                        (employee_id,),
                    )
                return int(cur.rowcount or 0)

        return run_db_operation(_exec)

    def get_or_create_preferences(
        self,
        employee_id: UUID,
    ) -> NotificationPreferencesRecord:
        def _exec() -> NotificationPreferencesRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO notification_preferences (employee_id)
                    VALUES (%s)
                    ON CONFLICT (employee_id) DO NOTHING
                    """,
                    (employee_id,),
                )
                cur.execute(
                    """
                    SELECT
                        employee_id,
                        mute_group_chat,
                        quiet_on_days_off,
                        receive_critical_shift_alerts,
                        web_push_enabled,
                        updated_at
                    FROM notification_preferences
                    WHERE employee_id = %s
                    """,
                    (employee_id,),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to load notification preferences.")
                return _row_to_preferences(row)

        return run_db_operation(_exec)

    def update_preferences(
        self,
        employee_id: UUID,
        *,
        mute_group_chat: bool | None = None,
        quiet_on_days_off: bool | None = None,
        receive_critical_shift_alerts: bool | None = None,
        web_push_enabled: bool | None = None,
    ) -> NotificationPreferencesRecord:
        def _exec() -> NotificationPreferencesRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO notification_preferences (employee_id)
                    VALUES (%s)
                    ON CONFLICT (employee_id) DO NOTHING
                    """,
                    (employee_id,),
                )
                assignments: list[sql.Composable] = [sql.SQL("updated_at = NOW()")]
                params: list[Any] = []

                if mute_group_chat is not None:
                    assignments.append(sql.SQL("mute_group_chat = %s"))
                    params.append(mute_group_chat)
                if quiet_on_days_off is not None:
                    assignments.append(sql.SQL("quiet_on_days_off = %s"))
                    params.append(quiet_on_days_off)
                if receive_critical_shift_alerts is not None:
                    assignments.append(sql.SQL("receive_critical_shift_alerts = %s"))
                    params.append(receive_critical_shift_alerts)
                if web_push_enabled is not None:
                    assignments.append(sql.SQL("web_push_enabled = %s"))
                    params.append(web_push_enabled)

                params.append(employee_id)
                query = sql.SQL(
                    """
                    UPDATE notification_preferences
                    SET {assignments}
                    WHERE employee_id = %s
                    RETURNING
                        employee_id,
                        mute_group_chat,
                        quiet_on_days_off,
                        receive_critical_shift_alerts,
                        web_push_enabled,
                        updated_at
                    """
                ).format(assignments=sql.SQL(", ").join(assignments))
                cur.execute(query, params)
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to update notification preferences.")
                return _row_to_preferences(row)

        return run_db_operation(_exec)

    def save_push_subscription(
        self,
        employee_id: UUID,
        endpoint: str,
        p256dh_key: str,
        auth_key: str,
    ) -> PushSubscriptionRecord:
        def _exec() -> PushSubscriptionRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO push_subscriptions (employee_id, endpoint, p256dh_key, auth_key)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (endpoint) DO UPDATE
                    SET
                        employee_id = EXCLUDED.employee_id,
                        p256dh_key = EXCLUDED.p256dh_key,
                        auth_key = EXCLUDED.auth_key
                    RETURNING id, employee_id, endpoint, p256dh_key, auth_key, created_at
                    """,
                    (employee_id, endpoint, p256dh_key, auth_key),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to save push subscription.")
                return _row_to_push_subscription(row)

        return run_db_operation(_exec)

    def list_push_subscriptions(
        self,
        employee_id: UUID,
    ) -> list[PushSubscriptionRecord]:
        def _exec() -> list[PushSubscriptionRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, employee_id, endpoint, p256dh_key, auth_key, created_at
                    FROM push_subscriptions
                    WHERE employee_id = %s
                    ORDER BY created_at DESC
                    """,
                    (employee_id,),
                )
                return [_row_to_push_subscription(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def delete_push_subscription_by_endpoint(
        self,
        endpoint: str,
        *,
        employee_id: UUID | None = None,
    ) -> bool:
        def _exec() -> bool:
            with self._conn.cursor() as cur:
                if employee_id is not None:
                    cur.execute(
                        """
                        DELETE FROM push_subscriptions
                        WHERE endpoint = %s AND employee_id = %s
                        """,
                        (endpoint, employee_id),
                    )
                else:
                    cur.execute(
                        "DELETE FROM push_subscriptions WHERE endpoint = %s",
                        (endpoint,),
                    )
                return cur.rowcount > 0

        return run_db_operation(_exec)

    def delete_push_subscriptions_for_employee(self, employee_id: UUID) -> int:
        def _exec() -> int:
            with self._conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM push_subscriptions WHERE employee_id = %s",
                    (employee_id,),
                )
                return cur.rowcount

        return run_db_operation(_exec)

    def has_active_published_shift_on_date(
        self,
        employee_id: UUID,
        local_date: date,
    ) -> bool:
        """Return True if employee has >= 1 active non-sick published shift on `local_date`.

        Used by `NotificationService` to evaluate `quiet_on_days_off` (`FR-027`).
        """

        def _exec() -> bool:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT 1
                    FROM shifts s
                    JOIN schedules sc ON sc.id = s.schedule_id
                    WHERE s.employee_id = %s
                      AND s.local_date = %s
                      AND s.is_sick_reported = FALSE
                      AND sc.status = 'UDGIVET'
                    LIMIT 1
                    """,
                    (employee_id, local_date),
                )
                return cur.fetchone() is not None

        return run_db_operation(_exec)
