"""Acute sickness REST routes (`/api/v1/sick-reports`, T080, US-12, FR-022).

Layer 1 (presentation) ONLY: delegates sick-report listing, multi-shift acute
submission, direct Butikschef registration, and 15-minute-window review/reversal
to `SickLeaveService`.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, status

from bodyshift.business.models import AuthenticatedUser, SickReportItem
from bodyshift.business.services.sick_leave_service import SickLeaveService
from bodyshift.presentation.api.routes.schedules import to_shift_dto
from bodyshift.presentation.deps import (
    get_sick_leave_service,
    require_active_password,
    require_manager,
)
from bodyshift.presentation.schemas.common import ErrorResponse
from bodyshift.presentation.schemas.sick_reports import (
    SickReportCreate,
    SickReportRead,
    SickReportReviewRequest,
    SickReportStatusEnum,
    SickShiftReleaseResponse,
)

router = APIRouter(prefix="/sick-reports", tags=["sick-reports"])


def to_sick_report_dto(item: SickReportItem) -> SickReportRead:
    """Serialize domain `SickReportItem` into OpenAPI `SickReportRead` DTO."""
    return SickReportRead(
        id=item.id,
        shift_id=item.shift_id,
        employee_id=item.employee_id,
        employee_name=item.employee_name,
        status=SickReportStatusEnum(item.status),
        note=item.note,
        reviewed_by=item.reviewed_by,
        reviewed_at=item.reviewed_at,
        released_as_open_at=item.released_as_open_at,
        released_by=item.released_by,
        reported_at=item.reported_at,
        eligible_colleagues_notified=item.eligible_colleagues_notified,
    )


@router.get(
    "",
    response_model=list[SickReportRead],
    summary=(
        "List sick reports (own reports for Butiksmedarbejder; all store reports "
        "for Butikschef; health notes never exposed to other colleagues, US-12)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def list_sick_reports(
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: SickLeaveService = Depends(get_sick_leave_service),
) -> list[SickReportRead]:
    return [to_sick_report_dto(item) for item in service.list_sick_reports(current_user)]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=list[SickReportRead],
    summary=(
        "Submit acute sick report for one or more upcoming/in-progress shifts "
        "(AFVENTER_CHEF for employee; immediate GODKENDT when registered by "
        "Butikschef, US-12, FR-022)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (not shift owner)"},
        404: {"model": ErrorResponse, "description": "Shift or employee not found"},
        409: {
            "model": ErrorResponse,
            "description": "Shift already has an active sick report or has already ended",
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def create_sick_report(
    payload: SickReportCreate,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: SickLeaveService = Depends(get_sick_leave_service),
) -> list[SickReportRead]:
    created = service.report_acute_sickness(
        current_user,
        shift_ids=payload.shift_ids,
        employee_id=payload.employee_id,
        note=payload.note,
    )
    return [to_sick_report_dto(item) for item in created]


@router.post(
    "/{sick_report_id}/review",
    response_model=SickReportRead,
    summary=(
        "Approve or reject employee sick report (sets/clears is_sick_reported; "
        "reversible within 15-minute grace window unless already claimed, "
        "Butikschef only, US-12, FR-022)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (Butikschef only)"},
        404: {"model": ErrorResponse, "description": "Sick report not found"},
        409: {
            "model": ErrorResponse,
            "description": (
                "15-minute reversal grace window has expired or shift has already "
                "been taken over by a colleague"
            ),
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def review_sick_report(
    sick_report_id: UUID,
    payload: SickReportReviewRequest,
    current_user: AuthenticatedUser = Depends(require_manager),
    service: SickLeaveService = Depends(get_sick_leave_service),
) -> SickReportRead:
    updated = service.review_sick_report(
        current_user,
        sick_report_id,
        decision=payload.decision.value,
    )
    return to_sick_report_dto(updated)


@router.post(
    "/{sick_report_id}/release-shift",
    response_model=SickShiftReleaseResponse,
    summary=(
        "One-click release of sick shift as 'Ledig grundet Sygdom' notifying only "
        "free, qualified, rule-compliant staff (Butikschef only, US-13)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (Butikschef only)"},
        404: {"model": ErrorResponse, "description": "Sick report or shift not found"},
        409: {
            "model": ErrorResponse,
            "description": (
                "Sick report is not approved (AFVENTER_CHEF or AFVIST) or shift is "
                "already released (FR-023)"
            ),
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def release_sick_shift(
    sick_report_id: UUID,
    current_user: AuthenticatedUser = Depends(require_manager),
    service: SickLeaveService = Depends(get_sick_leave_service),
) -> SickShiftReleaseResponse:
    result = service.release_sick_shift(current_user, sick_report_id)
    return SickShiftReleaseResponse(
        sick_report=to_sick_report_dto(result.sick_report),
        shift=to_shift_dto(result.shift),
        notified_employee_ids=list(result.notified_employee_ids),
    )
