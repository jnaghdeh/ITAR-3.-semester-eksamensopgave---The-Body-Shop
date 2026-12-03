"""Schedule REST routes (`/api/v1/schedules`, T043, T051, T057, US-04–US-06).

Layer 1 (presentation) ONLY: delegates draft visibility, gap evaluation, validation,
publishing & CRUD to ScheduleService.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Body, Depends, status

from bodyshift.business.models import (
    AuthenticatedUser,
    ColleagueSummary,
    ComplianceWarningData,
    CoverageGap,
    OverrideRequestData,
    ScheduleDetailData,
    ScheduleSummaryItem,
    ShiftDetail,
    UnavailabilityItem,
)
from bodyshift.business.services.auto_schedule_service import AutoScheduleService
from bodyshift.business.services.schedule_service import ScheduleService
from bodyshift.presentation.deps import (
    get_auto_schedule_service,
    get_schedule_service,
    require_active_password,
    require_manager,
)
from bodyshift.presentation.schemas.common import (
    CompetencyEnum,
    ComplianceConflictError,
    ComplianceWarning,
    ErrorResponse,
    RoleEnum,
    RuleCodeEnum,
    SeverityEnum,
)
from bodyshift.presentation.schemas.employees import EmployeeColleagueSummary
from bodyshift.presentation.schemas.planning import (
    UnavailabilityRead,
    UnavailabilityStatusEnum,
    UnavailabilityTypeEnum,
)
from bodyshift.presentation.schemas.schedules import (
    CoverageGapRead,
    CoverageGapTypeEnum,
    EmployeeNormSummary,
    ScheduleAutoFillRequest,
    ScheduleAutoFillResponse,
    ScheduleBudgetSummary,
    ScheduleCreate,
    ScheduleDetail,
    SchedulePublishRequest,
    ScheduleStatusEnum,
    ScheduleSummary,
    ScheduleValidateResponse,
    ShiftOpenStatusEnum,
    ShiftRead,
    ShiftUpsertRequest,
)

router = APIRouter(prefix="/schedules", tags=["schedules"])


def _to_colleague_dto(col: ColleagueSummary) -> EmployeeColleagueSummary:
    return EmployeeColleagueSummary(
        id=col.id,
        full_name=col.full_name,
        role=RoleEnum(col.role),
        competencies=[CompetencyEnum(c) for c in col.competencies],
        is_active=col.is_active,
    )


def _to_warning_dto(warn: ComplianceWarningData) -> ComplianceWarning:
    return ComplianceWarning(
        rule_code=RuleCodeEnum(warn.rule_code),
        severity=SeverityEnum(warn.severity),
        employee_id=warn.employee_id,
        local_date=warn.local_date,
        message_da=warn.message_da,
        can_override=warn.can_override,
    )


def to_shift_dto(shift: ShiftDetail) -> ShiftRead:
    """Serialize domain `ShiftDetail` into OpenAPI `ShiftRead` DTO."""
    return ShiftRead(
        id=shift.id,
        schedule_id=shift.schedule_id,
        shift_type_id=shift.shift_type_id,
        shift_type_code=shift.shift_type_code,
        shift_type_name_da=shift.shift_type_name_da,
        color_hex=shift.color_hex,
        employee=_to_colleague_dto(shift.employee) if shift.employee is not None else None,
        local_date=shift.local_date,
        starts_at=shift.starts_at,
        ends_at=shift.ends_at,
        break_minutes=shift.break_minutes,
        open_status=ShiftOpenStatusEnum(shift.open_status),
        is_sick_reported=shift.is_sick_reported,
        notes=shift.notes,
        co_workers=[_to_colleague_dto(c) for c in shift.co_workers],
        warnings=[_to_warning_dto(w) for w in shift.warnings],
        pending_confirmation_id=shift.pending_confirmation_id,
        version=shift.version,
    )


def _to_gap_dto(gap: CoverageGap) -> CoverageGapRead:
    return CoverageGapRead(
        local_date=gap.local_date,
        gap_start=gap.gap_start,
        gap_end=gap.gap_end,
        gap_type=CoverageGapTypeEnum(gap.gap_type),
        reason_da=gap.reason_da,
    )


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


def _to_summary_dto(summary: ScheduleSummaryItem) -> ScheduleSummary:
    return ScheduleSummary(
        id=summary.id,
        planning_period_id=summary.planning_period_id,
        name=summary.name,
        start_date=summary.start_date,
        end_date=summary.end_date,
        status=ScheduleStatusEnum(summary.status),
        published_at=summary.published_at,
        created_at=summary.created_at,
    )


def _to_detail_dto(detail: ScheduleDetailData) -> ScheduleDetail:
    budget_dto = (
        ScheduleBudgetSummary(
            total_planned_hours=float(detail.budget_summary.total_planned_hours),
            total_base_pay_dkk=float(detail.budget_summary.total_base_pay_dkk),
            total_supplements_dkk=float(detail.budget_summary.total_supplements_dkk),
            total_gross_pay_dkk=float(detail.budget_summary.total_gross_pay_dkk),
            weekly_wage_budget_dkk=(
                float(detail.budget_summary.weekly_wage_budget_dkk)
                if detail.budget_summary.weekly_wage_budget_dkk is not None
                else None
            ),
            employees=[
                EmployeeNormSummary(
                    employee_id=emp.employee_id,
                    full_name=emp.full_name,
                    contract_weekly_hours=float(emp.contract_weekly_hours),
                    planned_net_hours=float(emp.planned_net_hours),
                    estimated_base_pay_dkk=float(emp.estimated_base_pay_dkk),
                    estimated_supplements_dkk=float(emp.estimated_supplements_dkk),
                    estimated_gross_pay_dkk=float(emp.estimated_gross_pay_dkk),
                )
                for emp in detail.budget_summary.employees
            ],
        )
        if detail.budget_summary is not None
        else None
    )
    return ScheduleDetail(
        id=detail.schedule.id,
        planning_period_id=detail.schedule.planning_period_id,
        name=detail.schedule.name,
        start_date=detail.schedule.start_date,
        end_date=detail.schedule.end_date,
        status=ScheduleStatusEnum(detail.schedule.status),
        published_at=detail.schedule.published_at,
        created_at=detail.schedule.created_at,
        shifts=[to_shift_dto(s) for s in detail.shifts],
        coverage_gaps=[_to_gap_dto(g) for g in detail.coverage_gaps],
        warnings=[_to_warning_dto(w) for w in detail.warnings],
        unavailability=[_to_unavailability_dto(u) for u in detail.unavailability],
        budget_summary=budget_dto,
    )


@router.get(
    "",
    response_model=list[ScheduleSummary],
    summary=(
        "List schedules (Employees only receive UDGIVET schedules; "
        "Butikschef receives KLADDE + UDGIVET, US-04, US-07)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def list_schedules(
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: ScheduleService = Depends(get_schedule_service),
) -> list[ScheduleSummary]:
    return [_to_summary_dto(item) for item in service.list_schedules(current_user)]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ScheduleSummary,
    summary="Create a new KLADDE schedule (Butikschef only, US-04)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (requires Butikschef)"},
        404: {"model": ErrorResponse, "description": "Planning period not found"},
        409: {"model": ErrorResponse, "description": "Schedule already exists for period"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def create_schedule(
    payload: ScheduleCreate,
    _manager: AuthenticatedUser = Depends(require_manager),
    service: ScheduleService = Depends(get_schedule_service),
) -> ScheduleSummary:
    created = service.create_schedule(
        name=payload.name,
        start_date=payload.start_date,
        end_date=payload.end_date,
        planning_period_id=payload.planning_period_id,
    )
    return _to_summary_dto(created)


@router.get(
    "/{schedule_id}",
    response_model=ScheduleDetail,
    summary=(
        "Fetch full schedule with shifts, opening-hour coverage gaps, compliance warnings, "
        "and unavailability overlay (US-04, US-07)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Draft schedule hidden from employees"},
        404: {"model": ErrorResponse, "description": "Schedule not found"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def get_schedule_detail(
    schedule_id: UUID,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: ScheduleService = Depends(get_schedule_service),
) -> ScheduleDetail:
    detail = service.get_schedule_detail(current_user, schedule_id)
    return _to_detail_dto(detail)


@router.post(
    "/{schedule_id}/validate",
    response_model=ScheduleValidateResponse,
    summary=(
        "Evaluate all Danish labour-law, competency, and coverage-gap rules on schedule "
        "in real time (US-05)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (requires Butikschef)"},
        404: {"model": ErrorResponse, "description": "Schedule not found"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def validate_schedule(
    schedule_id: UUID,
    _manager: AuthenticatedUser = Depends(require_manager),
    service: ScheduleService = Depends(get_schedule_service),
) -> ScheduleValidateResponse:
    result = service.validate_schedule(schedule_id)
    return ScheduleValidateResponse(
        schedule_id=result.schedule_id,
        is_valid=result.is_valid,
        warnings=[_to_warning_dto(w) for w in result.warnings],
        coverage_gaps=[_to_gap_dto(g) for g in result.coverage_gaps],
    )


@router.post(
    "/{schedule_id}/auto-fill",
    response_model=ScheduleAutoFillResponse,
    summary=(
        "Automatically generate or fill compliant draft shifts respecting opening hours, "
        "holidays, min 2 staff, keyholders, absences & labour law (Butikschef only, FR-033)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (requires Butikschef)"},
        404: {"model": ErrorResponse, "description": "Schedule not found"},
        409: {
            "model": ErrorResponse,
            "description": "Cannot auto-fill an already published schedule",
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def auto_fill_schedule(
    schedule_id: UUID,
    payload: ScheduleAutoFillRequest | None = Body(default=None),
    manager: AuthenticatedUser = Depends(require_manager),
    service: AutoScheduleService = Depends(get_auto_schedule_service),
) -> ScheduleAutoFillResponse:
    strategy = payload.strategy if payload is not None else "FILL_GAPS"
    result = service.auto_fill_draft(
        manager,
        schedule_id,
        strategy=strategy,
    )
    return ScheduleAutoFillResponse(
        schedule=_to_detail_dto(result.schedule),
        created_shifts_count=result.created_shifts_count,
        reassigned_shifts_count=result.reassigned_shifts_count,
        unresolved_issues_da=list(result.unresolved_issues_da),
        summary_da=result.summary_da,
    )


@router.post(
    "/{schedule_id}/publish",
    response_model=ScheduleSummary,
    summary=(
        "Publish validated (or overridden) schedule as SSOT and notify staff "
        "(Butikschef only, US-06)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (requires Butikschef)"},
        404: {"model": ErrorResponse, "description": "Schedule not found"},
        409: {
            "model": ComplianceConflictError,
            "description": "Unresolved compliance violations block publication",
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def publish_schedule(
    schedule_id: UUID,
    payload: SchedulePublishRequest | None = Body(default=None),
    manager: AuthenticatedUser = Depends(require_manager),
    service: ScheduleService = Depends(get_schedule_service),
) -> ScheduleSummary:
    override_data = (
        OverrideRequestData(
            override_confirmed=payload.override.override_confirmed,
            justification=payload.override.justification,
        )
        if payload is not None and payload.override is not None
        else None
    )
    published = service.publish_schedule(
        schedule_id,
        manager_id=manager.id,
        actor_role=manager.role,
        override=override_data,
    )
    return _to_summary_dto(published)


@router.post(
    "/{schedule_id}/shifts",
    tags=["shifts"],
    status_code=status.HTTP_201_CREATED,
    response_model=ShiftRead,
    summary="Create shift in schedule (Butikschef only, US-04, US-05)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (requires Butikschef)"},
        404: {"model": ErrorResponse, "description": "Schedule, shift type, or employee not found"},
        409: {"model": ComplianceConflictError, "description": "Compliance violation"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def create_shift(
    schedule_id: UUID,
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
    created = service.create_shift(
        schedule_id,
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
    return to_shift_dto(created)
