"""Pydantic v2 DTOs for shift swaps, handovers & open-shift claims (T068, US-10, US-11).

Layer 1 (presentation) ONLY: matches `contracts/openapi.yaml` verbatim.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from bodyshift.presentation.schemas.common import ComplianceWarning, OverrideInput
from bodyshift.presentation.schemas.employees import EmployeeColleagueSummary
from bodyshift.presentation.schemas.schedules import ShiftRead


class SwapRequestTypeEnum(StrEnum):
    """Supported swap/handover/claim workflow types."""

    DIRECT_SWAP_1_TO_1 = "DIRECT_SWAP_1_TO_1"
    DIRECT_HANDOVER = "DIRECT_HANDOVER"
    OPEN_SHIFT_CLAIM = "OPEN_SHIFT_CLAIM"
    SICK_SHIFT_CLAIM = "SICK_SHIFT_CLAIM"


class SwapRequestStatusEnum(StrEnum):
    """Lifecycle states of a swap or open-shift claim request (FR-020)."""

    AFVENTER_KOLLEGA = "AFVENTER_KOLLEGA"
    AFVENTER_CHEF = "AFVENTER_CHEF"
    GODKENDT = "GODKENDT"
    AFVIST_KOLLEGA = "AFVIST_KOLLEGA"
    AFVIST_CHEF = "AFVIST_CHEF"
    UDLOEBET = "UDLOEBET"
    ANNULLERET = "ANNULLERET"


class ColleagueDecisionEnum(StrEnum):
    """Decision submitted by target colleague on a direct swap/handover."""

    ACCEPTER = "ACCEPTER"
    AFVIS = "AFVIS"


class SwapManagerDecisionEnum(StrEnum):
    """Decision submitted by Butikschef on a pending swap/claim (US-11)."""

    GODKEND = "GODKEND"
    AFVIS = "AFVIS"


class EligibleColleagueRead(BaseModel):
    """GDPR-safe colleague candidate with pre-validated eligibility & Danish reasons."""

    employee: EmployeeColleagueSummary
    is_eligible: bool
    ineligible_reasons_da: list[str] = Field(default_factory=list)


class OpenShiftRead(BaseModel):
    """Open shift (`Ledige vagter`) entry with caller eligibility & Danish reasons."""

    shift: ShiftRead
    is_eligible: bool
    ineligible_reasons_da: list[str] = Field(default_factory=list)


class SwapRequestCreate(BaseModel):
    """Request payload for `POST /api/v1/swap-requests`."""

    model_config = ConfigDict(extra="forbid")

    request_type: SwapRequestTypeEnum
    source_shift_id: UUID
    counter_shift_id: UUID | None = None
    target_employee_id: UUID | None = None
    note: str | None = None

    @field_validator("note")
    @classmethod
    def _clean_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None


class ColleagueResponseRequest(BaseModel):
    """Request payload for `POST /api/v1/swap-requests/{swap_id}/colleague-response`."""

    model_config = ConfigDict(extra="forbid")

    decision: ColleagueDecisionEnum


class SwapDecisionRequest(BaseModel):
    """Request payload for `POST /api/v1/swap-requests/{swap_id}/manager-decision`."""

    model_config = ConfigDict(extra="forbid")

    decision: SwapManagerDecisionEnum
    override: OverrideInput | None = None


class SwapRequestRead(BaseModel):
    """Response DTO for swap and open-shift claim requests with live status."""

    id: UUID
    request_type: SwapRequestTypeEnum
    source_shift_id: UUID
    counter_shift_id: UUID | None = None
    requester_id: UUID
    target_employee_id: UUID
    status: SwapRequestStatusEnum
    note: str | None = None
    expires_at: datetime
    compliance_warnings: list[ComplianceWarning] = Field(default_factory=list)
    colleague_responded_at: datetime | None = None
    reviewed_by: UUID | None = None
    reviewed_at: datetime | None = None
    created_at: datetime
