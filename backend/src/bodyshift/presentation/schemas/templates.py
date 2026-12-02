"""Pydantic v2 DTOs for reusable 1/2/4-week shift templates (T119, US-08).

Layer 1 (presentation) ONLY: matches `specs/001-bodyshift-mvp/contracts/openapi.yaml` verbatim.
Re-exports `EmployeeNormSummary` and `ScheduleBudgetSummary` from `schemas/schedules.py`.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from bodyshift.presentation.schemas.common import ComplianceWarning
from bodyshift.presentation.schemas.schedules import (
    CoverageGapRead,
    EmployeeNormSummary,
    ScheduleBudgetSummary,
    ShiftRead,
)

__all__ = [
    "EmployeeNormSummary",
    "ScheduleBudgetSummary",
    "ShiftTemplateApplyRequest",
    "ShiftTemplateApplyResponse",
    "ShiftTemplateCreateFromSchedule",
    "ShiftTemplateItemRead",
    "ShiftTemplateRead",
]


class ShiftTemplateItemRead(BaseModel):
    """Single reusable shift slot stored inside a 1/2/4-week shift template."""

    id: UUID
    week_offset: int = Field(ge=0, le=3)
    weekday: int = Field(ge=0, le=6)
    shift_type_id: UUID
    employee_id: UUID | None = None
    start_time: str = Field(examples=["10:00"])
    end_time: str = Field(examples=["16:00"])
    break_minutes: int


class ShiftTemplateCreateFromSchedule(BaseModel):
    """Payload for `POST /api/v1/templates` saving an existing schedule as a template."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=150)
    source_schedule_id: UUID
    weeks_count: Literal[1, 2, 4]

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Skabelonnavn skal indeholde mindst 2 tegn.")
        return cleaned


class ShiftTemplateApplyRequest(BaseModel):
    """Payload for `POST /api/v1/templates/{template_id}/apply` into a draft schedule."""

    model_config = ConfigDict(extra="forbid")

    target_schedule_id: UUID
    start_date: date
    mode: Literal["merge", "replace"] = Field(
        default="merge",
        description=(
            "Defaults to 'merge' alongside existing draft shifts; "
            "'replace' replaces existing draft shifts in the target date range (FR-016)."
        ),
    )


class ShiftTemplateRead(BaseModel):
    """Saved 1/2/4-week shift template with all shift items."""

    id: UUID
    name: str
    weeks_count: Literal[1, 2, 4]
    created_by: UUID
    created_at: datetime
    items: list[ShiftTemplateItemRead]


class ShiftTemplateApplyResponse(BaseModel):
    """Result of applying a saved template into a `KLADDE` schedule."""

    created_shifts: list[ShiftRead]
    warnings: list[ComplianceWarning]
    coverage_gaps: list[CoverageGapRead]
    deactivated_assignee_notices_da: list[str]
