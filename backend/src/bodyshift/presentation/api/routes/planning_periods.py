"""Planning period REST routes (`/api/v1/planning-periods`, T036, US-03).

Layer 1 (presentation) ONLY: delegates to PlanningService.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, status

from bodyshift.business.models import AuthenticatedUser, PlanningPeriod
from bodyshift.business.services.planning_service import PlanningService
from bodyshift.presentation.deps import (
    get_planning_service,
    require_active_password,
    require_manager,
)
from bodyshift.presentation.schemas.common import ErrorResponse
from bodyshift.presentation.schemas.planning import (
    PlanningPeriodCreate,
    PlanningPeriodRead,
    PlanningPeriodStatusEnum,
)

router = APIRouter(prefix="/planning-periods", tags=["planning-periods"])


def _to_period_dto(period: PlanningPeriod) -> PlanningPeriodRead:
    return PlanningPeriodRead(
        id=period.id,
        name=period.name,
        start_date=period.start_date,
        end_date=period.end_date,
        wish_deadline_at=period.wish_deadline_at,
        status=PlanningPeriodStatusEnum(period.status),
        created_by=period.created_by,
        created_at=period.created_at,
    )


@router.get(
    "",
    response_model=list[PlanningPeriodRead],
    summary="List planning periods and wish deadlines (US-03)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def list_planning_periods(
    _current_user: AuthenticatedUser = Depends(require_active_password),
    service: PlanningService = Depends(get_planning_service),
) -> list[PlanningPeriodRead]:
    return [_to_period_dto(item) for item in service.list_periods()]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=PlanningPeriodRead,
    summary="Open a planning period with deadline and notify active staff (Butikschef only, US-03)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (requires Butikschef)"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def create_planning_period(
    payload: PlanningPeriodCreate,
    manager: AuthenticatedUser = Depends(require_manager),
    service: PlanningService = Depends(get_planning_service),
) -> PlanningPeriodRead:
    created = service.create_period(
        name=payload.name,
        start_date=payload.start_date,
        end_date=payload.end_date,
        wish_deadline_at=payload.wish_deadline_at,
        manager_id=manager.id,
    )
    return _to_period_dto(created)
