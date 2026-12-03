"""Notifications, quiet-mode preferences & W3C Web Push routes (`/api/v1/notifications`, T102).

Layer 1 (presentation) ONLY: delegates notification queries, ownership checks,
quiet-mode preferences, VAPID public key lookup, and push subscription storage to
`NotificationService`.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from bodyshift.business.models import (
    AuthenticatedUser,
    NotificationItem,
    NotificationPreferences,
)
from bodyshift.business.services.notification_service import NotificationService
from bodyshift.presentation.deps import (
    get_notification_service,
    require_active_password,
)
from bodyshift.presentation.schemas.common import ErrorResponse
from bodyshift.presentation.schemas.notifications import (
    NotificationCategoryEnum,
    NotificationListResponse,
    NotificationMarkAllReadResponse,
    NotificationPreferencesRead,
    NotificationPreferencesUpdate,
    NotificationRead,
    PushSubscriptionCreate,
    TestPushResponse,
    VapidPublicKeyResponse,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])


def _to_notification_dto(item: NotificationItem) -> NotificationRead:
    return NotificationRead(
        id=item.id,
        category=NotificationCategoryEnum(item.category),
        title_da=item.title_da,
        body_da=item.body_da,
        link_path=item.link_path,
        is_read=item.is_read,
        created_at=item.created_at,
    )


def _to_preferences_dto(prefs: NotificationPreferences) -> NotificationPreferencesRead:
    return NotificationPreferencesRead(
        mute_group_chat=prefs.mute_group_chat,
        quiet_on_days_off=prefs.quiet_on_days_off,
        receive_critical_shift_alerts=prefs.receive_critical_shift_alerts,
        web_push_enabled=prefs.web_push_enabled,
    )


@router.get(
    "",
    response_model=NotificationListResponse,
    summary="List caller's in-app notifications and unread count",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def list_notifications(
    limit: int = Query(default=50, ge=1, le=200),
    unread_only: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: NotificationService = Depends(get_notification_service),
) -> NotificationListResponse:
    items, unread_count = service.list_for_employee(
        current_user.id,
        limit=limit,
        unread_only=unread_only,
    )
    return NotificationListResponse(
        unread_count=unread_count,
        items=[_to_notification_dto(item) for item in items],
    )


@router.get(
    "/preferences",
    response_model=NotificationPreferencesRead,
    summary="Read caller's quiet-mode and group-chat notification settings (US-16)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def get_notification_preferences(
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: NotificationService = Depends(get_notification_service),
) -> NotificationPreferencesRead:
    return _to_preferences_dto(service.get_preferences(current_user.id))


@router.put(
    "/preferences",
    response_model=NotificationPreferencesRead,
    summary=(
        "Update caller's notification preferences "
        "(mute group chat, quiet on days off, critical shift alerts, US-16)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def update_notification_preferences(
    payload: NotificationPreferencesUpdate,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: NotificationService = Depends(get_notification_service),
) -> NotificationPreferencesRead:
    updated = service.update_preferences(
        current_user.id,
        mute_group_chat=payload.mute_group_chat,
        quiet_on_days_off=payload.quiet_on_days_off,
        receive_critical_shift_alerts=payload.receive_critical_shift_alerts,
        web_push_enabled=payload.web_push_enabled,
    )
    return _to_preferences_dto(updated)


@router.get(
    "/vapid-public-key",
    response_model=VapidPublicKeyResponse,
    summary="Return server VAPID public key for browser PushManager.subscribe()",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def get_vapid_public_key(
    _current_user: AuthenticatedUser = Depends(require_active_password),
    service: NotificationService = Depends(get_notification_service),
) -> VapidPublicKeyResponse:
    return VapidPublicKeyResponse(vapid_public_key=service.get_vapid_public_key())


@router.post(
    "/push-subscriptions",
    status_code=status.HTTP_201_CREATED,
    response_model=PushSubscriptionCreate,
    summary="Register browser/PWA W3C Web Push subscription for OS pop-up alerts (US-16)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def register_push_subscription(
    payload: PushSubscriptionCreate,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: NotificationService = Depends(get_notification_service),
) -> PushSubscriptionCreate:
    saved = service.register_push_subscription(
        current_user.id,
        endpoint=payload.endpoint,
        p256dh_key=payload.p256dh_key,
        auth_key=payload.auth_key,
    )
    return PushSubscriptionCreate(
        endpoint=saved.endpoint,
        p256dh_key=saved.p256dh_key,
        auth_key=saved.auth_key,
    )


@router.delete(
    "/push-subscriptions",
    status_code=status.HTTP_204_NO_CONTENT,
    summary=(
        "Unbind current browser/PWA W3C Web Push endpoint "
        "(or all caller endpoints when omitted, US-16)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def delete_push_subscription(
    endpoint: str | None = Query(default=None, min_length=1),
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: NotificationService = Depends(get_notification_service),
) -> Response:
    service.unregister_push_subscription(
        current_user.id,
        endpoint=endpoint,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/test-push",
    response_model=TestPushResponse,
    summary="Send a diagnostic W3C Web Push test notification to caller's registered devices",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def send_test_push_notification(
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: NotificationService = Depends(get_notification_service),
) -> TestPushResponse:
    result = service.send_test_push(current_user.id)
    return TestPushResponse(
        delivered_count=result.delivered_count,
        failed_count=result.failed_count,
        removed_expired_count=result.removed_expired_count,
        web_push_enabled=result.web_push_enabled,
        subscription_count=result.subscription_count,
        detail_da=result.detail_da,
        errors_da=list(result.errors_da),
    )


@router.post(
    "/read-all",
    response_model=NotificationMarkAllReadResponse,
    summary="Mark all of caller's unread notifications as read",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def mark_all_notifications_read(
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: NotificationService = Depends(get_notification_service),
) -> NotificationMarkAllReadResponse:
    marked_count = service.mark_all_read(current_user.id)
    return NotificationMarkAllReadResponse(
        marked_read_count=marked_count,
        unread_count=0,
    )


@router.post(
    "/{notification_id}/read",
    response_model=NotificationRead,
    summary="Mark notification read",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden"},
        404: {"model": ErrorResponse, "description": "Notification not found"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def mark_notification_read(
    notification_id: UUID,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: NotificationService = Depends(get_notification_service),
) -> NotificationRead:
    updated = service.mark_read(notification_id, current_user.id)
    return _to_notification_dto(updated)
