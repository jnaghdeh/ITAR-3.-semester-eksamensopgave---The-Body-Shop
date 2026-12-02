"""Reusable 1/2/4-week shift template REST routes (`/api/v1/templates`, T121, US-08).

Layer 1 (presentation) ONLY: delegates template persistence, projection into `KLADDE`
schedules, deactivated-assignee notices, and immediate compliance validation to `TemplateService`.
"""

from __future__ import annotations

from typing import Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status

from bodyshift.business.models import (
    AuthenticatedUser,
    ShiftTemplateData,
)
from bodyshift.business.services.template_service import TemplateService
from bodyshift.presentation.api.routes.schedules import (
    _to_gap_dto,
    _to_warning_dto,
    to_shift_dto,
)
from bodyshift.presentation.deps import get_template_service, require_manager
from bodyshift.presentation.schemas.common import ErrorResponse
from bodyshift.presentation.schemas.templates import (
    ShiftTemplateApplyRequest,
    ShiftTemplateApplyResponse,
    ShiftTemplateCreateFromSchedule,
    ShiftTemplateItemRead,
    ShiftTemplateRead,
)

router = APIRouter(prefix="/templates", tags=["templates"])


def _to_template_dto(item: ShiftTemplateData) -> ShiftTemplateRead:
    return ShiftTemplateRead(
        id=item.id,
        name=item.name,
        weeks_count=cast(Literal[1, 2, 4], item.weeks_count),
        created_by=item.created_by,
        created_at=item.created_at,
        items=[
            ShiftTemplateItemRead(
                id=slot.id,
                week_offset=slot.week_offset,
                weekday=slot.weekday,
                shift_type_id=slot.shift_type_id,
                employee_id=slot.employee_id,
                start_time=slot.start_time.strftime("%H:%M"),
                end_time=slot.end_time.strftime("%H:%M"),
                break_minutes=slot.break_minutes,
            )
            for slot in item.items
        ],
    )


@router.get(
    "",
    response_model=list[ShiftTemplateRead],
    summary="List saved 1/2/4-week shift templates (Butikschef only, US-08 — Wave 2)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (Butikschef only)"},
    },
)
def list_templates(
    current_user: AuthenticatedUser = Depends(require_manager),
    service: TemplateService = Depends(get_template_service),
) -> list[ShiftTemplateRead]:
    return [_to_template_dto(item) for item in service.list_templates(current_user)]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ShiftTemplateRead,
    summary="Save schedule week(s) as reusable 1/2/4-week template (Butikschef only, US-08)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (Butikschef only)"},
        404: {"model": ErrorResponse, "description": "Source schedule not found"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def create_template(
    payload: ShiftTemplateCreateFromSchedule,
    current_user: AuthenticatedUser = Depends(require_manager),
    service: TemplateService = Depends(get_template_service),
) -> ShiftTemplateRead:
    created = service.save_template_from_schedule(
        current_user,
        name=payload.name,
        source_schedule_id=payload.source_schedule_id,
        weeks_count=payload.weeks_count,
    )
    return _to_template_dto(created)


@router.delete(
    "/{template_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete saved shift template (Butikschef only, US-08 — Wave 2)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (Butikschef only)"},
        404: {"model": ErrorResponse, "description": "Template not found"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def delete_template(
    template_id: UUID,
    current_user: AuthenticatedUser = Depends(require_manager),
    service: TemplateService = Depends(get_template_service),
) -> Response:
    service.delete_template(current_user, template_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{template_id}/apply",
    status_code=status.HTTP_201_CREATED,
    response_model=ShiftTemplateApplyResponse,
    summary=(
        "Apply saved template into target KLADDE schedule with immediate rule and "
        "availability checks (Butikschef only, US-08 — Wave 2)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (Butikschef only)"},
        404: {"model": ErrorResponse, "description": "Template or target schedule not found"},
        409: {"model": ErrorResponse, "description": "Target schedule is not in KLADDE status"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def apply_template(
    template_id: UUID,
    payload: ShiftTemplateApplyRequest,
    current_user: AuthenticatedUser = Depends(require_manager),
    service: TemplateService = Depends(get_template_service),
) -> ShiftTemplateApplyResponse:
    result = service.apply_template_to_draft(
        current_user,
        template_id,
        target_schedule_id=payload.target_schedule_id,
        start_date=payload.start_date,
        mode=payload.mode,
    )
    return ShiftTemplateApplyResponse(
        created_shifts=[to_shift_dto(s) for s in result.created_shifts],
        warnings=[_to_warning_dto(w) for w in result.warnings],
        coverage_gaps=[_to_gap_dto(g) for g in result.coverage_gaps],
        deactivated_assignee_notices_da=list(result.deactivated_assignee_notices_da),
    )
