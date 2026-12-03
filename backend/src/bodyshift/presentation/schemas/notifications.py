"""Pydantic v2 DTOs for notifications, quiet-mode preferences & Web Push (T101, US-16).

Layer 1 (presentation) ONLY: matches `specs/001-bodyshift-mvp/contracts/openapi.yaml` verbatim.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class NotificationCategoryEnum(StrEnum):
    """Notification category discriminator for in-app alerts and quiet-mode filtering."""

    CRITICAL_SHIFT = "CRITICAL_SHIFT"
    SWAP_AND_SICK = "SWAP_AND_SICK"
    ANNOUNCEMENT = "ANNOUNCEMENT"
    GROUP_CHAT = "GROUP_CHAT"
    DIRECT_CHAT = "DIRECT_CHAT"
    TIME_AND_PAYROLL = "TIME_AND_PAYROLL"


class NotificationRead(BaseModel):
    """Single persisted Danish in-app notification DTO."""

    id: UUID
    category: NotificationCategoryEnum
    title_da: str
    body_da: str
    link_path: str | None = None
    is_read: bool
    created_at: datetime


class NotificationListResponse(BaseModel):
    """Paginated/recent in-app notifications paired with total unread count."""

    unread_count: int
    items: list[NotificationRead]


class NotificationMarkAllReadResponse(BaseModel):
    """Response payload for `POST /api/v1/notifications/read-all` (T164)."""

    marked_read_count: int
    unread_count: int


class NotificationPreferencesRead(BaseModel):
    """Employee's quiet-mode and Web Push notification preferences (`FR-027`)."""

    mute_group_chat: bool
    quiet_on_days_off: bool
    receive_critical_shift_alerts: bool
    web_push_enabled: bool


class NotificationPreferencesUpdate(BaseModel):
    """Partial update payload for `PUT /api/v1/notifications/preferences`."""

    model_config = ConfigDict(extra="forbid")

    mute_group_chat: bool | None = Field(
        default=None,
        json_schema_extra={"x-non-nullable": True},
    )
    quiet_on_days_off: bool | None = Field(
        default=None,
        json_schema_extra={"x-non-nullable": True},
    )
    receive_critical_shift_alerts: bool | None = Field(
        default=None,
        json_schema_extra={"x-non-nullable": True},
    )
    web_push_enabled: bool | None = Field(
        default=None,
        json_schema_extra={"x-non-nullable": True},
    )

    @model_validator(mode="after")
    def _reject_explicit_nulls(self) -> NotificationPreferencesUpdate:
        for field_name in (
            "mute_group_chat",
            "quiet_on_days_off",
            "receive_critical_shift_alerts",
            "web_push_enabled",
        ):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"Feltet '{field_name}' må ikke være null.")
        return self


class VapidPublicKeyResponse(BaseModel):
    """Active server VAPID public key for browser `PushManager.subscribe()`."""

    vapid_public_key: str


class PushSubscriptionCreate(BaseModel):
    """Request and 201 response DTO for `POST /api/v1/notifications/push-subscriptions`."""

    model_config = ConfigDict(extra="forbid")

    endpoint: str = Field(
        min_length=1,
        json_schema_extra={"format": "uri"},
    )
    p256dh_key: str = Field(min_length=1)
    auth_key: str = Field(min_length=1)

    @field_validator("endpoint")
    @classmethod
    def _validate_endpoint_uri(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.startswith(("https://", "http://")):
            raise ValueError("Push-endpoint skal være en gyldig HTTP(S)-adresse.")
        return cleaned

    @field_validator("p256dh_key", "auth_key")
    @classmethod
    def _validate_non_blank_key(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Krypteringsnøgle må ikke være tom.")
        return cleaned


class TestPushResponse(BaseModel):
    """Diagnostic result payload for `POST /api/v1/notifications/test-push` (T170)."""

    delivered_count: int
    failed_count: int
    removed_expired_count: int
    web_push_enabled: bool
    subscription_count: int
    detail_da: str
    errors_da: list[str]
