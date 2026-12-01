"""Core notification service: in-app persistence and real-time event emission hook.

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
W3C Web Push (VAPID) quiet-mode delivery extends this service in Wave 1B (T100).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any
from uuid import UUID

from bodyshift.business.exceptions import (
    BodyShiftError,
    DatabaseUnavailableError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from bodyshift.business.models import (
    NotificationInput,
    NotificationItem,
    NotificationPreferences,
)
from bodyshift.data.db import (
    CheckViolationError,
    DataError,
    DataUnavailableError,
    ForeignKeyViolationError,
)
from bodyshift.data.records import (
    NewNotificationRecord,
    NotificationPreferencesRecord,
    NotificationRecord,
)
from bodyshift.data.uow import UnitOfWork, UnitOfWorkFactory

logger = logging.getLogger(__name__)

VALID_NOTIFICATION_CATEGORIES = frozenset(
    {
        "CRITICAL_SHIFT",
        "SWAP_AND_SICK",
        "ANNOUNCEMENT",
        "GROUP_CHAT",
        "DIRECT_CHAT",
        "TIME_AND_PAYROLL",
    }
)

RealtimeEventEmitter = Callable[[str, Sequence[UUID] | None, dict[str, Any]], None]


def _to_notification_item(record: NotificationRecord) -> NotificationItem:
    return NotificationItem(
        id=record.id,
        recipient_id=record.recipient_id,
        category=record.category,
        title_da=record.title_da,
        body_da=record.body_da,
        link_path=record.link_path,
        is_read=record.is_read,
        created_at=record.created_at,
    )


def _to_preferences(record: NotificationPreferencesRecord) -> NotificationPreferences:
    return NotificationPreferences(
        employee_id=record.employee_id,
        mute_group_chat=record.mute_group_chat,
        quiet_on_days_off=record.quiet_on_days_off,
        receive_critical_shift_alerts=record.receive_critical_shift_alerts,
        web_push_enabled=record.web_push_enabled,
        updated_at=record.updated_at,
    )


def _serialize_notification_payload(item: NotificationItem) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "recipient_id": str(item.recipient_id),
        "category": item.category,
        "title_da": item.title_da,
        "body_da": item.body_da,
        "link_path": item.link_path,
        "is_read": item.is_read,
        "created_at": item.created_at.isoformat(),
    }


class NotificationService:
    """Persists Danish in-app notifications and dispatches real-time events via hook."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        event_emitter: RealtimeEventEmitter | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._event_emitter = event_emitter

    def emit_realtime_event(
        self,
        event: str,
        recipient_ids: Sequence[UUID] | None,
        data: dict[str, Any],
    ) -> None:
        """Invoke the injected real-time event hook safely (best-effort, post-commit)."""
        if self._event_emitter is None:
            return
        try:
            self._event_emitter(event, recipient_ids, data)
        except Exception:
            logger.exception("Failed to emit real-time event %s", event)

    def dispatch_notifications(self, notifications: Sequence[NotificationItem]) -> None:
        """Emit `notification.created` real-time events for already-committed notifications."""
        for item in notifications:
            self.emit_realtime_event(
                "notification.created",
                [item.recipient_id],
                _serialize_notification_payload(item),
            )

    def persist_in_uow(
        self,
        uow: UnitOfWork,
        items: Sequence[NotificationInput],
    ) -> list[NotificationItem]:
        """Persist notifications inside a caller-managed UnitOfWork transaction.

        Callers MUST invoke `dispatch_notifications(created)` only AFTER the
        surrounding UnitOfWork commits so clients never see uncommitted records.
        """
        if not items:
            return []

        records: list[NewNotificationRecord] = []
        for item in items:
            if item.category not in VALID_NOTIFICATION_CATEGORIES:
                raise ValidationError(f"Ukendt notifikationskategori: {item.category}")
            title = item.title_da.strip()
            body = item.body_da.strip()
            if not title or not body:
                raise ValidationError("Notifikation skal have både titel og tekst.")
            records.append(
                NewNotificationRecord(
                    recipient_id=item.recipient_id,
                    category=item.category,
                    title_da=title,
                    body_da=body,
                    link_path=item.link_path,
                )
            )

        try:
            created = uow.notifications.create_notifications(records)
            return [_to_notification_item(row) for row in created]
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Modtageren blev ikke fundet.") from exc
        except CheckViolationError as exc:
            raise ValidationError("Ugyldig notifikation.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def create_and_dispatch(
        self,
        items: Sequence[NotificationInput],
    ) -> list[NotificationItem]:
        """Persist notifications in an ACID transaction and emit real-time events on commit."""
        if not items:
            return []

        try:
            with self._uow_factory() as uow:
                created = self.persist_in_uow(uow, items)
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        self.dispatch_notifications(created)
        return created

    def list_for_employee(
        self,
        employee_id: UUID,
        *,
        limit: int = 50,
        unread_only: bool = False,
    ) -> tuple[list[NotificationItem], int]:
        """Return `(notifications, unread_count)` for the authenticated employee."""
        if limit <= 0 or limit > 200:
            raise ValidationError("Grænse for antal notifikationer skal være mellem 1 og 200.")

        try:
            with self._uow_factory() as uow:
                rows = uow.notifications.list_for_employee(
                    employee_id,
                    limit=limit,
                    unread_only=unread_only,
                )
                unread_count = uow.notifications.count_unread(employee_id)
                return [_to_notification_item(row) for row in rows], unread_count
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def mark_read(self, notification_id: UUID, employee_id: UUID) -> NotificationItem:
        """Mark a notification as read, separating 404 NotFound from 403 ownership denial."""
        try:
            with self._uow_factory() as uow:
                existing = uow.notifications.get_by_id(notification_id)
                if existing is None:
                    raise NotFoundError("Notifikationen blev ikke fundet.")
                if existing.recipient_id != employee_id:
                    raise ForbiddenError(
                        "Du har ikke adgang til en anden medarbejders notifikation.",
                        code="FORBIDDEN_OWNERSHIP",
                    )
                updated = uow.notifications.mark_read(notification_id, employee_id)
                if updated is None:
                    raise NotFoundError("Notifikationen blev ikke fundet.")
                return _to_notification_item(updated)
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def get_preferences(self, employee_id: UUID) -> NotificationPreferences:
        """Return (or lazily create) the employee's notification & quiet-mode preferences."""
        try:
            with self._uow_factory() as uow:
                row = uow.notifications.get_or_create_preferences(employee_id)
                return _to_preferences(row)
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Medarbejderen blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def update_preferences(
        self,
        employee_id: UUID,
        *,
        mute_group_chat: bool | None = None,
        quiet_on_days_off: bool | None = None,
        receive_critical_shift_alerts: bool | None = None,
        web_push_enabled: bool | None = None,
    ) -> NotificationPreferences:
        """Update the employee's quiet-mode and Web Push notification preferences."""
        try:
            with self._uow_factory() as uow:
                row = uow.notifications.update_preferences(
                    employee_id,
                    mute_group_chat=mute_group_chat,
                    quiet_on_days_off=quiet_on_days_off,
                    receive_critical_shift_alerts=receive_critical_shift_alerts,
                    web_push_enabled=web_push_enabled,
                )
                return _to_preferences(row)
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Medarbejderen blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc
