"""Unavailability & vacation wish REST routes (`/api/v1/unavailability`, T036, US-03).

Layer 1 (presentation) ONLY: delegates deadline enforcement and persistence to PlanningService.
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from bodyshift.business.models import AuthenticatedUser, UnavailabilityItem
from bodyshift.business.services.planning_service import _UNSET, PlanningService
from bodyshift.presentation.api.routes.sick_reports import to_sick_report_dto
from bodyshift.presentation.deps import (
    get_planning_service,
    require_active_password,
    require_manager,
)
from bodyshift.presentation.schemas.common import ErrorResponse
from bodyshift.presentation.schemas.planning import (
    UnavailabilityCreate,
    UnavailabilityRead,
    UnavailabilityReviewRequest,
    UnavailabilityStatusEnum,
    UnavailabilityTypeEnum,
    UnavailabilityUpdate,
)
from bodyshift.presentation.schemas.schedules import VacationConflictError
from bodyshift.presentation.schemas.sick_reports import TeamAbsenceCalendarResponse

router = APIRouter(prefix="/unavailability", tags=["unavailability"])


def _to_unavailability_dto(item: UnavailabilityItem) -> UnavailabilityRead:
    return UnavailabilityRead(
        id=item.id,
        employee_id=item.employee_id,
        employee_name=item.employee_name,
        planning_period_id=item.planning_period_id,
        record_type=UnavailabilityTypeEnum(item.record_type),
        starts_at=item.starts_at,
        ends_at=item.ends_at,
        status=UnavailabilityStatusEnum(item.status),
        note=item.note,
        recorded_by=item.recorded_by,
        reviewed_by=item.reviewed_by,
        reviewed_at=item.reviewed_at,
        created_at=item.created_at,
    )


@router.get(
    "",
    response_model=list[UnavailabilityRead],
    summary=(
        "List unavailability/vacation records "
        "(own records for employee; all records for Butikschef, US-03)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def list_unavailability(
    planning_period_id: UUID | None = None,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: PlanningService = Depends(get_planning_service),
) -> list[UnavailabilityRead]:
    items = service.list_unavailability(
        current_user,
        planning_period_id=planning_period_id,
    )
    return [_to_unavailability_dto(item) for item in items]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=UnavailabilityRead,
    summary=(
        "Submit unavailability or vacation wish "
        "(locked for employees past deadline; allowed for Butikschef, US-03)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {
            "model": ErrorResponse,
            "description": "Deadline passed for employee self-service",
        },
        404: {"model": ErrorResponse, "description": "Period or employee not found"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def create_unavailability(
    payload: UnavailabilityCreate,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: PlanningService = Depends(get_planning_service),
) -> UnavailabilityRead:
    created = service.create_unavailability(
        current_user,
        employee_id=payload.employee_id,
        planning_period_id=payload.planning_period_id,
        record_type=payload.record_type.value,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        note=payload.note,
    )
    return _to_unavailability_dto(created)


@router.get(
    "/calendar",
    response_model=TeamAbsenceCalendarResponse,
    summary=(
        "Consolidated team absence calendar combining vacation wishes, approved leave, "
        "sick reports, and keyholder overlap flags (Butikschef only, US-09 — Wave 2)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (Butikschef only)"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def get_team_absence_calendar(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_manager),
    service: PlanningService = Depends(get_planning_service),
) -> TeamAbsenceCalendarResponse:
    calendar = service.get_team_absence_calendar(
        current_user,
        start_date=start_date,
        end_date=end_date,
    )
    return TeamAbsenceCalendarResponse(
        unavailability_records=[
            _to_unavailability_dto(item) for item in calendar.unavailability_records
        ],
        sick_reports=[to_sick_report_dto(sr) for sr in calendar.sick_reports],
        keyholder_overlap_dates=list(calendar.keyholder_overlap_dates),
    )


@router.patch(
    "/{record_id}",
    response_model=UnavailabilityRead,
    summary=(
        "Edit unavailability or vacation wish prior to planning period deadline "
        "(or anytime as Butikschef, US-03, FR-008)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden or deadline passed"},
        404: {"model": ErrorResponse, "description": "Record not found"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def update_unavailability(
    record_id: UUID,
    payload: UnavailabilityUpdate,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: PlanningService = Depends(get_planning_service),
) -> UnavailabilityRead:
    note_arg = payload.note if "note" in payload.model_fields_set else _UNSET
    updated = service.update_unavailability(
        current_user,
        record_id,
        record_type=payload.record_type.value if payload.record_type is not None else None,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        note=note_arg,
    )
    return _to_unavailability_dto(updated)


@router.delete(
    "/{record_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary=(
        "Withdraw unavailability or vacation wish prior to planning period deadline "
        "(or anytime as Butikschef, US-03, FR-008)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden or deadline passed"},
        404: {"model": ErrorResponse, "description": "Record not found"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def delete_unavailability(
    record_id: UUID,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: PlanningService = Depends(get_planning_service),
) -> Response:
    service.delete_unavailability(current_user, record_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{record_id}/review",
    response_model=UnavailabilityRead,
    summary=(
        "Approve or reject vacation wish or unavailability registration and lock approved dates "
        "in planner (Butikschef only, US-03 / US-09)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (Butikschef only)"},
        404: {"model": ErrorResponse, "description": "Vacation wish not found"},
        409: {
            "model": VacationConflictError,
            "description": (
                "Vacation overlaps existing draft or published shifts; resend with "
                "confirm_unassign_conflicting_shifts=true to unassign them (FR-017)"
            ),
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def review_vacation_wish(
    record_id: UUID,
    payload: UnavailabilityReviewRequest,
    current_user: AuthenticatedUser = Depends(require_manager),
    service: PlanningService = Depends(get_planning_service),
) -> UnavailabilityRead:
    reviewed = service.review_vacation_wish(
        current_user,
        record_id,
        decision=payload.decision.value,
        note=payload.note,
        confirm_unassign_conflicting_shifts=payload.confirm_unassign_conflicting_shifts,
    )
    return _to_unavailability_dto(reviewed)
