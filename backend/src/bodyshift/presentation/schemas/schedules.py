"""Pydantic v2 DTOs for schedules, shifts, coverage gaps & confirmations (T041, US-04).

Layer 1 (presentation) ONLY: zero imports from bodyshift.data.
Matches specs/001-bodyshift-mvp/contracts/openapi.yaml verbatim.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from bodyshift.presentation.schemas.common import ComplianceWarning, OverrideInput
from bodyshift.presentation.schemas.employees import EmployeeColleagueSummary
from bodyshift.presentation.schemas.planning import UnavailabilityRead


class ScheduleStatusEnum(StrEnum):
    """Lifecycle status of a store schedule."""

    KLADDE = "KLADDE"
    UDGIVET = "UDGIVET"


class CoverageGapTypeEnum(StrEnum):
    """Three distinct FR-010 staffing-gap categories."""

    ZERO_COVERAGE = "ZERO_COVERAGE"
    MISSING_KEYHOLDER = "MISSING_KEYHOLDER"
    SICK_UNCOVERED = "SICK_UNCOVERED"


class ShiftOpenStatusEnum(StrEnum):
    """Marketplace visibility status of a shift."""

    NONE = "NONE"
    LEDIG_VAGT = "LEDIG_VAGT"
    LEDIG_GRUNDET_SYGDOM = "LEDIG_GRUNDET_SYGDOM"


class ShiftChangeReasonEnum(StrEnum):
    """Trigger reason for employee shift-change confirmation (FR-012, FR-013)."""

    EMERGENCY_OVERRIDE = "EMERGENCY_OVERRIDE"
    SHORT_NOTICE_EDIT = "SHORT_NOTICE_EDIT"


class ShiftChangeStatusEnum(StrEnum):
    """Employee decision status on a shift-change confirmation."""

    AFVENTER_MEDARBEJDER = "AFVENTER_MEDARBEJDER"
    ACCEPTERET = "ACCEPTERET"
    AFVIST = "AFVIST"


class ShiftChangeDecisionEnum(StrEnum):
    """Action submitted by an employee responding to a shift-change confirmation."""

    ACCEPTER = "ACCEPTER"
    AFVIS = "AFVIS"


class ScheduleCreate(BaseModel):
    """Request payload for POST /api/v1/schedules (Butikschef only)."""

    model_config = ConfigDict(extra="forbid")

    planning_period_id: UUID | None = None
    name: str = Field(min_length=2, examples=["Vagtplan December 2026"])
    start_date: date
    end_date: date

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Navnet på vagtplanen skal indeholde mindst 2 tegn.")
        return cleaned

    @model_validator(mode="after")
    def _validate_range(self) -> ScheduleCreate:
        if self.end_date < self.start_date:
            raise ValueError("Slutdato skal være samme dag som eller efter startdato.")
        return self


class ScheduleSummary(BaseModel):
    """Schedule header summary DTO."""

    id: UUID
    planning_period_id: UUID | None = None
    name: str
    start_date: date
    end_date: date
    status: ScheduleStatusEnum
    published_at: datetime | None = None
    created_at: datetime


class CoverageGapRead(BaseModel):
    """Opening-hour, missing-keyholder, or sick-uncovered staffing gap (FR-010)."""

    local_date: date
    gap_start: str = Field(examples=["10:00"])
    gap_end: str = Field(examples=["12:00"])
    gap_type: CoverageGapTypeEnum
    reason_da: str


class EmployeeNormSummary(BaseModel):
    """Per-employee planned hours vs. contract norm and estimated pay (Wave 2 US-08)."""

    employee_id: UUID
    full_name: str
    contract_weekly_hours: float
    planned_net_hours: float
    estimated_base_pay_dkk: float
    estimated_supplements_dkk: float
    estimated_gross_pay_dkk: float


class ScheduleBudgetSummary(BaseModel):
    """Aggregate estimated wage cost & norm summary for a schedule (Wave 2 US-08)."""

    total_planned_hours: float
    total_base_pay_dkk: float
    total_supplements_dkk: float
    total_gross_pay_dkk: float
    weekly_wage_budget_dkk: float | None = None
    employees: list[EmployeeNormSummary]


class ShiftRead(BaseModel):
    """Shift response DTO with GDPR-safe colleague projection and draft warnings."""

    id: UUID
    schedule_id: UUID
    shift_type_id: UUID
    shift_type_code: str
    shift_type_name_da: str
    color_hex: str
    employee: EmployeeColleagueSummary | None = None
    local_date: date
    starts_at: datetime
    ends_at: datetime
    break_minutes: int
    open_status: ShiftOpenStatusEnum
    is_sick_reported: bool
    notes: str | None = None
    co_workers: list[EmployeeColleagueSummary] = Field(default_factory=list)
    warnings: list[ComplianceWarning] = Field(default_factory=list)
    pending_confirmation_id: UUID | None = None
    version: int


class ShiftChangeConfirmationRead(BaseModel):
    """Employee accept/decline confirmation request for overrides or <4w edits."""

    id: UUID
    shift_id: UUID
    employee_id: UUID
    reason_type: ShiftChangeReasonEnum
    override_id: UUID | None = None
    previous_starts_at: datetime | None = None
    previous_ends_at: datetime | None = None
    new_starts_at: datetime
    new_ends_at: datetime
    status: ShiftChangeStatusEnum
    employee_note: str | None = None
    responded_at: datetime | None = None
    created_at: datetime


class ShiftChangeConfirmationRespondRequest(BaseModel):
    """Employee response payload to accept or decline a shift-change confirmation."""

    model_config = ConfigDict(extra="forbid")

    decision: ShiftChangeDecisionEnum
    note: str | None = None

    @field_validator("note")
    @classmethod
    def _clean_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None


class ScheduleDetail(ScheduleSummary):
    """Full schedule detail with shifts, coverage gaps, warnings, and manager overlays."""

    shifts: list[ShiftRead]
    coverage_gaps: list[CoverageGapRead]
    warnings: list[ComplianceWarning]
    unavailability: list[UnavailabilityRead] = Field(default_factory=list)
    budget_summary: ScheduleBudgetSummary | None = None


class ScheduleValidateResponse(BaseModel):
    """Real-time compliance & coverage-gap validation report (US-05)."""

    schedule_id: UUID
    is_valid: bool
    warnings: list[ComplianceWarning]
    coverage_gaps: list[CoverageGapRead]


class ScheduleAutoFillRequest(BaseModel):
    """Optional request payload for POST /api/v1/schedules/{schedule_id}/auto-fill."""

    model_config = ConfigDict(extra="forbid")

    strategy: Literal["FILL_GAPS", "REPLACE_DRAFT"] = Field(
        default="FILL_GAPS",
        description=(
            "FILL_GAPS preserves existing assigned shifts and fills remaining gaps; "
            "REPLACE_DRAFT clears and regenerates the entire draft schedule (FR-033)."
        ),
    )


class ScheduleAutoFillResponse(BaseModel):
    """Response payload for POST /api/v1/schedules/{schedule_id}/auto-fill (FR-033)."""

    schedule: ScheduleDetail
    created_shifts_count: int
    reassigned_shifts_count: int
    unresolved_issues_da: list[str]
    summary_da: str


class SchedulePublishRequest(BaseModel):
    """Optional override payload for POST /api/v1/schedules/{schedule_id}/publish."""

    model_config = ConfigDict(extra="forbid")

    override: OverrideInput | None = None


class ShiftUpsertRequest(BaseModel):
    """Request payload for creating or editing a shift (Butikschef only)."""

    model_config = ConfigDict(extra="forbid")

    shift_type_id: UUID
    employee_id: UUID | None = None
    starts_at: datetime
    ends_at: datetime
    break_minutes: int = Field(ge=0, le=239)
    notes: str | None = None
    override: OverrideInput | None = None

    @field_validator("notes")
    @classmethod
    def _clean_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None

    @model_validator(mode="after")
    def _validate_interval(self) -> ShiftUpsertRequest:
        if self.ends_at <= self.starts_at:
            raise ValueError("Sluttidspunktet skal ligge efter starttidspunktet.")
        return self


class VacationConflictError(BaseModel):
    """HTTP `409 Conflict` payload when approving a vacation overlaps existing shifts."""

    code: str = Field(examples=["VACATION_SHIFT_CONFLICT"])
    detail: str = Field(
        examples=[
            "Ferieønsket overlapper eksisterende vagter. "
            "Bekræft for at fjerne tildelingen på disse vagter."
        ]
    )
    conflicting_shifts: list[ShiftRead]
