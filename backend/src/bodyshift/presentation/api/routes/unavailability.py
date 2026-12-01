"""Unavailability & vacation wish REST routes (`/api/v1/unavailability`, T036, US-03).

Layer 1 (presentation) ONLY: delegates deadline enforcement and persistence to PlanningService.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Response, status

from bodyshift.business.models import AuthenticatedUser, UnavailabilityItem
from bodyshift.business.services.planning_service import _UNSET, PlanningService
from bodyshift.presentation.deps import get_planning_service, require_active_password
from bodyshift.presentation.schemas.common import ErrorResponse
from bodyshift.presentation.schemas.planning import (
    UnavailabilityCreate,
    UnavailabilityRead,
    UnavailabilityStatusEnum,
    UnavailabilityTypeEnum,
    UnavailabilityUpdate,
)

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
