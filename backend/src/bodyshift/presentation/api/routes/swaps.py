"""Shift swap & open-shift claim REST routes (`/api/v1/swap-requests`, T070, T074, US-10, US-11).

Layer 1 (presentation) ONLY: delegates pre-validation, colleague response, expiry,
cancellation, and one-click manager approval/rejection to SwapService.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, status

from bodyshift.business.models import (
    AuthenticatedUser,
    OverrideRequestData,
    SwapRequestItem,
)
from bodyshift.business.services.swap_service import SwapService
from bodyshift.presentation.deps import (
    get_swap_service,
    require_active_password,
    require_manager,
)
from bodyshift.presentation.schemas.common import (
    ComplianceConflictError,
    ComplianceWarning,
    ErrorResponse,
    RuleCodeEnum,
    SeverityEnum,
)
from bodyshift.presentation.schemas.swaps import (
    ColleagueResponseRequest,
    SwapDecisionRequest,
    SwapRequestCreate,
    SwapRequestRead,
    SwapRequestStatusEnum,
    SwapRequestTypeEnum,
)

router = APIRouter(prefix="/swap-requests", tags=["swap-requests"])


def to_swap_dto(item: SwapRequestItem) -> SwapRequestRead:
    """Serialize domain `SwapRequestItem` into OpenAPI `SwapRequestRead` DTO."""
    return SwapRequestRead(
        id=item.id,
        request_type=SwapRequestTypeEnum(item.request_type),
        source_shift_id=item.source_shift_id,
        counter_shift_id=item.counter_shift_id,
        requester_id=item.requester_id,
        target_employee_id=item.target_employee_id,
        status=SwapRequestStatusEnum(item.status),
        note=item.note,
        expires_at=item.expires_at,
        compliance_warnings=[
            ComplianceWarning(
                rule_code=RuleCodeEnum(w.rule_code),
                severity=SeverityEnum(w.severity),
                employee_id=w.employee_id,
                local_date=w.local_date,
                message_da=w.message_da,
                can_override=w.can_override,
            )
            for w in item.compliance_warnings
        ],
        colleague_responded_at=item.colleague_responded_at,
        reviewed_by=item.reviewed_by,
        reviewed_at=item.reviewed_at,
        created_at=item.created_at,
    )


@router.get(
    "",
    response_model=list[SwapRequestRead],
    summary=(
        "List swap/claim requests with live status (own incoming/outgoing for employee; "
        "all store requests with compliance check for Butikschef, US-10, US-11)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def list_swap_requests(
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: SwapService = Depends(get_swap_service),
) -> list[SwapRequestRead]:
    return [to_swap_dto(item) for item in service.list_swap_requests(current_user)]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=SwapRequestRead,
    summary=(
        "Initiate pre-validated 1-to-1 swap, handover, or open/sick shift claim "
        "(US-10, US-13, US-14)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (not shift owner)"},
        404: {"model": ErrorResponse, "description": "Shift or colleague not found"},
        409: {
            "model": ComplianceConflictError,
            "description": "Candidate violates labour law or competency requirements",
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def create_swap_request(
    payload: SwapRequestCreate,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: SwapService = Depends(get_swap_service),
) -> SwapRequestRead:
    created = service.create_swap_request(
        current_user,
        request_type=payload.request_type.value,
        source_shift_id=payload.source_shift_id,
        counter_shift_id=payload.counter_shift_id,
        target_employee_id=payload.target_employee_id,
        note=payload.note,
    )
    return to_swap_dto(created)


@router.post(
    "/{swap_id}/colleague-response",
    response_model=SwapRequestRead,
    summary=(
        "Target colleague accepts or declines a pending swap/handover "
        "(transitions to AFVENTER_CHEF or AFVIST_KOLLEGA, US-10)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (not target colleague)"},
        404: {"model": ErrorResponse, "description": "Swap request not found"},
        409: {
            "model": ErrorResponse,
            "description": "Swap request expired, already decided, or no longer compliant",
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def respond_as_colleague(
    swap_id: UUID,
    payload: ColleagueResponseRequest,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: SwapService = Depends(get_swap_service),
) -> SwapRequestRead:
    updated = service.respond_as_colleague(
        current_user,
        swap_id,
        decision=payload.decision.value,
    )
    return to_swap_dto(updated)


@router.post(
    "/{swap_id}/cancel",
    response_model=SwapRequestRead,
    summary=(
        "Requester cancels own pending swap/claim request before manager approval "
        "(transitions to ANNULLERET, US-10)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (not requester)"},
        404: {"model": ErrorResponse, "description": "Swap request not found"},
        409: {"model": ErrorResponse, "description": "Swap request is already finalised"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def cancel_swap_request(
    swap_id: UUID,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: SwapService = Depends(get_swap_service),
) -> SwapRequestRead:
    updated = service.cancel_swap_request(current_user, swap_id)
    return to_swap_dto(updated)


@router.post(
    "/{swap_id}/manager-decision",
    response_model=SwapRequestRead,
    summary=(
        "One-click Butikschef approval or rejection; atomically updates SSOT schedule, "
        ".ics feeds, competing bids & notifications (US-11)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (Butikschef only)"},
        404: {"model": ErrorResponse, "description": "Swap request not found"},
        409: {
            "model": ComplianceConflictError,
            "description": (
                "Compliance violation requires override justification or request expired"
            ),
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def manager_decision(
    swap_id: UUID,
    payload: SwapDecisionRequest,
    current_user: AuthenticatedUser = Depends(require_manager),
    service: SwapService = Depends(get_swap_service),
) -> SwapRequestRead:
    override_data = (
        OverrideRequestData(
            override_confirmed=payload.override.override_confirmed,
            justification=payload.override.justification,
        )
        if payload.override is not None
        else None
    )
    updated = service.decide_swap(
        current_user,
        swap_id,
        decision=payload.decision.value,
        override=override_data,
    )
    return to_swap_dto(updated)
