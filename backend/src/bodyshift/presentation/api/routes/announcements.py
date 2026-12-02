"""Operations announcement board REST routes (`/api/v1/announcements`, T096, US-15).

Layer 1 (presentation) ONLY: delegates targeting, read-receipt tracking, and real-time
notification/WebSocket fan-out to `AnnouncementService`.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, status

from bodyshift.business.models import AnnouncementItem, AuthenticatedUser, ColleagueSummary
from bodyshift.business.services.announcement_service import AnnouncementService
from bodyshift.presentation.deps import (
    get_announcement_service,
    require_active_password,
    require_manager,
)
from bodyshift.presentation.schemas.announcements import (
    AnnouncementCreate,
    AnnouncementRead,
    AnnouncementReadReceipt,
    AnnouncementTargetAudienceEnum,
)
from bodyshift.presentation.schemas.common import CompetencyEnum, ErrorResponse, RoleEnum
from bodyshift.presentation.schemas.employees import EmployeeColleagueSummary

router = APIRouter(prefix="/announcements", tags=["announcements"])


def _to_colleague_dto(member: ColleagueSummary) -> EmployeeColleagueSummary:
    return EmployeeColleagueSummary(
        id=member.id,
        full_name=member.full_name,
        role=RoleEnum(member.role),
        competencies=[CompetencyEnum(c) for c in member.competencies],
        is_active=member.is_active,
    )


def _to_announcement_dto(item: AnnouncementItem) -> AnnouncementRead:
    return AnnouncementRead(
        id=item.id,
        title=item.title,
        body=item.body,
        target_audience=AnnouncementTargetAudienceEnum(item.target_audience),
        author_id=item.author_id,
        author_name=item.author_name,
        is_read_by_me=item.is_read_by_me,
        read_by=[
            AnnouncementReadReceipt(
                employee=_to_colleague_dto(receipt.employee),
                read_at=receipt.read_at,
            )
            for receipt in item.read_by
        ],
        unread_by=[_to_colleague_dto(emp) for emp in item.unread_by],
        created_at=item.created_at,
    )


@router.get(
    "",
    response_model=list[AnnouncementRead],
    summary=(
        "List operations announcements visible to caller "
        "(Butikschef also sees full read/unread receipt roster, US-15)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def list_announcements(
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: AnnouncementService = Depends(get_announcement_service),
) -> list[AnnouncementRead]:
    return [_to_announcement_dto(item) for item in service.list_announcements(current_user)]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=AnnouncementRead,
    summary=(
        "Publish official announcement to all staff or competency group "
        "(Butikschef only, US-15)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def create_announcement(
    payload: AnnouncementCreate,
    current_user: AuthenticatedUser = Depends(require_manager),
    service: AnnouncementService = Depends(get_announcement_service),
) -> AnnouncementRead:
    created = service.create_announcement(
        current_user,
        title=payload.title,
        body=payload.body,
        target_audience=payload.target_audience.value,
    )
    return _to_announcement_dto(created)


@router.post(
    "/{announcement_id}/read",
    response_model=AnnouncementRead,
    summary="Record employee read receipt for announcement (idempotent, US-15)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden"},
        404: {"model": ErrorResponse, "description": "Announcement not found"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def mark_announcement_read(
    announcement_id: UUID,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: AnnouncementService = Depends(get_announcement_service),
) -> AnnouncementRead:
    updated = service.mark_as_read(current_user, announcement_id)
    return _to_announcement_dto(updated)
