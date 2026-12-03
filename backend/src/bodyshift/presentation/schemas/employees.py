"""Pydantic v2 DTOs for /api/v1/employees matching contracts/openapi.yaml (T023).

Layer 1 (presentation) ONLY: zero imports from bodyshift.data.
GDPR invariant (FR-005): `EmployeeColleagueSummary` strictly omits private phone numbers,
base hourly wages, work email, contract hours, and password/calendar tokens.
"""

from __future__ import annotations

import re
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from bodyshift.presentation.schemas.common import CompetencyEnum, RoleEnum

MAX_HOURLY_WAGE_DKK = 999999.99

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validate_name(value: str) -> str:
    cleaned = value.strip()
    if len(cleaned) < 2:
        raise ValueError("Fulde navn skal indeholde mindst 2 tegn.")
    return cleaned


def _validate_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not _EMAIL_RE.match(cleaned) or len(cleaned) > 254:
        raise ValueError("Indtast venligst en gyldig arbejds-e-mailadresse.")
    return cleaned


def _deduplicate_competencies(items: list[CompetencyEnum]) -> list[CompetencyEnum]:
    seen: set[CompetencyEnum] = set()
    result: list[CompetencyEnum] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


class EmployeeColleagueSummary(BaseModel):
    """GDPR-safe colleague projection — NEVER includes phone numbers, wages, or email."""

    id: UUID
    full_name: str
    role: RoleEnum
    competencies: list[CompetencyEnum]
    is_active: bool


class EmployeeManagerDetail(EmployeeColleagueSummary):
    """Full employee profile visible exclusively to Butikschef (and /auth/me)."""

    email: str = Field(json_schema_extra={"format": "email"})
    contract_weekly_hours: float = Field(examples=[37.0])
    hourly_wage_dkk: float = Field(examples=[165.0])
    must_change_password: bool
    deactivated_at: datetime | None = None
    created_at: datetime


class EmployeeCreateRequest(BaseModel):
    """Request payload for POST /api/v1/employees (Butikschef only)."""

    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=2)
    email: str = Field(json_schema_extra={"format": "email"})
    role: RoleEnum
    contract_weekly_hours: float = Field(gt=0, le=48, allow_inf_nan=False)
    hourly_wage_dkk: float = Field(ge=0, le=MAX_HOURLY_WAGE_DKK, allow_inf_nan=False)
    competencies: list[CompetencyEnum] = Field(min_length=1)

    @field_validator("full_name")
    @classmethod
    def _clean_full_name(cls, value: str) -> str:
        return _validate_name(value)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        return _validate_email(value)

    @field_validator("competencies")
    @classmethod
    def _unique_competencies(cls, value: list[CompetencyEnum]) -> list[CompetencyEnum]:
        unique = _deduplicate_competencies(value)
        if not unique:
            raise ValueError("Vælg mindst én kompetence for medarbejderen.")
        return unique


class EmployeeUpdateRequest(BaseModel):
    """Partial update payload for PATCH /api/v1/employees/{employee_id} (Butikschef only)."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(
        default=None,
        min_length=2,
        json_schema_extra={"x-non-nullable": True},
    )
    email: str | None = Field(
        default=None,
        json_schema_extra={"format": "email", "x-non-nullable": True},
    )
    role: RoleEnum | None = Field(
        default=None,
        json_schema_extra={"x-non-nullable": True},
    )
    contract_weekly_hours: float | None = Field(
        default=None,
        gt=0,
        le=48,
        allow_inf_nan=False,
        json_schema_extra={"x-non-nullable": True},
    )
    hourly_wage_dkk: float | None = Field(
        default=None,
        ge=0,
        le=MAX_HOURLY_WAGE_DKK,
        allow_inf_nan=False,
        json_schema_extra={"x-non-nullable": True},
    )
    competencies: list[CompetencyEnum] | None = Field(
        default=None,
        min_length=1,
        json_schema_extra={"x-non-nullable": True},
    )

    @field_validator("full_name")
    @classmethod
    def _clean_full_name(cls, value: str | None) -> str | None:
        return _validate_name(value) if value is not None else None

    @field_validator("email")
    @classmethod
    def _clean_email(cls, value: str | None) -> str | None:
        return _validate_email(value) if value is not None else None

    @field_validator("competencies")
    @classmethod
    def _unique_competencies(
        cls,
        value: list[CompetencyEnum] | None,
    ) -> list[CompetencyEnum] | None:
        if value is None:
            return None
        unique = _deduplicate_competencies(value)
        if not unique:
            raise ValueError("Vælg mindst én kompetence for medarbejderen.")
        return unique

    @model_validator(mode="after")
    def _reject_explicit_null_fields(self) -> EmployeeUpdateRequest:
        for field_name in (
            "full_name",
            "email",
            "role",
            "contract_weekly_hours",
            "hourly_wage_dkk",
            "competencies",
        ):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"Feltet '{field_name}' må ikke være null.")
        return self


class EmployeeCreateResponse(BaseModel):
    """Response payload for POST /api/v1/employees returning the one-time temporary password."""

    employee: EmployeeManagerDetail
    temporary_password: str = Field(
        description="Displayed ONCE to Butikschef upon creation or reset (FR-001)."
    )


class EmployeeDeleteResponse(BaseModel):
    """Response payload for DELETE /api/v1/employees/{employee_id} (FR-003)."""

    deleted_permanently: bool
    email_released: bool
    detail_da: str
    employee: EmployeeManagerDetail | None = None


class PasswordResetResponse(BaseModel):
    """Response payload for POST /api/v1/employees/{employee_id}/reset-password."""

    employee_id: UUID
    temporary_password: str = Field(
        description="Displayed ONCE to Butikschef upon password reset (FR-001)."
    )
