"""Pydantic v2 DTOs for shift checklists and handover notes (T129, US-17, FR-028).

Layer 1 (presentation) ONLY: zero imports from `bodyshift.data`.
Matches `specs/001-bodyshift-mvp/contracts/openapi.yaml` verbatim.
"""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ChecklistTemplateItemInput(BaseModel):
    """Single ordered checklist template task submitted by Butikschef."""

    model_config = ConfigDict(extra="forbid")

    item_text_da: str = Field(min_length=1)
    sort_order: int = Field(ge=0)

    @field_validator("item_text_da")
    @classmethod
    def _clean_item_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Tjeklistepunktet må ikke være tomt.")
        return cleaned


class ChecklistTemplateItemRead(BaseModel):
    """Persisted checklist template item bound to a shift type."""

    id: UUID
    shift_type_id: UUID
    item_text_da: str
    sort_order: int


class ChecklistTemplateReplaceRequest(BaseModel):
    """Atomic replacement payload for shift-type checklist templates."""

    model_config = ConfigDict(extra="forbid")

    items: list[ChecklistTemplateItemInput]


class ChecklistItemStatusRead(BaseModel):
    """Shift-level checklist item with live completion status and completer name."""

    checklist_item_id: UUID
    item_text_da: str
    sort_order: int
    is_completed: bool
    completed_by_name: str | None = None
    completed_at: datetime | None = None


class ChecklistToggleRequest(BaseModel):
    """Toggle payload for `POST /api/v1/shifts/{shift_id}/checklist`."""

    model_config = ConfigDict(extra="forbid")

    checklist_item_id: UUID
    completed: bool


class HandoverNoteCreate(BaseModel):
    """Request payload for `POST /api/v1/shifts/{shift_id}/handover-notes`."""

    model_config = ConfigDict(extra="forbid")

    note_body: str = Field(min_length=1, max_length=1000)

    @field_validator("note_body")
    @classmethod
    def _clean_note_body(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Overleveringsnoten må ikke være tom.")
        if len(cleaned) > 1000:
            raise ValueError("Overleveringsnoten må højst indeholde 1000 tegn.")
        return cleaned


class HandoverNoteRead(BaseModel):
    """Timestamped shift handover note with author name."""

    id: UUID
    shift_id: UUID
    local_date: date
    author_id: UUID
    author_name: str
    note_body: str
    created_at: datetime
