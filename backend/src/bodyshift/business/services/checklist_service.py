"""Shift checklist & handover-note service (T130, US-17, FR-028).

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Implements `FR-028`:
- *Butikschef* (and only *Butikschef*) defines/replaces shift-type checklist templates
- Assigned employees (on published shifts) and *Butikschef* view & toggle checklist items
  (strictly operational/informational — never blocks clock-out)
- Timestamped handover notes visible to *Butikschef* and to subsequent shifts on the same
  business day as well as the next open business day's shift crew (skipping closed weekdays
  and closed Danish public holidays via `danish_holidays.get_effective_store_hours`).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from uuid import UUID

from bodyshift.business.exceptions import (
    BodyShiftError,
    DatabaseUnavailableError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from bodyshift.business.models import (
    AuthenticatedUser,
    ChecklistItemStatus,
    ChecklistTemplateItem,
    HandoverNoteItem,
    StoreOpeningHour,
)
from bodyshift.business.rules.danish_holidays import get_effective_store_hours
from bodyshift.data.db import (
    CheckViolationError,
    DataError,
    DataUnavailableError,
    ForeignKeyViolationError,
)
from bodyshift.data.records import (
    ChecklistCompletionRecord,
    ChecklistTemplateItemRecord,
    HandoverNoteRecord,
    ShiftRecord,
)
from bodyshift.data.uow import UnitOfWork, UnitOfWorkFactory

_MAX_CLOSED_SCAN_DAYS = 14


def _to_template_item(record: ChecklistTemplateItemRecord) -> ChecklistTemplateItem:
    return ChecklistTemplateItem(
        id=record.id,
        shift_type_id=record.shift_type_id,
        item_text_da=record.item_text_da,
        sort_order=record.sort_order,
    )


def _to_handover_note_item(record: HandoverNoteRecord) -> HandoverNoteItem:
    return HandoverNoteItem(
        id=record.id,
        shift_id=record.shift_id,
        local_date=record.local_date,
        author_id=record.author_id,
        author_name=record.author_name or "Ukendt medarbejder",
        note_body=record.note_body,
        created_at=record.created_at,
    )


def _merge_checklist_statuses(
    templates: Sequence[ChecklistTemplateItemRecord],
    completions: Sequence[ChecklistCompletionRecord],
) -> list[ChecklistItemStatus]:
    completions_by_item = {c.checklist_item_id: c for c in completions}
    result: list[ChecklistItemStatus] = []
    for tpl in templates:
        comp = completions_by_item.get(tpl.id)
        result.append(
            ChecklistItemStatus(
                checklist_item_id=tpl.id,
                item_text_da=tpl.item_text_da,
                sort_order=tpl.sort_order,
                is_completed=comp is not None,
                completed_by_name=comp.completed_by_name if comp is not None else None,
                completed_at=comp.completed_at if comp is not None else None,
            )
        )
    return result


def _load_opening_hours_map(uow: UnitOfWork) -> dict[int, StoreOpeningHour]:
    return {
        row.weekday: StoreOpeningHour(
            weekday=row.weekday,
            is_open=row.is_open,
            opens_at=row.opens_at,
            closes_at=row.closes_at,
            closed_on_public_holidays=row.closed_on_public_holidays,
        )
        for row in uow.store_settings.get_opening_hours()
    }


def _find_previous_open_business_day(
    target_day: date,
    opening_hours: Mapping[int, StoreOpeningHour],
) -> date:
    """Walk backwards from `target_day` to locate the most recent open business day."""
    if not opening_hours:
        return target_day - timedelta(days=1)
    for offset in range(1, _MAX_CLOSED_SCAN_DAYS + 1):
        candidate = target_day - timedelta(days=offset)
        if get_effective_store_hours(candidate, opening_hours) is not None:
            return candidate
    return target_day - timedelta(days=1)


def _find_next_open_business_day(
    target_day: date,
    opening_hours: Mapping[int, StoreOpeningHour],
) -> date:
    """Walk forwards from `target_day` to locate the next open business day."""
    if not opening_hours:
        return target_day + timedelta(days=1)
    for offset in range(1, _MAX_CLOSED_SCAN_DAYS + 1):
        candidate = target_day + timedelta(days=offset)
        if get_effective_store_hours(candidate, opening_hours) is not None:
            return candidate
    return target_day + timedelta(days=1)


def _handover_visible_dates(
    target_day: date,
    opening_hours: Mapping[int, StoreOpeningHour],
) -> list[date]:
    """Return every date from the previous open business day through `target_day` inclusive.

    This ensures shifts on `target_day` see:
    - All handover notes written earlier on the same business day (`target_day`), AND
    - All handover notes written on the previous open business day (skipping closed weekdays
      and closed Danish public holidays such as Sunday or Easter/Christmas holidays).
    """
    prev_open = _find_previous_open_business_day(target_day, opening_hours)
    days: list[date] = []
    cur = prev_open
    while cur <= target_day:
        days.append(cur)
        cur += timedelta(days=1)
    return days


class ChecklistService:
    """Use-case service for shift-type checklist templates, completions & handover notes."""

    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    def _require_shift_access(
        self,
        uow: UnitOfWork,
        caller: AuthenticatedUser,
        shift_id: UUID,
        *,
        allow_next_crew_read: bool = False,
        opening_hours: Mapping[int, StoreOpeningHour] | None = None,
    ) -> ShiftRecord:
        shift = uow.schedules.get_shift(shift_id)
        if shift is None:
            raise NotFoundError("Vagten blev ikke fundet.")

        if caller.role == "BUTIKSCHEF":
            return shift

        schedule = uow.schedules.get_schedule(shift.schedule_id)
        if schedule is None or schedule.status != "UDGIVET":
            raise ForbiddenError("Du har kun adgang til udgivne vagter.")

        if shift.employee_id == caller.id:
            return shift

        if allow_next_crew_read:
            hours = opening_hours if opening_hours is not None else _load_opening_hours_map(uow)
            next_open = _find_next_open_business_day(shift.local_date, hours)
            allowed_dates = {shift.local_date, next_open}
            caller_shifts = uow.schedules.list_published_shifts_for_employee(caller.id)
            if any(s.local_date in allowed_dates for s in caller_shifts):
                return shift

        raise ForbiddenError("Du har kun adgang til dine egne vagter.")

    def list_checklist_templates(
        self,
        caller: AuthenticatedUser,
        shift_type_id: UUID,
    ) -> list[ChecklistTemplateItem]:
        """Return ordered checklist template items for `shift_type_id`."""
        _ = caller
        try:
            with self._uow_factory() as uow:
                shift_type = uow.store_settings.get_shift_type(shift_type_id)
                if shift_type is None:
                    raise NotFoundError("Vagttypen blev ikke fundet.")
                rows = uow.checklists.list_templates_for_shift_type(shift_type_id)
                return [_to_template_item(row) for row in rows]
        except BodyShiftError:
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def replace_checklist_templates(
        self,
        manager: AuthenticatedUser,
        shift_type_id: UUID,
        items: Sequence[tuple[str, int]],
    ) -> list[ChecklistTemplateItem]:
        """Atomically replace checklist template items for a shift type (Butikschef only)."""
        if manager.role != "BUTIKSCHEF":
            raise ForbiddenError("Kun butikschefen må redigere tjeklisteskabeloner.")

        cleaned_items: list[tuple[str, int]] = []
        for raw_text, sort_order in items:
            text = raw_text.strip()
            if not text:
                raise ValidationError("Tjeklistepunktet må ikke være tomt.")
            if sort_order < 0:
                raise ValidationError("Rækkefølgen for et tjeklistepunkt skal være mindst 0.")
            cleaned_items.append((text, int(sort_order)))

        try:
            with self._uow_factory() as uow:
                shift_type = uow.store_settings.get_shift_type(shift_type_id)
                if shift_type is None:
                    raise NotFoundError("Vagttypen blev ikke fundet.")
                rows = uow.checklists.replace_templates_for_shift_type(
                    shift_type_id,
                    cleaned_items,
                )
                return [_to_template_item(row) for row in rows]
        except BodyShiftError:
            raise
        except (CheckViolationError, ValueError) as exc:
            raise ValidationError("Ugyldige tjeklistepunkter.") from exc
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Vagttypen blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def get_shift_checklist(
        self,
        caller: AuthenticatedUser,
        shift_id: UUID,
    ) -> list[ChecklistItemStatus]:
        """Return ordered shift-type checklist items paired with completion status."""
        try:
            with self._uow_factory() as uow:
                shift = self._require_shift_access(uow, caller, shift_id)
                templates = uow.checklists.list_templates_for_shift_type(shift.shift_type_id)
                completions = uow.checklists.list_completions_for_shift(shift.id)
                return _merge_checklist_statuses(templates, completions)
        except BodyShiftError:
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def toggle_shift_checklist_item(
        self,
        caller: AuthenticatedUser,
        shift_id: UUID,
        *,
        checklist_item_id: UUID,
        completed: bool,
    ) -> list[ChecklistItemStatus]:
        """Toggle completion of one checklist item on `shift_id` (informational, never blocks)."""
        try:
            with self._uow_factory() as uow:
                shift = self._require_shift_access(uow, caller, shift_id)
                item = uow.checklists.get_template_item(checklist_item_id)
                if item is None or item.shift_type_id != shift.shift_type_id:
                    raise NotFoundError(
                        "Tjeklistepunktet blev ikke fundet for denne vagttype."
                    )
                uow.checklists.toggle_completion(
                    shift.id,
                    checklist_item_id,
                    completed=completed,
                    completed_by=caller.id,
                )
                templates = uow.checklists.list_templates_for_shift_type(shift.shift_type_id)
                completions = uow.checklists.list_completions_for_shift(shift.id)
                return _merge_checklist_statuses(templates, completions)
        except BodyShiftError:
            raise
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Tjeklistepunktet blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def list_handover_notes(
        self,
        caller: AuthenticatedUser,
        shift_id: UUID,
    ) -> list[HandoverNoteItem]:
        """List handover notes for `shift_id`, its business day, and the previous open day."""
        try:
            with self._uow_factory() as uow:
                opening_hours = _load_opening_hours_map(uow)
                shift = self._require_shift_access(
                    uow,
                    caller,
                    shift_id,
                    allow_next_crew_read=True,
                    opening_hours=opening_hours,
                )
                visible_dates = _handover_visible_dates(shift.local_date, opening_hours)
                records = uow.checklists.list_handover_notes_for_date_or_shift(
                    shift_id=shift.id,
                    local_dates=visible_dates,
                )
                return [_to_handover_note_item(rec) for rec in records]
        except BodyShiftError:
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def create_handover_note(
        self,
        caller: AuthenticatedUser,
        shift_id: UUID,
        *,
        note_body: str,
    ) -> HandoverNoteItem:
        """Create a timestamped handover note on `shift_id` for the next shift crew."""
        cleaned = note_body.strip()
        if not cleaned:
            raise ValidationError("Overleveringsnoten må ikke være tom.")
        if len(cleaned) > 1000:
            raise ValidationError("Overleveringsnoten må højst indeholde 1000 tegn.")

        try:
            with self._uow_factory() as uow:
                shift = self._require_shift_access(uow, caller, shift_id)
                record = uow.checklists.create_handover_note(
                    shift_id=shift.id,
                    local_date=shift.local_date,
                    author_id=caller.id,
                    note_body=cleaned,
                )
                return _to_handover_note_item(record)
        except BodyShiftError:
            raise
        except (CheckViolationError, ValueError) as exc:
            raise ValidationError(
                "Overleveringsnoten skal være mellem 1 og 1000 tegn."
            ) from exc
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Vagten blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc
