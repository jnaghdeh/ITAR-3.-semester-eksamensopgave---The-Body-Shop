"""Notification service: in-app persistence, WebSocket emission & quiet-mode W3C Web Push (T100).

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Implements `FR-027` & `contracts/realtime-and-external-interfaces.md` Section 2:
- All notifications are always stored in PostgreSQL and emitted to the user's in-app
  notification centre over WebSocket (`notification.created`).
- W3C Web Push (`pywebpush` + RFC 8292 VAPID) is gated server-side by user preferences:
  1. `web_push_enabled == False` -> suppress all Web Push.
  2. `category == 'GROUP_CHAT'` and `mute_group_chat == True` -> suppress Web Push.
  3. `CRITICAL_SHIFT`, `SWAP_AND_SICK`, `ANNOUNCEMENT` -> delivered when
     `receive_critical_shift_alerts == True` (bypasses `quiet_on_days_off`).
  4. `GROUP_CHAT`, `DIRECT_CHAT`, `TIME_AND_PAYROLL` -> suppressed when
     `quiet_on_days_off == True` and the employee has zero active, non-sick published
     shifts on today's `Europe/Copenhagen` local date.
  5. Browser push endpoints returning HTTP `404` or `410` are automatically deleted from
     `push_subscriptions`.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pywebpush
from pywebpush import WebPushException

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
    PushSubscriptionItem,
    TestPushResult,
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
    PushSubscriptionRecord,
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

CRITICAL_PUSH_CATEGORIES = frozenset({"CRITICAL_SHIFT", "SWAP_AND_SICK", "ANNOUNCEMENT"})
NON_CRITICAL_PUSH_CATEGORIES = frozenset({"GROUP_CHAT", "DIRECT_CHAT", "TIME_AND_PAYROLL"})

RealtimeEventEmitter = Callable[[str, Sequence[UUID] | None, dict[str, Any]], None]
VapidCredentialsProvider = Callable[[], tuple[str, str, str]]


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


def _to_push_subscription(record: PushSubscriptionRecord) -> PushSubscriptionItem:
    return PushSubscriptionItem(
        id=record.id,
        employee_id=record.employee_id,
        endpoint=record.endpoint,
        p256dh_key=record.p256dh_key,
        auth_key=record.auth_key,
        created_at=record.created_at,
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


def _build_web_push_payload(item: NotificationItem) -> str:
    """Serialize push JSON matching `frontend/public/sw.js` and realtime contract."""
    return json.dumps(
        {
            "title": item.title_da,
            "body": item.body_da,
            "tag": f"bodyshift-{item.category.lower()}-{item.id}",
            "url": item.link_path or "/",
        },
        ensure_ascii=False,
    )


def _extract_webpush_status_code(exc: WebPushException) -> int | None:
    response = getattr(exc, "response", None)
    status_code = getattr(response, "status_code", None)
    return int(status_code) if isinstance(status_code, int) else None


def _extract_webpush_response_text(exc: WebPushException) -> str:
    response = getattr(exc, "response", None)
    text = getattr(response, "text", None)
    if isinstance(text, str) and text.strip():
        return text.strip()[:200]
    return ""


def _format_webpush_error_da(status_code: int | None, exc: Exception) -> str:
    """Format an actionable Danish error message for mobile/browser Web Push diagnostics."""
    if status_code in (404, 410):
        return (
            f"Et udløbet enhedsabonnement blev fjernet (HTTP {status_code}). "
            "Klik på 'Tilmeld denne enhed til push' for at tilmelde enheden igen."
        )
    if status_code in (401, 403):
        return (
            f"Push-tjenesten afviste VAPID-signaturen (HTTP {status_code}) – typisk fordi "
            "serverens push-nøgle er skiftet efter en nulstilling. Klik på "
            "'Tilmeld denne enhed til push' for at forny abonnementet."
        )
    if status_code == 400:
        detail = _extract_webpush_response_text(exc) if isinstance(exc, WebPushException) else ""
        suffix = f" ({detail})" if detail else ""
        return (
            f"Push-tjenesten afviste forespørgslen (HTTP 400){suffix}. "
            "Tjek at VAPID_SUBJECT er en gyldig mailto:-adresse, og prøv at tilmelde enheden igen."
        )
    if status_code is not None:
        return f"Push-tjenesten returnerede en fejl (HTTP {status_code}). Prøv igen om et øjeblik."
    return (
        "Kunne ikke kontakte browserens push-tjeneste (netværks- eller forbindelsesfejl). "
        "Tjek internetforbindelsen på serveren og prøv igen."
    )


class NotificationService:
    """Persists Danish in-app notifications, emits WS events, and dispatches quiet Web Push."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        event_emitter: RealtimeEventEmitter | None = None,
        vapid_credentials_provider: VapidCredentialsProvider | None = None,
        store_timezone: str = "Europe/Copenhagen",
    ) -> None:
        self._uow_factory = uow_factory
        self._event_emitter = event_emitter
        self._vapid_credentials_provider = vapid_credentials_provider
        self._tz = ZoneInfo(store_timezone)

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

    def should_deliver_web_push(
        self,
        *,
        category: str,
        preferences: NotificationPreferences,
        has_active_shift_today: bool,
    ) -> bool:
        """Evaluate server-side `FR-027` quiet-mode rules for W3C Web Push pop-ups."""
        if not preferences.web_push_enabled:
            return False
        if category == "GROUP_CHAT" and preferences.mute_group_chat:
            return False
        if category in CRITICAL_PUSH_CATEGORIES:
            # Critical shift updates are permanently locked ON (T158)
            return True
        if category in NON_CRITICAL_PUSH_CATEGORIES:
            return not (preferences.quiet_on_days_off and not has_active_shift_today)
        return False

    def _deliver_web_push(
        self,
        notifications: Sequence[NotificationItem],
        *,
        today_local: date | None = None,
    ) -> None:
        """Dispatch W3C Web Push for committed notifications after server-side quiet filtering."""
        if not notifications or self._vapid_credentials_provider is None:
            return

        ref_date = today_local or datetime.now(self._tz).date()
        recipient_ids = list(dict.fromkeys(item.recipient_id for item in notifications))

        prefs_by_emp: dict[UUID, NotificationPreferences] = {}
        subs_by_emp: dict[UUID, list[PushSubscriptionRecord]] = {}
        has_shift_by_emp: dict[UUID, bool] = {}

        try:
            with self._uow_factory() as uow:
                if not hasattr(uow.notifications, "list_push_subscriptions"):
                    return
                for emp_id in recipient_ids:
                    subs = uow.notifications.list_push_subscriptions(emp_id)
                    if not subs:
                        continue
                    subs_by_emp[emp_id] = subs
                    prefs_by_emp[emp_id] = _to_preferences(
                        uow.notifications.get_or_create_preferences(emp_id)
                    )
                    if hasattr(uow.notifications, "has_active_published_shift_on_date"):
                        has_shift_by_emp[emp_id] = (
                            uow.notifications.has_active_published_shift_on_date(emp_id, ref_date)
                        )
                    else:
                        has_shift_by_emp[emp_id] = True
        except Exception:
            logger.exception("Failed loading push subscriptions/preferences for Web Push dispatch")
            return

        if not subs_by_emp:
            return

        deliveries: list[tuple[NotificationItem, PushSubscriptionRecord]] = []
        for item in notifications:
            subs = subs_by_emp.get(item.recipient_id)
            if not subs:
                continue
            prefs = prefs_by_emp[item.recipient_id]
            has_shift = has_shift_by_emp.get(item.recipient_id, False)
            if not self.should_deliver_web_push(
                category=item.category,
                preferences=prefs,
                has_active_shift_today=has_shift,
            ):
                continue
            for sub in subs:
                deliveries.append((item, sub))

        if not deliveries:
            return

        try:
            _public_key, private_key, vapid_subject = self._vapid_credentials_provider()
        except Exception:
            logger.exception("Failed resolving VAPID credentials for Web Push dispatch")
            return

        expired_endpoints: list[tuple[str, UUID]] = []
        for item, sub in deliveries:
            payload = _build_web_push_payload(item)
            urgency = "high" if item.category in CRITICAL_PUSH_CATEGORIES else "normal"
            try:
                pywebpush.webpush(
                    subscription_info={
                        "endpoint": sub.endpoint,
                        "keys": {
                            "p256dh": sub.p256dh_key,
                            "auth": sub.auth_key,
                        },
                    },
                    data=payload,
                    vapid_private_key=private_key,
                    vapid_claims={"sub": vapid_subject},
                    headers={"Urgency": urgency},
                    ttl=3600,
                    timeout=10,
                )
            except WebPushException as exc:
                status_code = _extract_webpush_status_code(exc)
                if status_code in (404, 410):
                    expired_endpoints.append((sub.endpoint, sub.employee_id))
                else:
                    resp_text = _extract_webpush_response_text(exc)
                    logger.warning(
                        "Web Push delivery failed for endpoint (status=%s, body=%r): %s",
                        status_code,
                        resp_text,
                        exc,
                    )
            except Exception:
                logger.exception("Unexpected error during Web Push delivery")

        if expired_endpoints:
            try:
                with self._uow_factory() as uow:
                    for endpoint, emp_id in expired_endpoints:
                        uow.notifications.delete_push_subscription_by_endpoint(
                            endpoint,
                            employee_id=emp_id,
                        )
            except Exception:
                logger.exception("Failed cleaning up expired Web Push subscriptions")

    def dispatch_notifications(
        self,
        notifications: Sequence[NotificationItem],
        *,
        today_local: date | None = None,
    ) -> None:
        """Emit `notification.created` WS events and quiet-mode-filtered W3C Web Push."""
        for item in notifications:
            self.emit_realtime_event(
                "notification.created",
                [item.recipient_id],
                _serialize_notification_payload(item),
            )
        self._deliver_web_push(notifications, today_local=today_local)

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
        *,
        today_local: date | None = None,
    ) -> list[NotificationItem]:
        """Persist notifications in an ACID transaction and emit WS + Web Push on commit."""
        if not items:
            return []

        try:
            with self._uow_factory() as uow:
                created = self.persist_in_uow(uow, items)
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        self.dispatch_notifications(created, today_local=today_local)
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
        except (ForbiddenError, NotFoundError):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def mark_all_read(self, employee_id: UUID) -> int:
        """Mark all unread notifications for `employee_id` as read (T164)."""
        try:
            with self._uow_factory() as uow:
                return uow.notifications.mark_all_read(employee_id)
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def get_preferences(self, employee_id: UUID) -> NotificationPreferences:
        """Return (or lazily create) the employee's notification & quiet-mode preferences."""
        try:
            with self._uow_factory() as uow:
                row = uow.notifications.get_or_create_preferences(employee_id)
                prefs = _to_preferences(row)
                if not prefs.receive_critical_shift_alerts:
                    row = uow.notifications.update_preferences(
                        employee_id,
                        receive_critical_shift_alerts=True,
                    )
                    prefs = _to_preferences(row)
                return prefs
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
        """Update the employee's quiet-mode and Web Push notification preferences.

        `receive_critical_shift_alerts` is permanently locked ON (T158).
        """
        _ = receive_critical_shift_alerts
        try:
            with self._uow_factory() as uow:
                row = uow.notifications.update_preferences(
                    employee_id,
                    mute_group_chat=mute_group_chat,
                    quiet_on_days_off=quiet_on_days_off,
                    receive_critical_shift_alerts=True,
                    web_push_enabled=web_push_enabled,
                )
                return _to_preferences(row)
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Medarbejderen blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def get_vapid_public_key(self) -> str:
        """Return the active VAPID public key for browser `PushManager.subscribe()`."""
        if self._vapid_credentials_provider is None:
            raise BodyShiftError("VAPID-nøgler er ikke konfigureret på serveren.")
        public_key, _private_key, _subject = self._vapid_credentials_provider()
        return public_key

    def register_push_subscription(
        self,
        employee_id: UUID,
        *,
        endpoint: str,
        p256dh_key: str,
        auth_key: str,
    ) -> PushSubscriptionItem:
        """Validate and upsert a browser/PWA W3C Web Push subscription for `employee_id`."""
        clean_endpoint = endpoint.strip()
        clean_p256dh = p256dh_key.strip()
        clean_auth = auth_key.strip()
        if not clean_endpoint.startswith(("https://", "http://")):
            raise ValidationError("Push-endpoint skal være en gyldig HTTP(S)-adresse.")
        if not clean_p256dh or not clean_auth:
            raise ValidationError("Push-abonnementet mangler krypteringsnøgler (p256dh/auth).")

        try:
            with self._uow_factory() as uow:
                saved = uow.notifications.save_push_subscription(
                    employee_id,
                    clean_endpoint,
                    clean_p256dh,
                    clean_auth,
                )
                return _to_push_subscription(saved)
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Medarbejderen blev ikke fundet.") from exc
        except CheckViolationError as exc:
            raise ValidationError("Ugyldigt push-abonnement.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def unregister_push_subscription(
        self,
        employee_id: UUID,
        *,
        endpoint: str | None = None,
    ) -> int:
        """Unbind a browser/PWA push endpoint (or all caller endpoints when omitted, T174).

        When `endpoint` is supplied, removes the unique device endpoint regardless of which
        account previously owned it on that shared phone/browser so stale manager/colleague
        bindings are always cleared on logout or user switch. When `endpoint` is omitted,
        deletes only subscriptions belonging to `employee_id`.
        """
        clean_endpoint: str | None = None
        if endpoint is not None:
            clean_endpoint = endpoint.strip()
            if not clean_endpoint.startswith(("https://", "http://")):
                raise ValidationError("Push-endpoint skal være en gyldig HTTP(S)-adresse.")

        try:
            with self._uow_factory() as uow:
                if clean_endpoint is not None:
                    deleted = uow.notifications.delete_push_subscription_by_endpoint(
                        clean_endpoint,
                    )
                    return 1 if deleted else 0
                return uow.notifications.delete_push_subscriptions_for_employee(employee_id)
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def send_test_push(self, employee_id: UUID) -> TestPushResult:
        """Send an immediate diagnostic W3C Web Push to caller's registered devices (T170)."""
        if self._vapid_credentials_provider is None:
            raise BodyShiftError("VAPID-nøgler er ikke konfigureret på serveren.")

        try:
            with self._uow_factory() as uow:
                prefs = _to_preferences(uow.notifications.get_or_create_preferences(employee_id))
                subs = uow.notifications.list_push_subscriptions(employee_id)
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Medarbejderen blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        if not subs:
            return TestPushResult(
                delivered_count=0,
                failed_count=0,
                removed_expired_count=0,
                web_push_enabled=prefs.web_push_enabled,
                subscription_count=0,
                detail_da=(
                    "Ingen tilmeldte enheder fundet på din konto. "
                    "Klik på 'Tilmeld denne enhed til push' først."
                ),
                errors_da=(),
            )

        _public_key, private_key, vapid_subject = self._vapid_credentials_provider()
        payload = json.dumps(
            {
                "title": "Test-notifikation fra BodyShift",
                "body": "Enhedsnotifikationer (Web Push) virker på denne enhed.",
                "tag": "bodyshift-test-push",
                "url": "/indstillinger",
            },
            ensure_ascii=False,
        )

        delivered_count = 0
        failed_count = 0
        errors: list[str] = []
        expired_endpoints: list[str] = []

        for sub in subs:
            try:
                pywebpush.webpush(
                    subscription_info={
                        "endpoint": sub.endpoint,
                        "keys": {
                            "p256dh": sub.p256dh_key,
                            "auth": sub.auth_key,
                        },
                    },
                    data=payload,
                    vapid_private_key=private_key,
                    vapid_claims={"sub": vapid_subject},
                    headers={"Urgency": "high"},
                    ttl=300,
                    timeout=10,
                )
                delivered_count += 1
            except WebPushException as exc:
                failed_count += 1
                status_code = _extract_webpush_status_code(exc)
                resp_text = _extract_webpush_response_text(exc)
                logger.warning(
                    "Test Web Push failed for employee %s (status=%s, body=%r): %s",
                    employee_id,
                    status_code,
                    resp_text,
                    exc,
                )
                if status_code in (404, 410):
                    expired_endpoints.append(sub.endpoint)
                errors.append(_format_webpush_error_da(status_code, exc))
            except Exception as exc:
                failed_count += 1
                logger.exception(
                    "Unexpected error during test Web Push for employee %s",
                    employee_id,
                )
                errors.append(_format_webpush_error_da(None, exc))

        removed_expired_count = 0
        if expired_endpoints:
            try:
                with self._uow_factory() as uow:
                    for endpoint in expired_endpoints:
                        if uow.notifications.delete_push_subscription_by_endpoint(
                            endpoint,
                            employee_id=employee_id,
                        ):
                            removed_expired_count += 1
            except Exception:
                logger.exception("Failed cleaning up expired push subscriptions after test push")

        if delivered_count > 0 and failed_count == 0:
            if not prefs.web_push_enabled:
                detail_da = (
                    f"Test-notifikation sendt til {delivered_count} enhed(er). "
                    "Bemærk: 'Aktivér enhedsnotifikationer' er slået fra for almindelige beskeder."
                )
            else:
                detail_da = (
                    f"Test-notifikation sendt til {delivered_count} enhed(er). "
                    "Tjek din telefons eller browsers notifikationslinje."
                )
        elif delivered_count > 0:
            detail_da = (
                f"Test-notifikation sendt til {delivered_count} enhed(er), "
                f"men levering til {failed_count} enhed(er) fejlede."
            )
        else:
            detail_da = (
                f"Test-notifikation kunne ikke leveres ({failed_count} fejl). "
                "Se årsagen nedenfor og prøv at tilmelde enheden igen."
            )

        return TestPushResult(
            delivered_count=delivered_count,
            failed_count=failed_count,
            removed_expired_count=removed_expired_count,
            web_push_enabled=prefs.web_push_enabled,
            subscription_count=len(subs),
            detail_da=detail_da,
            errors_da=tuple(errors),
        )
