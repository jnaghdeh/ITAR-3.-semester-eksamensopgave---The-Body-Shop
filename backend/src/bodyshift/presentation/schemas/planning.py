"""Pydantic v2 DTOs for planning periods and unavailability records (T034, US-03).

Layer 1 (presentation) ONLY: zero imports from bodyshift.data.
Matches specs/001-bodyshift-mvp/contracts/openapi.yaml verbatim.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class PlanningPeriodStatusEnum(StrEnum):
    """Lifecycle states of a store planning period."""

    OPEN_FOR_WISHES = "OPEN_FOR_WISHES"
    LOCKED = "LOCKED"
    PUBLISHED = "PUBLISHED"


class UnavailabilityTypeEnum(StrEnum):
    """Category of employee absence/availability wish."""

    UTILGAENGELIGHED = "UTILGAENGELIGHED"
    FERIEOENSKE = "FERIEOENSKE"


class UnavailabilityStatusEnum(StrEnum):
    """Approval/registration state of an unavailability or vacation record."""

    REGISTRERET = "REGISTRERET"
    AFVENTER = "AFVENTER"
    GODKENDT = "GODKENDT"
    AFVIST = "AFVIST"


class UnavailabilityReviewDecisionEnum(StrEnum):
    """Manager decision on a vacation wish (`US-09`, FR-017)."""

    GODKEND = "GODKEND"
    AFVIS = "AFVIS"


class PlanningPeriodCreate(BaseModel):
    """Request payload for POST /api/v1/planning-periods (Butikschef only)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, examples=["December 2026"])
    start_date: date
    end_date: date
    wish_deadline_at: datetime

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Navnet på planlægningsperioden skal indeholde mindst 2 tegn.")
        return cleaned

    @model_validator(mode="after")
    def _validate_date_range(self) -> PlanningPeriodCreate:
        if self.end_date < self.start_date:
            raise ValueError("Slutdato skal være samme dag som eller efter startdato.")
        return self


class PlanningPeriodRead(BaseModel):
    """Response DTO for a planning period and its wish submission deadline."""

    id: UUID
    name: str
    start_date: date
    end_date: date
    wish_deadline_at: datetime
    status: PlanningPeriodStatusEnum
    created_by: UUID
    created_at: datetime


class UnavailabilityCreate(BaseModel):
    """Request payload for POST /api/v1/unavailability."""

    model_config = ConfigDict(extra="forbid")

    employee_id: UUID | None = Field(
        default=None,
        description=(
            "Optional for Butikschef recording agreed late changes on an employee's behalf; "
            "ignored/forced to caller for Butiksmedarbejder."
        ),
    )
    planning_period_id: UUID | None = None
    record_type: UnavailabilityTypeEnum
    starts_at: datetime
    ends_at: datetime
    note: str | None = None

    @field_validator("note")
    @classmethod
    def _clean_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None

    @model_validator(mode="after")
    def _validate_interval(self) -> UnavailabilityCreate:
        if self.ends_at <= self.starts_at:
            raise ValueError("Sluttidspunktet skal ligge efter starttidspunktet.")
        return self


class UnavailabilityUpdate(BaseModel):
    """Partial update payload for PATCH /api/v1/unavailability/{record_id}."""

    model_config = ConfigDict(extra="forbid")

    record_type: UnavailabilityTypeEnum | None = Field(
        default=None,
        json_schema_extra={"x-non-nullable": True},
    )
    starts_at: datetime | None = Field(
        default=None,
        json_schema_extra={"x-non-nullable": True},
    )
    ends_at: datetime | None = Field(
        default=None,
        json_schema_extra={"x-non-nullable": True},
    )
    note: str | None = None

    @field_validator("note")
    @classmethod
    def _clean_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None

    @model_validator(mode="after")
    def _validate_partial_fields(self) -> UnavailabilityUpdate:
        for field_name in ("record_type", "starts_at", "ends_at"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"Feltet '{field_name}' må ikke være null.")
        if (
            self.starts_at is not None
            and self.ends_at is not None
            and self.ends_at <= self.starts_at
        ):
            raise ValueError("Sluttidspunktet skal ligge efter starttidspunktet.")
        return self


class UnavailabilityRead(BaseModel):
    """Response DTO for an unavailability interval or vacation wish."""

    id: UUID
    employee_id: UUID
    employee_name: str | None = None
    planning_period_id: UUID | None = None
    record_type: UnavailabilityTypeEnum
    starts_at: datetime
    ends_at: datetime
    status: UnavailabilityStatusEnum
    note: str | None = None
    recorded_by: UUID
    reviewed_by: UUID | None = None
    reviewed_at: datetime | None = None
    created_at: datetime


class UnavailabilityReviewRequest(BaseModel):
    """Request payload for `POST /api/v1/unavailability/{record_id}/review` (`US-09`)."""

    model_config = ConfigDict(extra="forbid")

    decision: UnavailabilityReviewDecisionEnum
    note: str | None = None
    confirm_unassign_conflicting_shifts: bool = Field(
        default=False,
        description=(
            "Must be true when approving a vacation wish that overlaps existing "
            "draft or published shifts (FR-017)."
        ),
    )

    @field_validator("note")
    @classmethod
    def _clean_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None
