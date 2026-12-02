"""Shift edit/delete & shift-change confirmation REST routes (T043, T057, US-04–US-06).

Layer 1 (presentation) ONLY: delegates shift mutations and confirmation workflows
to ScheduleService.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Response, status

from bodyshift.business.models import (
    AuthenticatedUser,
    OverrideRequestData,
    ShiftChangeConfirmationItem,
)
from bodyshift.business.services.schedule_service import ScheduleService
from bodyshift.business.services.swap_service import SwapService
from bodyshift.presentation.api.routes.schedules import to_shift_dto
from bodyshift.presentation.deps import (
    get_schedule_service,
    get_swap_service,
    require_active_password,
    require_manager,
)
from bodyshift.presentation.schemas.common import (
    CompetencyEnum,
    ComplianceConflictError,
    ErrorResponse,
    RoleEnum,
)
from bodyshift.presentation.schemas.employees import EmployeeColleagueSummary
from bodyshift.presentation.schemas.schedules import (
    ShiftChangeConfirmationRead,
    ShiftChangeConfirmationRespondRequest,
    ShiftChangeReasonEnum,
    ShiftChangeStatusEnum,
    ShiftRead,
    ShiftUpsertRequest,
)
from bodyshift.presentation.schemas.swaps import EligibleColleagueRead, OpenShiftRead

router = APIRouter(prefix="/shifts", tags=["shifts"])
confirmations_router = APIRouter(prefix="/shift-change-confirmations", tags=["shifts"])


def _to_confirmation_dto(
    item: ShiftChangeConfirmationItem,
) -> ShiftChangeConfirmationRead:
    return ShiftChangeConfirmationRead(
        id=item.id,
        shift_id=item.shift_id,
        employee_id=item.employee_id,
        reason_type=ShiftChangeReasonEnum(item.reason_type),
        override_id=item.override_id,
        previous_starts_at=item.previous_starts_at,
        previous_ends_at=item.previous_ends_at,
        new_starts_at=item.new_starts_at,
        new_ends_at=item.new_ends_at,
        status=ShiftChangeStatusEnum(item.status),
        employee_note=item.employee_note,
        responded_at=item.responded_at,
        created_at=item.created_at,
    )


@router.get(
    "/mine",
    response_model=list[ShiftRead],
    summary="Mobile 'Min vagtplan' returning own published shifts with co-workers on duty (US-07)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def get_my_shifts(
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: ScheduleService = Depends(get_schedule_service),
) -> list[ShiftRead]:
    return [to_shift_dto(shift) for shift in service.get_my_shifts(current_user)]


@router.get(
    "/open",
    response_model=list[OpenShiftRead],
    summary=(
        "List 'Ledige vagter' (including 'Ledig grundet Sygdom') with caller eligibility "
        "flag & reason (US-10, US-13)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def list_open_shifts(
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: SwapService = Depends(get_swap_service),
) -> list[OpenShiftRead]:
    return [
        OpenShiftRead(
            shift=to_shift_dto(item.shift),
            is_eligible=item.is_eligible,
            ineligible_reasons_da=list(item.ineligible_reasons_da),
        )
        for item in service.list_open_shifts_with_eligibility(current_user)
    ]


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


@router.get(
    "/{shift_id}/eligible-colleagues",
    response_model=list[EligibleColleagueRead],
    summary=(
        "Return active colleagues who are free, competency-qualified, and pass all "
        "labour-law rules for this shift (US-10)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden"},
        404: {"model": ErrorResponse, "description": "Shift not found"},
        409: {"model": ErrorResponse, "description": "Shift is not in a published schedule"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def list_eligible_colleagues(
    shift_id: UUID,
    counter_shift_id: UUID | None = None,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: SwapService = Depends(get_swap_service),
) -> list[EligibleColleagueRead]:
    items = service.get_eligible_colleagues(
        current_user,
        shift_id,
        counter_shift_id=counter_shift_id,
    )
    return [
        EligibleColleagueRead(
            employee=EmployeeColleagueSummary(
                id=item.employee.id,
                full_name=item.employee.full_name,
                role=RoleEnum(item.employee.role),
                competencies=[CompetencyEnum(c) for c in item.employee.competencies],
                is_active=item.employee.is_active,
            ),
            is_eligible=item.is_eligible,
            ineligible_reasons_da=list(item.ineligible_reasons_da),
        )
        for item in items
    ]


@router.post(
    "/{shift_id}/post-open",
    response_model=ShiftRead,
    summary="Post own upcoming published shift to 'Ledige vagter' (US-10)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (not shift owner)"},
        404: {"model": ErrorResponse, "description": "Shift not found"},
        409: {"model": ErrorResponse, "description": "Shift cannot be posted open"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def post_shift_open(
    shift_id: UUID,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: SwapService = Depends(get_swap_service),
) -> ShiftRead:
    updated = service.post_shift_open(current_user, shift_id)
    return to_shift_dto(updated)


@confirmations_router.get(
    "",
    response_model=list[ShiftChangeConfirmationRead],
    summary=(
        "List shift-change confirmation requests (own pending/history for employee; "
        "all store confirmations for Butikschef, FR-012, FR-013)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def list_shift_change_confirmations(
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: ScheduleService = Depends(get_schedule_service),
) -> list[ShiftChangeConfirmationRead]:
    return [_to_confirmation_dto(item) for item in service.list_change_confirmations(current_user)]


@confirmations_router.post(
    "/{confirmation_id}/respond",
    response_model=ShiftChangeConfirmationRead,
    summary=(
        "Affected employee accepts or declines an emergency-override or "
        "<4-week short-notice shift change (FR-012, FR-013)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (not affected employee)"},
        404: {"model": ErrorResponse, "description": "Confirmation or shift not found"},
        409: {"model": ErrorResponse, "description": "Confirmation has already been decided"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def respond_to_shift_change_confirmation(
    confirmation_id: UUID,
    payload: ShiftChangeConfirmationRespondRequest,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: ScheduleService = Depends(get_schedule_service),
) -> ShiftChangeConfirmationRead:
    updated = service.respond_to_change_confirmation(
        current_user,
        confirmation_id,
        decision=payload.decision.value,
        note=payload.note,
    )
    return _to_confirmation_dto(updated)
