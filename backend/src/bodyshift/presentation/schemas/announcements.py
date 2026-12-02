"""Pydantic v2 DTOs for `/api/v1/announcements` matching contracts/openapi.yaml (T094, US-15).

Layer 1 (presentation) ONLY: zero imports from bodyshift.data.
GDPR invariant (FR-005): read receipts and unread rosters project staff exclusively via
`EmployeeColleagueSummary` (zero phone numbers, base hourly wages, or email addresses).
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from bodyshift.presentation.schemas.employees import EmployeeColleagueSummary


class AnnouncementTargetAudienceEnum(StrEnum):
    """Canonical target audience values matching `announcements.target_audience`."""

    ALL = "ALL"
    AABNE_LUKKEANSVARLIG = "AABNE_LUKKEANSVARLIG"
    ERFAREN = "ERFAREN"
    NYANSAT = "NYANSAT"


class AnnouncementCreate(BaseModel):
    """Request payload for `POST /api/v1/announcements` (Butikschef only)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=5000)
    target_audience: AnnouncementTargetAudienceEnum

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Overskrift må ikke være tom.")
        return cleaned

    @field_validator("body")
    @classmethod
    def _clean_body(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Beskedtekst må ikke være tom.")
        return cleaned


class AnnouncementReadReceipt(BaseModel):
    """Single employee read receipt for an official store announcement."""

    employee: EmployeeColleagueSummary
    read_at: datetime


class AnnouncementRead(BaseModel):
    """Official store announcement with per-user read flag and manager read/unread roster."""

    id: UUID
    title: str
    body: str
    target_audience: AnnouncementTargetAudienceEnum
    author_id: UUID
    author_name: str
    is_read_by_me: bool
    read_by: list[AnnouncementReadReceipt] = Field(
        default_factory=list,
        description="Populated for Butikschef only.",
    )
    unread_by: list[EmployeeColleagueSummary] = Field(
        default_factory=list,
        description="Populated for Butikschef only.",
    )
    created_at: datetime
