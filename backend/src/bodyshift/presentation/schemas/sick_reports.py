"""Pydantic DTOs for acute sickness reports (T078, US-12, FR-022).

Mirrors `SickReportCreate`, `SickReportReviewRequest`, and `SickReportRead`
in `specs/001-bodyshift-mvp/contracts/openapi.yaml`.
GDPR invariant: `note` is strictly restricted to the reporting employee and
Butikschef and is never projected to unrelated colleagues.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from bodyshift.presentation.schemas.planning import UnavailabilityRead
from bodyshift.presentation.schemas.schedules import ShiftRead


class SickReportStatusEnum(StrEnum):
    AFVENTER_CHEF = "AFVENTER_CHEF"
    GODKENDT = "GODKENDT"
    AFVIST = "AFVIST"


class SickReportReviewDecisionEnum(StrEnum):
    GODKEND = "GODKEND"
    AFVIS = "AFVIS"


class SickReportCreate(BaseModel):
    """Request payload for submitting acute sickness on one or more shifts."""

    model_config = ConfigDict(extra="forbid")

    shift_ids: list[UUID] = Field(
        min_length=1,
        description=(
            "One or more upcoming or in-progress shift IDs (before ends_at) "
            "covered by the acute sick report (FR-022)."
        ),
    )
    employee_id: UUID | None = Field(
        default=None,
        description=(
            "Optional for Butikschef registering an approved sick report directly "
            "on an employee's behalf; ignored/forced to caller for Butiksmedarbejder."
        ),
    )
    note: str | None = None


class SickReportReviewRequest(BaseModel):
    """Manager approval or rejection decision for a sick report (FR-022)."""

    model_config = ConfigDict(extra="forbid")

    decision: SickReportReviewDecisionEnum


class SickReportRead(BaseModel):
    """Sick-report response DTO (GDPR: `note` only visible to owner & Butikschef)."""

    id: UUID
    shift_id: UUID
    employee_id: UUID
    employee_name: str | None = None
    status: SickReportStatusEnum
    note: str | None = Field(
        default=None,
        description="Visible ONLY to the reporting employee and Butikschef (GDPR health privacy).",
    )
    reviewed_by: UUID | None = None
    reviewed_at: datetime | None = None
    released_as_open_at: datetime | None = None
    released_by: UUID | None = None
    reported_at: datetime
    eligible_colleagues_notified: int | None = Field(
        default=None,
        description=(
            "Number of eligible colleagues immediately notified when the sick shift "
            "was auto-released as 'Ledig grundet Sygdom' (T162)."
        ),
    )


class SickShiftReleaseResponse(BaseModel):
    """Response DTO for 1-click sick shift release as 'Ledig grundet Sygdom' (US-13)."""

    sick_report: SickReportRead
    shift: ShiftRead
    notified_employee_ids: list[UUID]


class TeamAbsenceCalendarResponse(BaseModel):
    """Consolidated team absence calendar returned by `GET /api/v1/unavailability/calendar`."""

    unavailability_records: list[UnavailabilityRead]
    sick_reports: list[SickReportRead]
    keyholder_overlap_dates: list[date]
