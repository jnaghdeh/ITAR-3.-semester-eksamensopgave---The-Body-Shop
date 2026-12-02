"""Operations announcement board & read-receipt service (T095, US-15, FR-025).

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Handles:
- Manager-only publishing (`BUTIKSCHEF`) targeted to `ALL` or a competency group
  (`AABNE_LUKKEANSVARLIG`, `ERFAREN`, `NYANSAT`)
- Persisting `ANNOUNCEMENT` notifications for active targeted recipients and emitting
  post-commit `announcement.published` WebSocket events strictly to targeted staff
  (and active managers)
- Idempotent per-employee read receipts via *"Markér som læst"*
- Manager read/unread roster calculation per `FR-025`:
  - `unread_by`: active targeted employees created on or before publication time
    (excluding author, deactivated employees, post-publication hires, and readers)
  - `read_by`: all recorded read receipts (including post-publication hires and
    preserved historical receipts of deactivated employees)
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from bodyshift.business.exceptions import (
    BodyShiftError,
    DatabaseUnavailableError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from bodyshift.business.models import (
    AnnouncementItem,
    AnnouncementReadReceiptItem,
    AuthenticatedUser,
    ColleagueSummary,
    NotificationInput,
)
from bodyshift.business.services.notification_service import NotificationService
from bodyshift.data.db import (
    CheckViolationError,
    DataError,
    DataUnavailableError,
    ForeignKeyViolationError,
)
from bodyshift.data.records import (
    AnnouncementReadReceiptRecord,
    AnnouncementRecord,
    EmployeeRecord,
)
from bodyshift.data.repositories.announcement_repo import VALID_TARGET_AUDIENCES
from bodyshift.data.uow import UnitOfWorkFactory

MANAGER_ROLE = "BUTIKSCHEF"
MAX_TITLE_LENGTH = 200
MAX_BODY_LENGTH = 5000
NOTIFICATION_PREVIEW_LENGTH = 160

AUDIENCE_LABELS_DA: dict[str, str] = {
    "ALL": "Alle ansatte",
    "AABNE_LUKKEANSVARLIG": "Åbne-/lukkeansvarlige",
    "ERFAREN": "Erfarne medarbejdere",
    "NYANSAT": "Nyansatte",
}


def _to_colleague_summary(record: EmployeeRecord) -> ColleagueSummary:
    return ColleagueSummary(
        id=record.id,
        full_name=record.full_name,
        role=record.role,
        competencies=record.competencies,
        is_active=record.is_active,
    )


def _employee_matches_audience(employee: EmployeeRecord, target_audience: str) -> bool:
    if target_audience == "ALL":
        return True
    return target_audience in employee.competencies


def _truncate_preview(text: str, max_len: int = NOTIFICATION_PREVIEW_LENGTH) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= max_len:
        return collapsed
    return f"{collapsed[: max_len - 1].rstrip()}…"


def _build_announcement_item(
    announcement: AnnouncementRecord,
    receipts: Sequence[AnnouncementReadReceiptRecord],
    *,
    actor: AuthenticatedUser,
    employees_by_id: dict[UUID, EmployeeRecord] | None = None,
) -> AnnouncementItem:
    receipt_ids = {rec.employee_id for rec in receipts}
    author_name = announcement.author_name or ""
    if not author_name and employees_by_id is not None:
        author = employees_by_id.get(announcement.author_id)
        if author is not None:
            author_name = author.full_name

    is_manager = actor.role == MANAGER_ROLE
    is_read_by_me = (actor.id in receipt_ids) or (actor.id == announcement.author_id)

    if not is_manager or employees_by_id is None:
        return AnnouncementItem(
            id=announcement.id,
            title=announcement.title,
            body=announcement.body,
            target_audience=announcement.target_audience,
            author_id=announcement.author_id,
            author_name=author_name,
            is_read_by_me=is_read_by_me,
            read_by=(),
            unread_by=(),
            created_at=announcement.created_at,
        )

    read_items: list[AnnouncementReadReceiptItem] = []
    for rec in receipts:
        emp = employees_by_id.get(rec.employee_id)
        if emp is None:
            continue
        read_items.append(
            AnnouncementReadReceiptItem(
                employee=_to_colleague_summary(emp),
                read_at=rec.read_at,
            )
        )
    read_items.sort(key=lambda item: (item.read_at, item.employee.full_name.lower()))

    unread_items: list[ColleagueSummary] = []
    for emp in employees_by_id.values():
        if not emp.is_active:
            continue
        if emp.id == announcement.author_id:
            continue
        if emp.id in receipt_ids:
            continue
        if emp.created_at > announcement.created_at:
            continue
        if not _employee_matches_audience(emp, announcement.target_audience):
            continue
        unread_items.append(_to_colleague_summary(emp))
    unread_items.sort(key=lambda item: (item.full_name.lower(), str(item.id)))

    return AnnouncementItem(
        id=announcement.id,
        title=announcement.title,
        body=announcement.body,
        target_audience=announcement.target_audience,
        author_id=announcement.author_id,
        author_name=author_name,
        is_read_by_me=is_read_by_me,
        read_by=tuple(read_items),
        unread_by=tuple(unread_items),
        created_at=announcement.created_at,
    )


class AnnouncementService:
    """Business workflows for the dedicated operations announcement board (`US-15`)."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        notification_service: NotificationService,
    ) -> None:
        self._uow_factory = uow_factory
        self._notification_service = notification_service

    def list_announcements(self, actor: AuthenticatedUser) -> list[AnnouncementItem]:
        """List announcements visible to `actor` (managers receive full read/unread rosters)."""
        try:
            with self._uow_factory() as uow:
                if actor.role == MANAGER_ROLE:
                    rows_with_receipts = uow.announcements.list_all_with_receipts()
                    all_employees = uow.employees.list_all_with_competencies()
                    employees_by_id = {emp.id: emp for emp in all_employees}
                    return [
                        _build_announcement_item(
                            announcement,
                            receipts,
                            actor=actor,
                            employees_by_id=employees_by_id,
                        )
                        for announcement, receipts in rows_with_receipts
                    ]

                visible = uow.announcements.list_visible_for_employee(actor.id)
                receipts_by_id = uow.announcements.list_receipts_for_announcements(
                    [item.id for item in visible]
                )
                return [
                    _build_announcement_item(
                        announcement,
                        receipts_by_id.get(announcement.id, []),
                        actor=actor,
                        employees_by_id=None,
                    )
                    for announcement in visible
                ]
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def create_announcement(
        self,
        actor: AuthenticatedUser,
        *,
        title: str,
        body: str,
        target_audience: str,
    ) -> AnnouncementItem:
        """Publish an official announcement (Butikschef only), notify & broadcast via WS."""
        if actor.role != MANAGER_ROLE:
            raise ForbiddenError("Kun butikschefen kan udgive officielle driftsopslag.")

        cleaned_title = title.strip()
        cleaned_body = body.strip()
        if not cleaned_title or len(cleaned_title) > MAX_TITLE_LENGTH:
            raise ValidationError(
                f"Overskrift skal være mellem 1 og {MAX_TITLE_LENGTH} tegn."
            )
        if not cleaned_body or len(cleaned_body) > MAX_BODY_LENGTH:
            raise ValidationError(
                f"Beskedtekst skal være mellem 1 og {MAX_BODY_LENGTH} tegn."
            )
        if target_audience not in VALID_TARGET_AUDIENCES:
            raise ValidationError("Ugyldig målgruppe for driftsopslag.")

        try:
            with self._uow_factory() as uow:
                created = uow.announcements.create_announcement(
                    title=cleaned_title,
                    body=cleaned_body,
                    target_audience=target_audience,
                    author_id=actor.id,
                )
                all_employees = uow.employees.list_all_with_competencies()
                employees_by_id = {emp.id: emp for emp in all_employees}

                targeted_active = [
                    emp
                    for emp in all_employees
                    if emp.is_active and _employee_matches_audience(emp, target_audience)
                ]
                notification_recipients = [
                    emp for emp in targeted_active if emp.id != actor.id
                ]
                ws_recipient_ids = list(
                    dict.fromkeys(
                        [emp.id for emp in targeted_active]
                        + [
                            emp.id
                            for emp in all_employees
                            if emp.is_active and emp.role == MANAGER_ROLE
                        ]
                    )
                )

                preview = _truncate_preview(cleaned_body)
                notif_title = _truncate_preview(f"Nyt driftsopslag: {cleaned_title}", 120)
                persisted_notifications = self._notification_service.persist_in_uow(
                    uow,
                    [
                        NotificationInput(
                            recipient_id=emp.id,
                            category="ANNOUNCEMENT",
                            title_da=notif_title,
                            body_da=preview,
                            link_path="/opslagstavle",
                        )
                        for emp in notification_recipients
                    ],
                )

                result = _build_announcement_item(
                    created,
                    [],
                    actor=actor,
                    employees_by_id=employees_by_id,
                )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        except CheckViolationError as exc:
            raise ValidationError("Ugyldigt driftsopslag.") from exc
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Forfatteren blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        # Post-commit real-time delivery (notification.created + announcement.published)
        self._notification_service.dispatch_notifications(persisted_notifications)
        self._notification_service.emit_realtime_event(
            "announcement.published",
            ws_recipient_ids,
            {
                "id": str(result.id),
                "title": result.title,
                "target_audience": result.target_audience,
                "author_id": str(result.author_id),
                "author_name": result.author_name,
                "created_at": result.created_at.isoformat(),
            },
        )
        return result

    def mark_as_read(
        self,
        actor: AuthenticatedUser,
        announcement_id: UUID,
    ) -> AnnouncementItem:
        """Idempotently record a read receipt for `actor` via *"Markér som læst"*."""
        try:
            with self._uow_factory() as uow:
                announcement = uow.announcements.get_announcement(announcement_id)
                if announcement is None:
                    raise NotFoundError("Driftsopslaget blev ikke fundet.")

                if actor.role != MANAGER_ROLE:
                    caller_record = uow.employees.get_by_id(actor.id)
                    if caller_record is None:
                        raise NotFoundError("Medarbejderen blev ikke fundet.")
                    if not _employee_matches_audience(
                        caller_record,
                        announcement.target_audience,
                    ):
                        raise ForbiddenError(
                            "Du er ikke i målgruppen for dette driftsopslag.",
                            code="FORBIDDEN_AUDIENCE",
                        )

                uow.announcements.record_read_receipt(announcement_id, actor.id)
                receipts_map = uow.announcements.list_receipts_for_announcements(
                    [announcement_id]
                )
                receipts = receipts_map.get(announcement_id, [])

                if actor.role == MANAGER_ROLE:
                    all_employees = uow.employees.list_all_with_competencies()
                    employees_by_id = {emp.id: emp for emp in all_employees}
                else:
                    employees_by_id = None

                return _build_announcement_item(
                    announcement,
                    receipts,
                    actor=actor,
                    employees_by_id=employees_by_id,
                )
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Driftsopslaget blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc
