"""Digital time tracking & deviation REST routes (`/api/v1/time-entries`, T108, US-18).

Layer 1 (presentation) ONLY: delegates active clock-in/clock-out, ±5 minute auto-approval,
post-shift deviation handling, and pay-period overview to `TimeTrackingService`.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query, status

from bodyshift.business.models import (
    AuthenticatedUser,
    TimeEntryDetailItem,
    TimeEntryItem,
)
from bodyshift.business.services.time_tracking_service import TimeTrackingService
from bodyshift.presentation.deps import (
    get_time_tracking_service,
    require_active_password,
    require_manager,
)
from bodyshift.presentation.schemas.common import ErrorResponse
from bodyshift.presentation.schemas.time_entries import (
    ApprovalSourceEnum,
    ClockInRequest,
    ClockOutRequest,
    DeviationSubmitRequest,
    TimeControlPeriodResponse,
    TimeEntryApproveRequest,
    TimeEntryDetailWithSupplements,
    TimeEntryRead,
    TimeEntryStatusEnum,
    TimeEntrySupplementBreakdown,
)

router = APIRouter(prefix="/time-entries", tags=["time-entries"])


def _to_time_entry_dto(item: TimeEntryItem) -> TimeEntryRead:
    return TimeEntryRead(
        id=item.id,
        employee_id=item.employee_id,
        shift_id=item.shift_id,
        pay_period=item.pay_period,
        clock_in_at=item.clock_in_at,
        clock_out_at=item.clock_out_at,
        break_minutes=item.break_minutes,
        requested_clock_in_at=item.requested_clock_in_at,
        requested_clock_out_at=item.requested_clock_out_at,
        deviation_comment=item.deviation_comment,
        manager_note=item.manager_note,
        status=TimeEntryStatusEnum(item.status),
        approval_source=(
            ApprovalSourceEnum(item.approval_source)
            if item.approval_source is not None
            else None
        ),
        approved_by=item.approved_by,
        approved_at=item.approved_at,
    )


def _to_time_entry_detail_dto(detail: TimeEntryDetailItem) -> TimeEntryDetailWithSupplements:
    supplements_dto = (
        TimeEntrySupplementBreakdown(
            normal_hours=float(detail.supplements.normal_hours),
            evening_hours=float(detail.supplements.evening_hours),
            saturday_hours=float(detail.supplements.saturday_hours),
            sunday_holiday_hours=float(detail.supplements.sunday_holiday_hours),
            total_net_hours=float(detail.supplements.total_net_hours),
            supplements_dkk=float(detail.supplements.supplements_dkk),
            gross_pay_dkk=float(detail.supplements.gross_pay_dkk),
        )
        if detail.supplements is not None
        else None
    )
    entry = detail.entry
    return TimeEntryDetailWithSupplements(
        id=entry.id,
        employee_id=entry.employee_id,
        shift_id=entry.shift_id,
        pay_period=entry.pay_period,
        clock_in_at=entry.clock_in_at,
        clock_out_at=entry.clock_out_at,
        break_minutes=entry.break_minutes,
        requested_clock_in_at=entry.requested_clock_in_at,
        requested_clock_out_at=entry.requested_clock_out_at,
        deviation_comment=entry.deviation_comment,
        manager_note=entry.manager_note,
        status=TimeEntryStatusEnum(entry.status),
        approval_source=(
            ApprovalSourceEnum(entry.approval_source)
            if entry.approval_source is not None
            else None
        ),
        approved_by=entry.approved_by,
        approved_at=entry.approved_at,
        employee_name=detail.employee_name,
        planned_starts_at=detail.planned_starts_at,
        planned_ends_at=detail.planned_ends_at,
        planned_break_minutes=detail.planned_break_minutes,
        supplements=supplements_dto,
        break_warning_da=detail.break_warning_da,
    )


@router.get(
    "",
    response_model=TimeControlPeriodResponse,
    summary=(
        "List time entries for pay period (Employee gets own overview; "
        "Butikschef gets store time control, US-18, US-19)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def list_time_entries(
    period: str = Query(..., description="Pay period in YYYY-MM format, e.g. 2026-12"),
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: TimeTrackingService = Depends(get_time_tracking_service),
) -> TimeControlPeriodResponse:
    overview = service.list_period_entries(current_user, period)
    return TimeControlPeriodResponse(
        pay_period=overview.pay_period,
        entries=[_to_time_entry_detail_dto(item) for item in overview.entries],
        can_export_payroll=overview.can_export_payroll,
        blocking_count=overview.blocking_count,
    )


@router.post(
    "/clock-in",
    status_code=status.HTTP_201_CREATED,
    response_model=TimeEntryRead,
    summary=(
        "Actively clock in at shift start; blocks simultaneous double clock-in "
        "and copies linked shift break_minutes (US-18)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden"},
        404: {"model": ErrorResponse, "description": "Shift not found"},
        409: {"model": ErrorResponse, "description": "Conflict (already clocked in or locked)"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def clock_in(
    payload: ClockInRequest | None = Body(default=None),
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: TimeTrackingService = Depends(get_time_tracking_service),
) -> TimeEntryRead:
    created = service.clock_in(
        current_user,
        shift_id=payload.shift_id if payload is not None else None,
    )
    return _to_time_entry_dto(created)


@router.post(
    "/{entry_id}/clock-out",
    response_model=TimeEntryRead,
    summary=(
        "Clock out; auto-approves if within ±5 minutes of planned shift, "
        "otherwise enters AFVENTER_GODKENDELSE (US-18, FR-029)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden"},
        404: {"model": ErrorResponse, "description": "Time entry not found"},
        409: {"model": ErrorResponse, "description": "Conflict (already clocked out or locked)"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def clock_out(
    entry_id: UUID,
    payload: ClockOutRequest | None = Body(default=None),
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: TimeTrackingService = Depends(get_time_tracking_service),
) -> TimeEntryRead:
    updated = service.clock_out(
        current_user,
        entry_id,
        break_minutes=payload.break_minutes if payload is not None else None,
    )
    return _to_time_entry_dto(updated)


@router.post(
    "/{entry_id}/deviation",
    response_model=TimeEntryRead,
    summary=(
        "Submit employee time-deviation correction with comment (allowed on open, pending, "
        "returned, or auto-approved entries before payroll export lock, US-18, FR-030)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden"},
        404: {"model": ErrorResponse, "description": "Time entry not found"},
        409: {"model": ErrorResponse, "description": "Time entry locked by manager or payroll"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def submit_deviation(
    entry_id: UUID,
    payload: DeviationSubmitRequest,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: TimeTrackingService = Depends(get_time_tracking_service),
) -> TimeEntryRead:
    updated = service.submit_deviation(
        current_user,
        entry_id,
        requested_clock_in_at=payload.requested_clock_in_at,
        requested_clock_out_at=payload.requested_clock_out_at,
        break_minutes=payload.break_minutes,
        deviation_comment=payload.deviation_comment,
    )
    return _to_time_entry_dto(updated)


@router.post(
    "/{entry_id}/approve",
    response_model=TimeEntryRead,
    summary=(
        "Approve, adjust & approve, or return time entry with immutable audit trail "
        "(Butikschef only, US-19, FR-031)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (Butikschef only)"},
        404: {"model": ErrorResponse, "description": "Time entry not found"},
        409: {"model": ErrorResponse, "description": "Pay period locked by payroll export"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def approve_or_return_time_entry(
    entry_id: UUID,
    payload: TimeEntryApproveRequest,
    current_user: AuthenticatedUser = Depends(require_manager),
    service: TimeTrackingService = Depends(get_time_tracking_service),
) -> TimeEntryRead:
    updated = service.approve_or_return_entry(
        current_user,
        entry_id,
        decision=payload.decision.value,
        adjusted_clock_in_at=payload.adjusted_clock_in_at,
        adjusted_clock_out_at=payload.adjusted_clock_out_at,
        adjusted_break_minutes=payload.adjusted_break_minutes,
        manager_note=payload.manager_note,
    )
    return _to_time_entry_dto(updated)
