"""Pydantic v2 DTOs for contextual shift chat, group chat & 1-to-1 chat (T088, US-14, US-16).

Layer 1 (presentation) ONLY: matches `specs/001-bodyshift-mvp/contracts/openapi.yaml` verbatim.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from bodyshift.presentation.schemas.employees import EmployeeColleagueSummary
from bodyshift.presentation.schemas.schedules import ShiftOpenStatusEnum


class ChatThreadCreateTypeEnum(StrEnum):
    """Allowed thread types when creating/opening a chat thread via `POST /chat/threads`."""

    SHIFT = "SHIFT"
    DIRECT_1_TO_1 = "DIRECT_1_TO_1"


class ChatThreadTypeEnum(StrEnum):
    """All persisted chat thread types in BodyShift."""

    SHIFT = "SHIFT"
    STORE_GROUP = "STORE_GROUP"
    DIRECT_1_TO_1 = "DIRECT_1_TO_1"


class ChatMessageKindEnum(StrEnum):
    """Message discriminator for contextual shift chat and system events."""

    TEXT = "TEXT"
    SHIFT_TAKEOVER_REQUEST = "SHIFT_TAKEOVER_REQUEST"
    SYSTEM_EVENT = "SYSTEM_EVENT"


class ChatThreadCreate(BaseModel):
    """Request payload for `POST /api/v1/chat/threads`."""

    model_config = ConfigDict(extra="forbid")

    thread_type: ChatThreadCreateTypeEnum
    shift_id: UUID | None = None
    other_employee_id: UUID | None = None


class ChatShiftContext(BaseModel):
    """Embedded shift header context automatically pinned to `SHIFT` chat threads."""

    shift_id: UUID
    local_date: date
    starts_at: datetime
    ends_at: datetime
    shift_type_name_da: str
    color_hex: str
    open_status: ShiftOpenStatusEnum


class ChatMessageRead(BaseModel):
    """Response DTO for a persisted chat message."""

    id: UUID
    thread_id: UUID
    sender_id: UUID
    sender_name: str
    body: str
    message_kind: ChatMessageKindEnum
    created_at: datetime


class ChatReadReceipt(BaseModel):
    """Per-member last-read watermark for chat read receipts (US-16, T155)."""

    employee_id: UUID
    employee_name: str
    last_read_at: datetime


class ChatThreadRead(BaseModel):
    """Response DTO representing an accessible chat thread."""

    id: UUID
    thread_type: ChatThreadTypeEnum
    title: str | None = None
    shift_context: ChatShiftContext | None = None
    members: list[EmployeeColleagueSummary] = Field(default_factory=list)
    created_at: datetime
    last_message: ChatMessageRead | None = None
    read_receipts: list[ChatReadReceipt] = Field(default_factory=list)


class ChatMessageCreate(BaseModel):
    """Request payload for `POST /api/v1/chat/threads/{thread_id}/messages`."""

    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=2000)

    @field_validator("body")
    @classmethod
    def _validate_non_blank_body(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Beskeden må ikke være tom.")
        if len(cleaned) > 2000:
            raise ValueError("Beskeden må højst indeholde 2000 tegn.")
        return cleaned
