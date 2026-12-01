"""Shared Pydantic v2 DTOs and enums matching specs/001-bodyshift-mvp/contracts/openapi.yaml.

Layer 1 (presentation) ONLY: zero imports from bodyshift.data.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ErrorResponse(BaseModel):
    """Standard Danish JSON error response envelope."""

    code: str
    detail: str = Field(description="User-facing explanation in Danish.")


class HealthResponse(BaseModel):
    """Response payload for GET /api/v1/health."""

    status: str = Field(examples=["ok"])
    database: str = Field(examples=["connected"])


class RoleEnum(StrEnum):
    """Internal BodyShift user roles (Constitution Principle II)."""

    BUTIKSCHEF = "BUTIKSCHEF"
    BUTIKSMEDARBEJDER = "BUTIKSMEDARBEJDER"


class CompetencyEnum(StrEnum):
    """Store competency tags evaluated by the compliance engine."""

    AABNE_LUKKEANSVARLIG = "AABNE_LUKKEANSVARLIG"
    ERFAREN = "ERFAREN"
    NYANSAT = "NYANSAT"


class RuleCodeEnum(StrEnum):
    """Canonical rule identifiers from the 7-rule Danish compliance engine (FR-011)."""

    REST_11H = "REST_11H"
    WEEKLY_DAY_OFF = "WEEKLY_DAY_OFF"
    MAX_48H_AVG = "MAX_48H_AVG"
    MANDATORY_BREAK_6H = "MANDATORY_BREAK_6H"
    SHIFT_CONFLICT = "SHIFT_CONFLICT"
    KEYHOLDER_COVERAGE = "KEYHOLDER_COVERAGE"
    NYANSAT_SUPERVISION = "NYANSAT_SUPERVISION"


class SeverityEnum(StrEnum):
    """Severity level for compliance rule findings."""

    BLOCKING = "BLOCKING"
    WARNING = "WARNING"


class ComplianceWarning(BaseModel):
    """Structured Danish rule warning returned on compliance conflicts or draft notices."""

    rule_code: RuleCodeEnum
    severity: SeverityEnum
    employee_id: UUID | None = None
    local_date: date | None = None
    message_da: str = Field(
        examples=[
            "Brud på 11-timers reglen – kun 9,5 timers hvile mellem "
            "lukkevagt fredag og åbnevagt lørdag."
        ]
    )
    can_override: bool = Field(
        description=(
            "True only for Butikschef with mandatory written justification; "
            "always False for overlapping shifts (double-booking, FR-011.5 / FR-012)."
        )
    )


class ComplianceConflictError(BaseModel):
    """HTTP 409 Conflict payload emitted when compliance rules block an action."""

    code: str = Field(default="COMPLIANCE_VIOLATION", examples=["COMPLIANCE_VIOLATION"])
    detail: str = Field(
        default="Handlingen blev blokeret pga. regel- eller kompetencebrud.",
        examples=["Handlingen blev blokeret pga. regel- eller kompetencebrud."],
    )
    warnings: list[ComplianceWarning]


class OverrideInput(BaseModel):
    """Manager-only emergency override payload logged immutably to compliance_overrides."""

    model_config = ConfigDict(extra="forbid")

    override_confirmed: bool
    justification: str = Field(
        min_length=5,
        examples=["Akut nødbemanding ved pludselig sygdom aftalt med medarbejderen."],
    )

    @field_validator("justification")
    @classmethod
    def _must_have_non_whitespace_chars(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 5:
            raise ValueError(
                "Begrundelse for nød-override skal indeholde mindst 5 tegn."
            )
        return cleaned
