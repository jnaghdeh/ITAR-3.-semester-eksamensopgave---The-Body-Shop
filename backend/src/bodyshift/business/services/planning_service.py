"""Planning period & unavailability service (T035, US-03, FR-007 & FR-008).

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Enforces:
- Opening planning periods with deadline notifications (`CRITICAL_SHIFT`) to active staff
- Employee self-service submission, edits, and withdrawal before `wish_deadline_at`
- Server-side `403 DEADLINE_PASSED` rejection for `BUTIKSMEDARBEJDER` whenever either the
  linked `planning_period_id` OR any overlapping `planning_period` has passed its deadline
  (preventing `planning_period_id=NULL` bypass)
- Manager on-behalf entry, edits, and deletion anytime (`recorded_by = manager_id`).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from bodyshift.business.exceptions import (
    BodyShiftError,
    DatabaseUnavailableError,
    ForbiddenError,
    NotFoundError,
    VacationShiftConflictError,
    ValidationError,
)
from bodyshift.business.models import (
    AuthenticatedUser,
    NotificationInput,
    NotificationItem,
    PlanningPeriod,
    SickReportItem,
    TeamAbsenceCalendarData,
    UnavailabilityItem,
)
from bodyshift.business.services.notification_service import NotificationService
from bodyshift.business.services.schedule_service import _enrich_shift
from bodyshift.data.db import (
    CheckViolationError,
    DataError,
    DataUnavailableError,
    ForeignKeyViolationError,
)
from bodyshift.data.records import (
    PlanningPeriodRecord,
    SickReportRecord,
    UnavailabilityRecord,
)
from bodyshift.data.uow import UnitOfWork, UnitOfWorkFactory

_UNSET: Any = object()

VALID_RECORD_TYPES = frozenset({"UTILGAENGELIGHED", "FERIEOENSKE"})
VALID_REVIEW_DECISIONS = frozenset({"GODKEND", "AFVIS"})
KEYHOLDER_COMPETENCY = "AABNE_LUKKEANSVARLIG"

DEADLINE_LOCKED_MSG_DA = (
    "Deadlinen for indmelding af utilgængelighed i denne planlægningsperiode er udløbet. "
    "Kontakt venligst butikschefen direkte ved behov for ændringer."
)

_DANISH_MONTH_ABBR = {
    1: "jan.",
    2: "feb.",
    3: "mar.",
    4: "apr.",
    5: "maj",
    6: "jun.",
    7: "jul.",
    8: "aug.",
    9: "sep.",
    10: "okt.",
    11: "nov.",
    12: "dec.",
}


def _format_danish_deadline(dt: datetime, tz: ZoneInfo) -> str:
    local_dt = dt.astimezone(tz)
    month_name = _DANISH_MONTH_ABBR[local_dt.month]
    return f"{local_dt.day}. {month_name} {local_dt.year} kl. {local_dt.strftime('%H:%M')}"


def _effective_period_status(record: PlanningPeriodRecord, now: datetime) -> str:
    if record.status == "OPEN_FOR_WISHES" and record.wish_deadline_at <= now:
        return "LOCKED"
    return record.status


def _to_period(record: PlanningPeriodRecord, now: datetime) -> PlanningPeriod:
    return PlanningPeriod(
        id=record.id,
        name=record.name,
        start_date=record.start_date,
        end_date=record.end_date,
        wish_deadline_at=record.wish_deadline_at,
        status=_effective_period_status(record, now),
        created_by=record.created_by,
        created_at=record.created_at,
    )


def _to_unavailability(record: UnavailabilityRecord) -> UnavailabilityItem:
    return UnavailabilityItem(
        id=record.id,
        employee_id=record.employee_id,
        employee_name=record.employee_name,
        planning_period_id=record.planning_period_id,
        record_type=record.record_type,
        starts_at=record.starts_at,
        ends_at=record.ends_at,
        status=record.status,
        note=record.note,
        recorded_by=record.recorded_by,
        reviewed_by=record.reviewed_by,
        reviewed_at=record.reviewed_at,
        created_at=record.created_at,
    )


def _to_sick_report_item(
    record: SickReportRecord,
    *,
    employee_name: str | None = None,
) -> SickReportItem:
    return SickReportItem(
        id=record.id,
        shift_id=record.shift_id,
        employee_id=record.employee_id,
        employee_name=record.employee_name or employee_name,
        status=record.status,
        note=record.note,
        reviewed_by=record.reviewed_by,
        reviewed_at=record.reviewed_at,
        released_as_open_at=record.released_as_open_at,
        released_by=record.released_by,
        reported_at=record.reported_at,
    )


def _covered_local_dates(
    starts_at: datetime,
    ends_at: datetime,
    tz: ZoneInfo,
) -> list[date]:
    """Return every local calendar date covered by `[starts_at, ends_at)` in `tz`."""
    start_local = starts_at.astimezone(tz)
    end_local = (ends_at - timedelta(microseconds=1)).astimezone(tz)
    first_day = start_local.date()
    last_day = max(first_day, end_local.date())
    days: list[date] = []
    cur = first_day
    while cur <= last_day:
        days.append(cur)
        cur += timedelta(days=1)
    return days


def _default_status_for_type(record_type: str, *, is_manager: bool = False) -> str:
    if record_type == "UTILGAENGELIGHED" and is_manager:
        return "REGISTRERET"
    return "AFVENTER"


class PlanningService:
    """Use-case service for planning periods and unavailability/vacation wishes (US-03)."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        notification_service: NotificationService,
        *,
        store_timezone: str = "Europe/Copenhagen",
    ) -> None:
        self._uow_factory = uow_factory
        self._notification_service = notification_service
        self._tz = ZoneInfo(store_timezone)

    def _normalize_to_utc(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=self._tz).astimezone(UTC)
        return value.astimezone(UTC)

    def _interval_local_dates(self, starts_at: datetime, ends_at: datetime) -> tuple[date, date]:
        local_start = starts_at.astimezone(self._tz).date()
        inclusive_end = (ends_at - timedelta(microseconds=1)).astimezone(self._tz).date()
        return local_start, max(local_start, inclusive_end)

    def _assert_employee_deadline_open(
        self,
        uow: UnitOfWork,
        *,
        planning_period_id: UUID | None,
        starts_at: datetime,
        ends_at: datetime,
        now: datetime,
    ) -> None:
        if planning_period_id is not None:
            linked = uow.planning.get_period(planning_period_id)
            if linked is None:
                raise NotFoundError("Planlægningsperioden blev ikke fundet.")
            if linked.status != "OPEN_FOR_WISHES" or linked.wish_deadline_at <= now:
                raise ForbiddenError(DEADLINE_LOCKED_MSG_DA, code="DEADLINE_PASSED")

        local_start, local_end = self._interval_local_dates(starts_at, ends_at)
        overlapping = uow.planning.list_overlapping_periods(local_start, local_end)
        for period in overlapping:
            if period.status != "OPEN_FOR_WISHES" or period.wish_deadline_at <= now:
                raise ForbiddenError(DEADLINE_LOCKED_MSG_DA, code="DEADLINE_PASSED")

    def list_periods(self) -> list[PlanningPeriod]:
        """Return all planning periods ordered newest first."""
        now = datetime.now(UTC)
        try:
            with self._uow_factory() as uow:
                records = uow.planning.list_periods()
                return [_to_period(rec, now) for rec in records]
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def create_period(
        self,
        *,
        name: str,
        start_date: date,
        end_date: date,
        wish_deadline_at: datetime,
        manager_id: UUID,
    ) -> PlanningPeriod:
        """Open a planning period and notify all active staff of the wish deadline (FR-007)."""
        clean_name = name.strip()
        if len(clean_name) < 2:
            raise ValidationError("Navnet på planlægningsperioden skal indeholde mindst 2 tegn.")
        if end_date < start_date:
            raise ValidationError("Slutdato skal være samme dag som eller efter startdato.")

        deadline_utc = self._normalize_to_utc(wish_deadline_at)
        now = datetime.now(UTC)
        initial_status = "OPEN_FOR_WISHES" if deadline_utc > now else "LOCKED"
        deadline_da = _format_danish_deadline(deadline_utc, self._tz)

        try:
            with self._uow_factory() as uow:
                created = uow.planning.create_period(
                    name=clean_name,
                    start_date=start_date,
                    end_date=end_date,
                    wish_deadline_at=deadline_utc,
                    created_by=manager_id,
                    status=initial_status,
                )
                active_employees = [
                    emp
                    for emp in uow.employees.list_all_with_competencies()
                    if emp.is_active
                ]
                notification_inputs = [
                    NotificationInput(
                        recipient_id=emp.id,
                        category="CRITICAL_SHIFT",
                        title_da=f"Ny planlægningsperiode: {created.name}",
                        body_da=(
                            f"Indmeld utilgængelighed og ferieønsker for {created.name} "
                            f"senest {deadline_da}."
                        ),
                        link_path="/utilgaengelighed",
                    )
                    for emp in active_employees
                ]
                persisted_notifications = self._notification_service.persist_in_uow(
                    uow,
                    notification_inputs,
                )
                period = _to_period(created, now)
        except (ValidationError, NotFoundError):
            raise
        except CheckViolationError as exc:
            raise ValidationError("Ugyldige oplysninger for planlægningsperioden.") from exc
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Opretter blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        self._notification_service.dispatch_notifications(persisted_notifications)
        return period

    def list_unavailability(
        self,
        caller: AuthenticatedUser,
        *,
        planning_period_id: UUID | None = None,
    ) -> list[UnavailabilityItem]:
        """List unavailability records (all for Butikschef; own only for Butiksmedarbejder)."""
        target_employee_id = None if caller.role == "BUTIKSCHEF" else caller.id
        try:
            with self._uow_factory() as uow:
                records = uow.planning.list_unavailability(
                    employee_id=target_employee_id,
                    planning_period_id=planning_period_id,
                )
                return [_to_unavailability(rec) for rec in records]
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def create_unavailability(
        self,
        caller: AuthenticatedUser,
        *,
        employee_id: UUID | None = None,
        planning_period_id: UUID | None = None,
        record_type: str,
        starts_at: datetime,
        ends_at: datetime,
        note: str | None = None,
    ) -> UnavailabilityItem:
        """Create unavailability or vacation wish with server-side deadline guard for employees."""
        if record_type not in VALID_RECORD_TYPES:
            raise ValidationError("Ugyldig fraværstype. Vælg Utilgængelighed eller Ferieønske.")

        start_utc = self._normalize_to_utc(starts_at)
        end_utc = self._normalize_to_utc(ends_at)
        if end_utc <= start_utc:
            raise ValidationError("Sluttidspunktet skal ligge efter starttidspunktet.")

        clean_note = note.strip() if note is not None and note.strip() else None
        is_manager = caller.role == "BUTIKSCHEF"
        target_employee_id = (employee_id or caller.id) if is_manager else caller.id
        now = datetime.now(UTC)
        persisted_notifications: list[NotificationItem] = []

        start_str = start_utc.astimezone(self._tz).strftime("%d/%m/%Y")
        end_str = (
            (end_utc - timedelta(microseconds=1)).astimezone(self._tz).strftime("%d/%m/%Y")
        )
        period_label = start_str if start_str == end_str else f"{start_str}–{end_str}"

        try:
            with self._uow_factory() as uow:
                if is_manager:
                    if employee_id is not None and uow.employees.get_by_id(employee_id) is None:
                        raise NotFoundError("Medarbejderen blev ikke fundet.")
                    if (
                        planning_period_id is not None
                        and uow.planning.get_period(planning_period_id) is None
                    ):
                        raise NotFoundError("Planlægningsperioden blev ikke fundet.")
                else:
                    self._assert_employee_deadline_open(
                        uow,
                        planning_period_id=planning_period_id,
                        starts_at=start_utc,
                        ends_at=end_utc,
                        now=now,
                    )

                created = uow.planning.create_unavailability(
                    employee_id=target_employee_id,
                    planning_period_id=planning_period_id,
                    record_type=record_type,
                    starts_at=start_utc,
                    ends_at=end_utc,
                    status=_default_status_for_type(record_type, is_manager=is_manager),
                    note=clean_note,
                    recorded_by=caller.id,
                )

                if not is_manager:
                    active_managers = [
                        emp
                        for emp in uow.employees.list_all_with_competencies()
                        if emp.is_active and emp.role == "BUTIKSCHEF"
                    ]
                    if active_managers:
                        is_vacation = record_type == "FERIEOENSKE"
                        title_da = (
                            f"Nyt ferieønske fra {caller.full_name}"
                            if is_vacation
                            else f"Ny utilgængelighed fra {caller.full_name}"
                        )
                        body_da = (
                            f"{caller.full_name} har indsendt et ferieønske ({period_label}) "
                            "og afventer din godkendelse under Fraværsanmodning."
                            if is_vacation
                            else f"{caller.full_name} har meldt utilgængelighed ({period_label}) "
                            "og afventer din godkendelse under Fraværsanmodning."
                        )
                        persisted_notifications = self._notification_service.persist_in_uow(
                            uow,
                            [
                                NotificationInput(
                                    recipient_id=mgr.id,
                                    category="CRITICAL_SHIFT",
                                    title_da=title_da,
                                    body_da=body_da,
                                    link_path="/utilgaengelighed",
                                )
                                for mgr in active_managers
                            ],
                        )

                result = _to_unavailability(created)
        except (ForbiddenError, NotFoundError, ValidationError):
            raise
        except CheckViolationError as exc:
            raise ValidationError("Ugyldigt tidsrum eller type for utilgængelighed.") from exc
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Medarbejder eller planlægningsperiode blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        if persisted_notifications:
            self._notification_service.dispatch_notifications(persisted_notifications)
        return result

    def update_unavailability(
        self,
        caller: AuthenticatedUser,
        record_id: UUID,
        *,
        record_type: str | None = None,
        starts_at: datetime | None = None,
        ends_at: datetime | None = None,
        note: Any = _UNSET,
    ) -> UnavailabilityItem:
        """Edit an unavailability/vacation record (locked past deadline for employees)."""
        if record_type is not None and record_type not in VALID_RECORD_TYPES:
            raise ValidationError("Ugyldig fraværstype. Vælg Utilgængelighed eller Ferieønske.")

        is_manager = caller.role == "BUTIKSCHEF"
        now = datetime.now(UTC)

        clean_note: Any = _UNSET
        if note is not _UNSET:
            clean_note = note.strip() if isinstance(note, str) and note.strip() else None

        try:
            with self._uow_factory() as uow:
                existing = uow.planning.get_unavailability(record_id)
                if existing is None:
                    raise NotFoundError("Registreringen blev ikke fundet.")

                if not is_manager:
                    if existing.employee_id != caller.id:
                        raise ForbiddenError(
                            "Du kan kun redigere dine egne registreringer.",
                            code="FORBIDDEN_OWNERSHIP",
                        )
                    if existing.status in ("GODKENDT", "AFVIST"):
                        raise ForbiddenError(
                            "Registreringen er allerede behandlet af butikschefen. "
                            "Kontakt venligst butikschefen ved behov for ændringer.",
                            code="ALREADY_REVIEWED",
                        )

                eff_start = (
                    self._normalize_to_utc(starts_at)
                    if starts_at is not None
                    else existing.starts_at
                )
                eff_end = (
                    self._normalize_to_utc(ends_at)
                    if ends_at is not None
                    else existing.ends_at
                )
                if eff_end <= eff_start:
                    raise ValidationError("Sluttidspunktet skal ligge efter starttidspunktet.")

                if not is_manager:
                    # Enforce deadline lock on BOTH prior and proposed intervals
                    self._assert_employee_deadline_open(
                        uow,
                        planning_period_id=existing.planning_period_id,
                        starts_at=existing.starts_at,
                        ends_at=existing.ends_at,
                        now=now,
                    )
                    self._assert_employee_deadline_open(
                        uow,
                        planning_period_id=existing.planning_period_id,
                        starts_at=eff_start,
                        ends_at=eff_end,
                        now=now,
                    )

                next_status: str | None = None
                if (
                    record_type is not None
                    and record_type != existing.record_type
                    and existing.status in ("REGISTRERET", "AFVENTER")
                ):
                    next_status = _default_status_for_type(
                        record_type,
                        is_manager=is_manager,
                    )

                updated = uow.planning.update_unavailability(
                    record_id,
                    record_type=record_type,
                    starts_at=eff_start if starts_at is not None else None,
                    ends_at=eff_end if ends_at is not None else None,
                    status=next_status,
                    note=clean_note,
                )
                if updated is None:
                    raise NotFoundError("Registreringen blev ikke fundet.")
                return _to_unavailability(updated)
        except (ForbiddenError, NotFoundError, ValidationError):
            raise
        except CheckViolationError as exc:
            raise ValidationError("Ugyldigt tidsrum eller type for utilgængelighed.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def delete_unavailability(
        self,
        caller: AuthenticatedUser,
        record_id: UUID,
    ) -> None:
        """Withdraw an unavailability/vacation record (locked past deadline for employees)."""
        is_manager = caller.role == "BUTIKSCHEF"
        now = datetime.now(UTC)

        try:
            with self._uow_factory() as uow:
                existing = uow.planning.get_unavailability(record_id)
                if existing is None:
                    raise NotFoundError("Registreringen blev ikke fundet.")

                if not is_manager:
                    if existing.employee_id != caller.id:
                        raise ForbiddenError(
                            "Du kan kun trække dine egne registreringer tilbage.",
                            code="FORBIDDEN_OWNERSHIP",
                        )
                    if existing.status in ("GODKENDT", "AFVIST"):
                        raise ForbiddenError(
                            "Registreringen er allerede behandlet af butikschefen. "
                            "Kontakt venligst butikschefen ved behov for ændringer.",
                            code="ALREADY_REVIEWED",
                        )
                    self._assert_employee_deadline_open(
                        uow,
                        planning_period_id=existing.planning_period_id,
                        starts_at=existing.starts_at,
                        ends_at=existing.ends_at,
                        now=now,
                    )

                deleted = uow.planning.delete_unavailability(record_id)
                if not deleted:
                    raise NotFoundError("Registreringen blev ikke fundet.")
        except (ForbiddenError, NotFoundError):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def get_team_absence_calendar(
        self,
        caller: AuthenticatedUser,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> TeamAbsenceCalendarData:
        """Consolidated team absence calendar with keyholder-overlap flags (`US-09`)."""
        if caller.role != "BUTIKSCHEF":
            raise ForbiddenError()
        if start_date is not None and end_date is not None and end_date < start_date:
            raise ValidationError("Slutdato skal være samme dag som eller efter startdato.")

        window_start_utc = (
            datetime.combine(start_date, time.min, tzinfo=self._tz).astimezone(UTC)
            if start_date is not None
            else None
        )
        window_end_utc = (
            datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=self._tz).astimezone(
                UTC
            )
            if end_date is not None
            else None
        )

        try:
            with self._uow_factory() as uow:
                employees = {
                    emp.id: emp for emp in uow.employees.list_all_with_competencies()
                }
                keyholder_ids = {
                    emp.id
                    for emp in employees.values()
                    if KEYHOLDER_COMPETENCY in emp.competencies
                }
                active_keyholder_count = sum(
                    1
                    for emp in employees.values()
                    if emp.is_active and KEYHOLDER_COMPETENCY in emp.competencies
                )

                all_unavail = uow.planning.list_unavailability()
                filtered_unavail: list[UnavailabilityRecord] = []
                for rec in all_unavail:
                    if window_start_utc is not None and rec.ends_at <= window_start_utc:
                        continue
                    if window_end_utc is not None and rec.starts_at >= window_end_utc:
                        continue
                    filtered_unavail.append(rec)

                all_sick = uow.sick_reports.list_all_store()
                filtered_sick: list[SickReportItem] = []
                absent_keyholders_by_date: dict[date, set[UUID]] = defaultdict(set)

                for rec in filtered_unavail:
                    if rec.status == "AFVIST" or rec.employee_id not in keyholder_ids:
                        continue
                    for day in _covered_local_dates(rec.starts_at, rec.ends_at, self._tz):
                        if start_date is not None and day < start_date:
                            continue
                        if end_date is not None and day > end_date:
                            continue
                        absent_keyholders_by_date[day].add(rec.employee_id)

                for sr in all_sick:
                    shift = uow.schedules.get_shift(sr.shift_id)
                    if shift is not None:
                        if start_date is not None and shift.local_date < start_date:
                            continue
                        if end_date is not None and shift.local_date > end_date:
                            continue
                        if sr.status != "AFVIST" and sr.employee_id in keyholder_ids:
                            absent_keyholders_by_date[shift.local_date].add(sr.employee_id)
                    emp = employees.get(sr.employee_id)
                    filtered_sick.append(
                        _to_sick_report_item(
                            sr,
                            employee_name=emp.full_name if emp is not None else None,
                        )
                    )

                overlap_threshold = 2 if active_keyholder_count >= 2 else 1
                keyholder_overlap_dates = tuple(
                    sorted(
                        day
                        for day, absent_set in absent_keyholders_by_date.items()
                        if len(absent_set) >= overlap_threshold
                    )
                )

                return TeamAbsenceCalendarData(
                    unavailability_records=tuple(
                        _to_unavailability(rec) for rec in filtered_unavail
                    ),
                    sick_reports=tuple(filtered_sick),
                    keyholder_overlap_dates=keyholder_overlap_dates,
                )
        except BodyShiftError:
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def review_vacation_wish(
        self,
        manager: AuthenticatedUser,
        record_id: UUID,
        *,
        decision: str,
        note: str | None = None,
        confirm_unassign_conflicting_shifts: bool = False,
    ) -> UnavailabilityItem:
        """Approve or reject a vacation wish, unassigning conflicting shifts on confirmation."""
        if manager.role != "BUTIKSCHEF":
            raise ForbiddenError()

        normalized_decision = decision.strip().upper()
        if normalized_decision not in VALID_REVIEW_DECISIONS:
            raise ValidationError("Beslutning skal være enten 'GODKEND' eller 'AFVIS'.")

        cleaned_note = note.strip() if note else None
        if cleaned_note == "":
            cleaned_note = None

        now_utc = datetime.now(UTC)
        created_notifications: list[NotificationItem] = []
        ws_shift_updates: list[tuple[UUID, UUID]] = []

        try:
            with self._uow_factory() as uow:
                existing = uow.planning.get_unavailability(record_id)
                if existing is None:
                    raise NotFoundError("Fraværsregistreringen blev ikke fundet.")
                if existing.record_type not in VALID_RECORD_TYPES:
                    raise ValidationError(
                        "Kun ferieønsker og utilgængelighed kan godkendes eller afvises."
                    )

                is_vacation = existing.record_type == "FERIEOENSKE"
                noun_cap = "Ferieønske" if is_vacation else "Utilgængelighed"
                noun_poss = "Dit ferieønske" if is_vacation else "Din utilgængelighed"
                reason_noun = "godkendt ferie" if is_vacation else "godkendt utilgængelighed"

                start_str = existing.starts_at.astimezone(self._tz).strftime("%d/%m/%Y")
                end_str = (
                    (existing.ends_at - timedelta(microseconds=1))
                    .astimezone(self._tz)
                    .strftime("%d/%m/%Y")
                )
                period_label = start_str if start_str == end_str else f"{start_str}–{end_str}"

                if normalized_decision == "GODKEND":
                    overlapping_shifts = uow.schedules.list_shifts_in_window(
                        existing.starts_at,
                        existing.ends_at,
                        employee_id=existing.employee_id,
                    )
                    if overlapping_shifts and not confirm_unassign_conflicting_shifts:
                        shift_types = {
                            st.id: st for st in uow.store_settings.list_shift_types()
                        }
                        employees = {
                            emp.id: emp
                            for emp in uow.employees.list_all_with_competencies()
                        }
                        enriched = [
                            _enrich_shift(
                                s,
                                shift_types_by_id=shift_types,
                                employees_by_id=employees,
                                all_shifts=overlapping_shifts,
                                pending_confirmations_by_shift={},
                            )
                            for s in overlapping_shifts
                        ]
                        conflict_detail = (
                            "Ferieønsket overlapper eksisterende vagter. "
                            "Bekræft for at fjerne tildelingen på disse vagter."
                            if is_vacation
                            else "Utilgængeligheden overlapper eksisterende vagter. "
                            "Bekræft for at fjerne tildelingen på disse vagter."
                        )
                        raise VacationShiftConflictError(enriched, detail=conflict_detail)

                    # Confirmed: unassign overlapping draft & published shifts cleanly
                    for shift in overlapping_shifts:
                        schedule = uow.schedules.get_schedule(shift.schedule_id)
                        cancelled_swaps = uow.schedules.cancel_pending_swaps_for_shift(shift.id)
                        if cancelled_swaps:
                            notified_ids: set[UUID] = set()
                            for _swap_id, req_id, target_id in cancelled_swaps:
                                for uid in (req_id, target_id):
                                    if uid is not None and uid not in notified_ids:
                                        notified_ids.add(uid)
                            if notified_ids:
                                created_notifications.extend(
                                    self._notification_service.persist_in_uow(
                                        uow,
                                        [
                                            NotificationInput(
                                                recipient_id=uid,
                                                category="SWAP_AND_SICK",
                                                title_da=(
                                                    "Vagtbytte annulleret "
                                                    f"({shift.local_date.strftime('%d/%m/%Y')})"
                                                ),
                                                body_da=(
                                                    "Vagtbyttet blev annulleret, fordi "
                                                    f"vagten blev frigivet pga. {reason_noun}."
                                                ),
                                                link_path="/vagtbytte",
                                            )
                                            for uid in notified_ids
                                        ],
                                    )
                                )

                        if schedule is not None and schedule.status == "UDGIVET":
                            uow.schedules.create_tombstone(
                                shift_id=shift.id,
                                employee_id=existing.employee_id,
                                starts_at=shift.starts_at,
                                ends_at=shift.ends_at,
                                sequence=shift.version + 1,
                            )
                            ws_shift_updates.append((shift.id, shift.schedule_id))

                        uow.schedules.update_shift(
                            shift.id,
                            employee_id=None,
                        )

                    update_kwargs: dict[str, Any] = {
                        "status": "GODKENDT",
                        "reviewed_by": manager.id,
                        "reviewed_at": now_utc,
                    }
                    if cleaned_note is not None:
                        update_kwargs["note"] = cleaned_note
                    updated = uow.planning.update_unavailability(existing.id, **update_kwargs)
                    if updated is None:
                        raise NotFoundError("Fraværsregistreringen blev ikke fundet.")

                    unassign_suffix = (
                        f" {len(overlapping_shifts)} overlappende vagt(er) er fjernet fra din plan."
                        if overlapping_shifts
                        else ""
                    )
                    note_suffix = f" Note: {cleaned_note[:140]}" if cleaned_note else ""
                    created_notifications.extend(
                        self._notification_service.persist_in_uow(
                            uow,
                            [
                                NotificationInput(
                                    recipient_id=existing.employee_id,
                                    category="CRITICAL_SHIFT",
                                    title_da=f"{noun_cap} godkendt",
                                    body_da=(
                                        f"{noun_poss} ({period_label}) er godkendt af "
                                        f"{manager.full_name}.{unassign_suffix}{note_suffix}"
                                    ),
                                    link_path="/utilgaengelighed",
                                )
                            ],
                        )
                    )
                else:
                    reject_kwargs: dict[str, Any] = {
                        "status": "AFVIST",
                        "reviewed_by": manager.id,
                        "reviewed_at": now_utc,
                    }
                    if cleaned_note is not None:
                        reject_kwargs["note"] = cleaned_note
                    updated = uow.planning.update_unavailability(existing.id, **reject_kwargs)
                    if updated is None:
                        raise NotFoundError("Fraværsregistreringen blev ikke fundet.")

                    note_suffix = f" Begrundelse: {cleaned_note[:140]}" if cleaned_note else ""
                    created_notifications.extend(
                        self._notification_service.persist_in_uow(
                            uow,
                            [
                                NotificationInput(
                                    recipient_id=existing.employee_id,
                                    category="CRITICAL_SHIFT",
                                    title_da=f"{noun_cap} afvist",
                                    body_da=(
                                        f"{noun_poss} ({period_label}) er desværre afvist "
                                        f"af {manager.full_name}.{note_suffix}"
                                    ),
                                    link_path="/utilgaengelighed",
                                )
                            ],
                        )
                    )
        except BodyShiftError:
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        if created_notifications:
            self._notification_service.dispatch_notifications(created_notifications)
        for shift_id, schedule_id in ws_shift_updates:
            self._notification_service.emit_realtime_event(
                "shift.updated",
                None,
                {"shift_id": str(shift_id), "schedule_id": str(schedule_id)},
            )

        return _to_unavailability(updated)
