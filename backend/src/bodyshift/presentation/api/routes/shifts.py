"""Shift edit and delete REST routes (`/api/v1/shifts/{shift_id}`, T043, US-04).

Layer 1 (presentation) ONLY: delegates shift mutations to ScheduleService.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Response, status

from bodyshift.business.models import AuthenticatedUser, OverrideRequestData
from bodyshift.business.services.schedule_service import ScheduleService
from bodyshift.presentation.api.routes.schedules import to_shift_dto
from bodyshift.presentation.deps import get_schedule_service, require_manager
from bodyshift.presentation.schemas.common import ComplianceConflictError, ErrorResponse
from bodyshift.presentation.schemas.schedules import ShiftRead, ShiftUpsertRequest

router = APIRouter(prefix="/shifts", tags=["shifts"])


@router.patch(
    "/{shift_id}",
    response_model=ShiftRead,
    summary="Edit shift in draft or published schedule (Butikschef only, US-04–US-06)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (requires Butikschef)"},
        404: {"model": ErrorResponse, "description": "Shift, shift type, or employee not found"},
        409: {"model": ComplianceConflictError, "description": "Compliance violation"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def update_shift(
    shift_id: UUID,
    payload: ShiftUpsertRequest,
    manager: AuthenticatedUser = Depends(require_manager),
    service: ScheduleService = Depends(get_schedule_service),
) -> ShiftRead:
    override_data = (
        OverrideRequestData(
            override_confirmed=payload.override.override_confirmed,
            justification=payload.override.justification,
        )
        if payload.override is not None
        else None
    )
    updated = service.update_shift(
        shift_id,
        shift_type_id=payload.shift_type_id,
        employee_id=payload.employee_id,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        break_minutes=payload.break_minutes,
        notes=payload.notes,
        manager_id=manager.id,
        actor_role=manager.role,
        override=override_data,
    )
    return to_shift_dto(updated)


@router.delete(
    "/{shift_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary=(
        "Delete shift from schedule (Butikschef only; returns 409 if linked time entries "
        "or sick reports exist, US-04)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (requires Butikschef)"},
        404: {"model": ErrorResponse, "description": "Shift not found"},
        409: {
            "model": ErrorResponse,
            "description": "Shift has linked time entries or sick reports",
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def delete_shift(
    shift_id: UUID,
    _manager: AuthenticatedUser = Depends(require_manager),
    service: ScheduleService = Depends(get_schedule_service),
) -> Response:
    service.delete_shift(shift_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
