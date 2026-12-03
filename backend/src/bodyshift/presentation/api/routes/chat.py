"""Contextual shift chat, group chat & 1-to-1 chat REST routes (`/api/v1/chat`, T090, US-14).

Layer 1 (presentation) ONLY: delegates thread access control, read-only archive locking,
WebSocket message fan-out, and pre-validated shift takeover to `ChatService`.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, status

from bodyshift.business.models import (
    AuthenticatedUser,
    ChatMessageItem,
    ChatThreadItem,
)
from bodyshift.business.services.chat_service import ChatService
from bodyshift.presentation.api.routes.swaps import to_swap_dto
from bodyshift.presentation.deps import (
    get_chat_service,
    require_active_password,
)
from bodyshift.presentation.schemas.chat import (
    ChatMessageCreate,
    ChatMessageKindEnum,
    ChatMessageRead,
    ChatReadReceipt,
    ChatShiftContext,
    ChatThreadCreate,
    ChatThreadRead,
    ChatThreadTypeEnum,
)
from bodyshift.presentation.schemas.common import (
    CompetencyEnum,
    ComplianceConflictError,
    ErrorResponse,
    RoleEnum,
)
from bodyshift.presentation.schemas.employees import EmployeeColleagueSummary
from bodyshift.presentation.schemas.schedules import ShiftOpenStatusEnum
from bodyshift.presentation.schemas.swaps import SwapRequestRead

router = APIRouter(prefix="/chat", tags=["chat"])


def _to_thread_dto(item: ChatThreadItem) -> ChatThreadRead:
    shift_ctx = (
        ChatShiftContext(
            shift_id=item.shift_context.shift_id,
            local_date=item.shift_context.local_date,
            starts_at=item.shift_context.starts_at,
            ends_at=item.shift_context.ends_at,
            shift_type_name_da=item.shift_context.shift_type_name_da,
            color_hex=item.shift_context.color_hex,
            open_status=ShiftOpenStatusEnum(item.shift_context.open_status),
        )
        if item.shift_context is not None
        else None
    )
    return ChatThreadRead(
        id=item.id,
        thread_type=ChatThreadTypeEnum(item.thread_type),
        title=item.title,
        shift_context=shift_ctx,
        members=[
            EmployeeColleagueSummary(
                id=member.id,
                full_name=member.full_name,
                role=RoleEnum(member.role),
                competencies=[CompetencyEnum(c) for c in member.competencies],
                is_active=member.is_active,
            )
            for member in item.members
        ],
        created_at=item.created_at,
        last_message=(
            _to_message_dto(item.last_message)
            if item.last_message is not None
            else None
        ),
        read_receipts=[
            ChatReadReceipt(
                employee_id=receipt.employee_id,
                employee_name=receipt.employee_name,
                last_read_at=receipt.last_read_at,
            )
            for receipt in item.read_receipts
        ],
    )


def _to_message_dto(item: ChatMessageItem) -> ChatMessageRead:
    return ChatMessageRead(
        id=item.id,
        thread_id=item.thread_id,
        sender_id=item.sender_id,
        sender_name=item.sender_name,
        body=item.body,
        message_kind=ChatMessageKindEnum(item.message_kind),
        created_at=item.created_at,
    )


@router.get(
    "/threads",
    response_model=list[ChatThreadRead],
    summary=(
        "List store group chat, user's 1-to-1 threads, and active contextual shift threads "
        "(US-14, US-16)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def list_chat_threads(
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: ChatService = Depends(get_chat_service),
) -> list[ChatThreadRead]:
    return [_to_thread_dto(item) for item in service.list_threads(current_user)]


@router.post(
    "/threads",
    response_model=ChatThreadRead,
    summary="Open or get contextual shift thread or 1-to-1 colleague thread (US-14, US-16)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden"},
        404: {"model": ErrorResponse, "description": "Shift or employee not found"},
        409: {"model": ErrorResponse, "description": "Shift not published or employee inactive"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def open_or_create_chat_thread(
    payload: ChatThreadCreate,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: ChatService = Depends(get_chat_service),
) -> ChatThreadRead:
    thread = service.open_or_create_thread(
        current_user,
        thread_type=payload.thread_type.value,
        shift_id=payload.shift_id,
        other_employee_id=payload.other_employee_id,
    )
    return _to_thread_dto(thread)


@router.get(
    "/threads/{thread_id}/messages",
    response_model=list[ChatMessageRead],
    summary=(
        "Load message history with automatic shift date/time/role header for SHIFT threads "
        "(US-14, US-16)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden"},
        404: {"model": ErrorResponse, "description": "Thread not found"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def list_thread_messages(
    thread_id: UUID,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: ChatService = Depends(get_chat_service),
) -> list[ChatMessageRead]:
    return [_to_message_dto(msg) for msg in service.list_messages(current_user, thread_id)]


@router.post(
    "/threads/{thread_id}/messages",
    status_code=status.HTTP_201_CREATED,
    response_model=ChatMessageRead,
    summary=(
        "Send message in shift, group, or 1-to-1 thread and broadcast via WebSocket + Web Push "
        "(US-14, US-16)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden"},
        404: {"model": ErrorResponse, "description": "Thread not found"},
        409: {
            "model": ErrorResponse,
            "description": (
                "Shift has already ended; contextual shift thread is read-only archive (FR-024)"
            ),
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def send_thread_message(
    thread_id: UUID,
    payload: ChatMessageCreate,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: ChatService = Depends(get_chat_service),
) -> ChatMessageRead:
    created = service.send_message(
        current_user,
        thread_id,
        body=payload.body,
    )
    return _to_message_dto(created)


@router.post(
    "/threads/{thread_id}/takeover",
    status_code=status.HTTP_201_CREATED,
    response_model=SwapRequestRead,
    summary=(
        "Trigger 'Overtag' directly inside an open-shift contextual chat thread into "
        "manager approval workflow (US-14)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden"},
        404: {"model": ErrorResponse, "description": "Thread or shift not found"},
        409: {
            "model": ComplianceConflictError,
            "description": (
                "Caller not eligible due to labour law or competency rules, or shift is not open"
            ),
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def takeover_shift_from_thread(
    thread_id: UUID,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: ChatService = Depends(get_chat_service),
) -> SwapRequestRead:
    created = service.takeover_from_shift_thread(current_user, thread_id)
    return to_swap_dto(created)
