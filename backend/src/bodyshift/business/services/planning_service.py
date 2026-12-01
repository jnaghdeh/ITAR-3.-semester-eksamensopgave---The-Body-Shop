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

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from bodyshift.business.exceptions import (
    BodyShiftError,
    DatabaseUnavailableError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from bodyshift.business.models import (
    AuthenticatedUser,
    NotificationInput,
    PlanningPeriod,
    UnavailabilityItem,
)
from bodyshift.business.services.notification_service import NotificationService
from bodyshift.data.db import (
    CheckViolationError,
    DataError,
    DataUnavailableError,
    ForeignKeyViolationError,
)
from bodyshift.data.records import PlanningPeriodRecord, UnavailabilityRecord
from bodyshift.data.uow import UnitOfWork, UnitOfWorkFactory

_UNSET: Any = object()

VALID_RECORD_TYPES = frozenset({"UTILGAENGELIGHED", "FERIEOENSKE"})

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


def _default_status_for_type(record_type: str) -> str:
    return "REGISTRERET" if record_type == "UTILGAENGELIGHED" else "AFVENTER"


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
                    status=_default_status_for_type(record_type),
                    note=clean_note,
                    recorded_by=caller.id,
                )
                return _to_unavailability(created)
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
                    next_status = _default_status_for_type(record_type)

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
