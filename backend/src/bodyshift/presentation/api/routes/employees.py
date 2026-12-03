"""Employee administration and GDPR-safe directory REST routes (T025, US-01).

Layer 1 (presentation) ONLY: delegates business logic and persistence to EmployeeService.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, status

from bodyshift.business.models import (
    AuthenticatedUser,
    ColleagueSummary,
    EmployeeProfile,
)
from bodyshift.business.services.employee_service import EmployeeService
from bodyshift.presentation.deps import (
    get_employee_service,
    require_active_password,
    require_manager,
)
from bodyshift.presentation.schemas.common import CompetencyEnum, ErrorResponse, RoleEnum
from bodyshift.presentation.schemas.employees import (
    EmployeeColleagueSummary,
    EmployeeCreateRequest,
    EmployeeCreateResponse,
    EmployeeDeleteResponse,
    EmployeeManagerDetail,
    EmployeeUpdateRequest,
    PasswordResetResponse,
)

router = APIRouter(prefix="/employees", tags=["employees"])


def _to_colleague_dto(colleague: ColleagueSummary) -> EmployeeColleagueSummary:
    return EmployeeColleagueSummary(
        id=colleague.id,
        full_name=colleague.full_name,
        role=RoleEnum(colleague.role),
        competencies=[CompetencyEnum(comp) for comp in colleague.competencies],
        is_active=colleague.is_active,
    )


def _to_manager_dto(profile: EmployeeProfile) -> EmployeeManagerDetail:
    return EmployeeManagerDetail(
        id=profile.id,
        full_name=profile.full_name,
        role=RoleEnum(profile.role),
        competencies=[CompetencyEnum(comp) for comp in profile.competencies],
        is_active=profile.is_active,
        email=profile.email,
        contract_weekly_hours=float(profile.contract_weekly_hours),
        hourly_wage_dkk=float(profile.hourly_wage_dkk),
        must_change_password=profile.must_change_password,
        deactivated_at=profile.deactivated_at,
        created_at=profile.created_at,
    )


@router.get(
    "",
    response_model=list[EmployeeManagerDetail | EmployeeColleagueSummary],
    summary=(
        "List store employees (Butikschef gets full details; "
        "Butiksmedarbejder gets GDPR-safe colleague directory)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def list_employees(
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: EmployeeService = Depends(get_employee_service),
) -> list[EmployeeManagerDetail | EmployeeColleagueSummary]:
    if current_user.role == RoleEnum.BUTIKSCHEF:
        return [_to_manager_dto(emp) for emp in service.list_employees_for_manager()]
    return [_to_colleague_dto(col) for col in service.list_colleagues()]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=EmployeeCreateResponse,
    summary=(
        "Create employee profile and generate one-time temporary password "
        "(Butikschef only, US-01)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (requires Butikschef)"},
        409: {"model": ErrorResponse, "description": "Duplicate email"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def create_employee(
    payload: EmployeeCreateRequest,
    _manager: AuthenticatedUser = Depends(require_manager),
    service: EmployeeService = Depends(get_employee_service),
) -> EmployeeCreateResponse:
    result = service.create_employee(
        full_name=payload.full_name,
        email=payload.email,
        role=payload.role.value,
        contract_weekly_hours=Decimal(str(payload.contract_weekly_hours)),
        hourly_wage_dkk=Decimal(str(payload.hourly_wage_dkk)),
        competencies=[comp.value for comp in payload.competencies],
    )
    return EmployeeCreateResponse(
        employee=_to_manager_dto(result.employee),
        temporary_password=result.temporary_password,
    )


@router.patch(
    "/{employee_id}",
    response_model=EmployeeManagerDetail,
    summary="Edit employee role, contract norm, wage, or competency tags (Butikschef only, US-01)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (requires Butikschef)"},
        404: {"model": ErrorResponse, "description": "Employee not found"},
        409: {"model": ErrorResponse, "description": "Duplicate email or last active manager"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def update_employee(
    employee_id: UUID,
    payload: EmployeeUpdateRequest,
    _manager: AuthenticatedUser = Depends(require_manager),
    service: EmployeeService = Depends(get_employee_service),
) -> EmployeeManagerDetail:
    updated = service.update_employee(
        employee_id,
        full_name=payload.full_name,
        email=payload.email,
        role=payload.role.value if payload.role is not None else None,
        contract_weekly_hours=(
            Decimal(str(payload.contract_weekly_hours))
            if payload.contract_weekly_hours is not None
            else None
        ),
        hourly_wage_dkk=(
            Decimal(str(payload.hourly_wage_dkk))
            if payload.hourly_wage_dkk is not None
            else None
        ),
        competencies=(
            [comp.value for comp in payload.competencies]
            if payload.competencies is not None
            else None
        ),
    )
    return _to_manager_dto(updated)


@router.delete(
    "/{employee_id}",
    response_model=EmployeeDeleteResponse,
    summary=(
        "Permanently delete an unused deactivated employee, or archive/release its email "
        "when history exists (Butikschef only, FR-003)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (requires Butikschef)"},
        404: {"model": ErrorResponse, "description": "Employee not found"},
        409: {
            "model": ErrorResponse,
            "description": "Employee must be deactivated first or is the sole active Butikschef",
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def delete_employee(
    employee_id: UUID,
    _manager: AuthenticatedUser = Depends(require_manager),
    service: EmployeeService = Depends(get_employee_service),
) -> EmployeeDeleteResponse:
    result = service.delete_or_archive_employee(employee_id)
    return EmployeeDeleteResponse(
        deleted_permanently=result.deleted_permanently,
        email_released=result.email_released,
        detail_da=result.detail_da,
        employee=_to_manager_dto(result.employee) if result.employee is not None else None,
    )


@router.post(
    "/{employee_id}/deactivate",
    response_model=EmployeeManagerDetail,
    summary=(
        "Immediately deactivate employee, revoke all sessions/WebSockets/.ics token, "
        "preserve history (US-01)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (requires Butikschef)"},
        404: {"model": ErrorResponse, "description": "Employee not found"},
        409: {
            "model": ErrorResponse,
            "description": "Cannot deactivate the sole remaining active Butikschef (FR-003)",
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def deactivate_employee(
    employee_id: UUID,
    _manager: AuthenticatedUser = Depends(require_manager),
    service: EmployeeService = Depends(get_employee_service),
) -> EmployeeManagerDetail:
    deactivated = service.deactivate_employee(employee_id)
    return _to_manager_dto(deactivated)


@router.post(
    "/{employee_id}/reactivate",
    response_model=EmployeeManagerDetail,
    summary="Reactivate a deactivated employee profile (Butikschef only, FR-003)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (requires Butikschef)"},
        404: {"model": ErrorResponse, "description": "Employee not found"},
        409: {
            "model": ErrorResponse,
            "description": "Profile is already active or its email has been reused",
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def reactivate_employee(
    employee_id: UUID,
    _manager: AuthenticatedUser = Depends(require_manager),
    service: EmployeeService = Depends(get_employee_service),
) -> EmployeeManagerDetail:
    reactivated = service.reactivate_employee(employee_id)
    return _to_manager_dto(reactivated)


@router.post(
    "/{employee_id}/reset-password",
    response_model=PasswordResetResponse,
    summary="Generate new one-time temporary password for employee (Butikschef only, FR-001)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (requires Butikschef)"},
        404: {"model": ErrorResponse, "description": "Employee not found"},
        409: {"model": ErrorResponse, "description": "Employee profile is deactivated"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def reset_employee_password(
    employee_id: UUID,
    _manager: AuthenticatedUser = Depends(require_manager),
    service: EmployeeService = Depends(get_employee_service),
) -> PasswordResetResponse:
    result = service.reset_password(employee_id)
    return PasswordResetResponse(
        employee_id=result.employee_id,
        temporary_password=result.temporary_password,
    )
