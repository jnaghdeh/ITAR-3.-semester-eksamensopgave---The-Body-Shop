"""Pydantic v2 DTOs for digital time tracking, deviations & time control (T106, US-18/19).

Layer 1 (presentation) ONLY: matches `specs/001-bodyshift-mvp/contracts/openapi.yaml` verbatim.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class TimeEntryStatusEnum(StrEnum):
    """Lifecycle status of an employee time entry."""

    REGISTRERET = "REGISTRERET"
    AFVENTER_GODKENDELSE = "AFVENTER_GODKENDELSE"
    GODKENDT = "GODKENDT"
    AFVIST_RETUR = "AFVIST_RETUR"


class ApprovalSourceEnum(StrEnum):
    """Origin of approval on a `GODKENDT` time entry."""

    AUTO_WITHIN_5M = "AUTO_WITHIN_5M"
    MANAGER_APPROVED = "MANAGER_APPROVED"


class TimeEntryApproveDecisionEnum(StrEnum):
    """Manager decision on a time entry in time control (`US-19`)."""

    GODKEND = "GODKEND"
    RETURNER = "RETURNER"


class ClockInRequest(BaseModel):
    """Optional request payload for `POST /api/v1/time-entries/clock-in`."""

    model_config = ConfigDict(extra="forbid")

    shift_id: UUID | None = None


class ClockOutRequest(BaseModel):
    """Optional request payload for `POST /api/v1/time-entries/{entry_id}/clock-out`."""

    model_config = ConfigDict(extra="forbid")

    break_minutes: int | None = Field(default=None, ge=0, le=239)


class DeviationSubmitRequest(BaseModel):
    """Request payload for `POST /api/v1/time-entries/{entry_id}/deviation` (`FR-030`)."""

    model_config = ConfigDict(extra="forbid")

    requested_clock_in_at: datetime
    requested_clock_out_at: datetime
    break_minutes: int | None = Field(default=None, ge=0, le=239)
    deviation_comment: str = Field(min_length=3)

    @field_validator("deviation_comment")
    @classmethod
    def _validate_non_blank_comment(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Afvigelseskommentar skal indeholde mindst 3 tegn.")
        return cleaned

    @model_validator(mode="after")
    def _validate_interval(self) -> DeviationSubmitRequest:
        if self.requested_clock_out_at <= self.requested_clock_in_at:
            raise ValueError("Anmodet sluttidspunkt skal ligge efter starttidspunktet.")
        return self


class TimeEntryApproveRequest(BaseModel):
    """Request payload for `POST /api/v1/time-entries/{entry_id}/approve` (`US-19`)."""

    model_config = ConfigDict(extra="forbid")

    decision: TimeEntryApproveDecisionEnum
    adjusted_clock_in_at: datetime | None = None
    adjusted_clock_out_at: datetime | None = None
    adjusted_break_minutes: int | None = Field(default=None, ge=0, le=239)
    manager_note: str | None = None

    @field_validator("manager_note")
    @classmethod
    def _clean_manager_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None


class TimeEntryRead(BaseModel):
    """Persisted employee time entry response DTO."""

    id: UUID
    employee_id: UUID
    shift_id: UUID | None = None
    pay_period: str = Field(examples=["2026-12"])
    clock_in_at: datetime
    clock_out_at: datetime | None = None
    break_minutes: int
    requested_clock_in_at: datetime | None = None
    requested_clock_out_at: datetime | None = None
    deviation_comment: str | None = None
    manager_note: str | None = None
    status: TimeEntryStatusEnum
    approval_source: ApprovalSourceEnum | None = None
    approved_by: UUID | None = None
    approved_at: datetime | None = None


class TimeEntrySupplementBreakdown(BaseModel):
    """Per-entry supplement and gross-pay breakdown (`US-19`)."""

    normal_hours: float
    evening_hours: float
    saturday_hours: float
    sunday_holiday_hours: float
    total_net_hours: float
    supplements_dkk: float
    gross_pay_dkk: float


class TimeEntryDetailWithSupplements(TimeEntryRead):
    """Time entry enriched with planned shift context and optional supplement breakdown."""

    employee_name: str | None = None
    planned_starts_at: datetime | None = None
    planned_ends_at: datetime | None = None
    planned_break_minutes: int | None = None
    supplements: TimeEntrySupplementBreakdown | None = None
    break_warning_da: str | None = None


class TimeControlPeriodResponse(BaseModel):
    """Pay-period overview returned by `GET /api/v1/time-entries?period=YYYY-MM`."""

    pay_period: str = Field(examples=["2026-12"])
    entries: list[TimeEntryDetailWithSupplements]
    can_export_payroll: bool
    blocking_count: int


class PayrollBlockingEntry(BaseModel):
    """Unresolved time entry blocking `salary.dk` payroll CSV export (`FR-032`)."""

    entry_id: UUID
    employee_id: UUID
    employee_name: str
    local_date: date
    clock_in_at: datetime
    status: TimeEntryStatusEnum
    reason_da: str


class PayrollExportBlockedError(BaseModel):
    """HTTP `409 Conflict` payload when unresolved time entries block payroll export."""

    code: str = Field(examples=["PAYROLL_EXPORT_BLOCKED"])
    detail: str
    blocking_entries: list[PayrollBlockingEntry]
