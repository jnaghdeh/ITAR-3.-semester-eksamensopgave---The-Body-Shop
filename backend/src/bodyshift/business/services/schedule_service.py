"""Schedule & shift management service (T042, US-04; extended in T050/T056/T061).

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Enforces:
- Draft (`KLADDE`) schedules are strictly hidden (`403`) from `BUTIKSMEDARBEJDER`
- Draft schedule & shift CRUD emits ZERO employee notifications (FR-009)
- `local_date` derived authoritatively in `Europe/Copenhagen`
- Real-time opening-hour coverage-gap detection & manager unavailability overlays (FR-010)
- `409 Conflict` when deleting shifts referenced by `time_entries` or `sick_reports`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from bodyshift.business.exceptions import (
    BodyShiftError,
    ConflictError,
    DatabaseUnavailableError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from bodyshift.business.models import (
    AuthenticatedUser,
    ColleagueSummary,
    ScheduleDetailData,
    ScheduleSummaryItem,
    ShiftDetail,
    StoreOpeningHour,
    UnavailabilityItem,
)
from bodyshift.business.rules.engine import ShiftCoverageInput, evaluate_coverage_gaps
from bodyshift.data.db import (
    CheckViolationError,
    DataError,
    DataUnavailableError,
    ForeignKeyViolationError,
    UniqueViolationError,
)
from bodyshift.data.records import (
    EmployeeRecord,
    ScheduleRecord,
    ShiftRecord,
    ShiftTypeRecord,
    StoreOpeningHourRecord,
    UnavailabilityRecord,
)
from bodyshift.data.uow import UnitOfWorkFactory


def _to_schedule_summary(record: ScheduleRecord) -> ScheduleSummaryItem:
    return ScheduleSummaryItem(
        id=record.id,
        planning_period_id=record.planning_period_id,
        name=record.name,
        start_date=record.start_date,
        end_date=record.end_date,
        status=record.status,
        published_at=record.published_at,
        created_at=record.created_at,
    )


def _to_colleague_summary(record: EmployeeRecord) -> ColleagueSummary:
    return ColleagueSummary(
        id=record.id,
        full_name=record.full_name,
        role=record.role,
        competencies=record.competencies,
        is_active=record.is_active,
    )


def _to_unavailability_item(record: UnavailabilityRecord) -> UnavailabilityItem:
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


def _to_opening_hour(record: StoreOpeningHourRecord) -> StoreOpeningHour:
    return StoreOpeningHour(
        weekday=record.weekday,
        is_open=record.is_open,
        opens_at=record.opens_at,
        closes_at=record.closes_at,
        closed_on_public_holidays=record.closed_on_public_holidays,
    )


def _enrich_shift(
    shift: ShiftRecord,
    *,
    shift_types_by_id: Mapping[UUID, ShiftTypeRecord],
    employees_by_id: Mapping[UUID, EmployeeRecord],
    all_shifts: Sequence[ShiftRecord],
    pending_confirmations_by_shift: Mapping[UUID, UUID],
) -> ShiftDetail:
    st = shift_types_by_id[shift.shift_type_id]
    emp_rec = employees_by_id.get(shift.employee_id) if shift.employee_id is not None else None
    employee_summary = _to_colleague_summary(emp_rec) if emp_rec is not None else None

    co_workers: list[ColleagueSummary] = []
    seen_coworker_ids: set[UUID] = set()
    for other in all_shifts:
        if other.id == shift.id or other.employee_id is None or other.is_sick_reported:
            continue
        if other.employee_id == shift.employee_id or other.employee_id in seen_coworker_ids:
            continue
        if other.starts_at < shift.ends_at and other.ends_at > shift.starts_at:
            other_emp = employees_by_id.get(other.employee_id)
            if other_emp is not None:
                seen_coworker_ids.add(other.employee_id)
                co_workers.append(_to_colleague_summary(other_emp))

    co_workers.sort(key=lambda c: c.full_name.lower())

    return ShiftDetail(
        id=shift.id,
        schedule_id=shift.schedule_id,
        shift_type_id=shift.shift_type_id,
        shift_type_code=st.code,
        shift_type_name_da=st.name_da,
        color_hex=st.color_hex,
        employee=employee_summary,
        local_date=shift.local_date,
        starts_at=shift.starts_at,
        ends_at=shift.ends_at,
        break_minutes=shift.break_minutes,
        open_status=shift.open_status,
        is_sick_reported=shift.is_sick_reported,
        notes=shift.notes,
        co_workers=tuple(co_workers),
        warnings=(),
        pending_confirmation_id=pending_confirmations_by_shift.get(shift.id),
        version=shift.version,
    )


class ScheduleService:
    """Use-case service for draft/published schedules, shifts, and opening-hour gap overlays."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        store_timezone: str = "Europe/Copenhagen",
    ) -> None:
        self._uow_factory = uow_factory
        self._store_timezone = store_timezone
        self._tz = ZoneInfo(store_timezone)

    def _normalize_to_utc(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=self._tz).astimezone(UTC)
        return value.astimezone(UTC)

    def list_schedules(self, caller: AuthenticatedUser) -> list[ScheduleSummaryItem]:
        """List schedules: KLADDE + UDGIVET for Butikschef; UDGIVET only for employees."""
        status_filter = None if caller.role == "BUTIKSCHEF" else "UDGIVET"
        try:
            with self._uow_factory() as uow:
                records = uow.schedules.list_schedules(status=status_filter)
                return [_to_schedule_summary(rec) for rec in records]
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def create_schedule(
        self,
        *,
        name: str,
        start_date: date,
        end_date: date,
        planning_period_id: UUID | None = None,
    ) -> ScheduleSummaryItem:
        """Create a new KLADDE schedule (emits zero employee notifications)."""
        clean_name = name.strip()
        if len(clean_name) < 2:
            raise ValidationError("Navnet på vagtplanen skal indeholde mindst 2 tegn.")
        if end_date < start_date:
            raise ValidationError("Slutdato skal være samme dag som eller efter startdato.")

        try:
            with self._uow_factory() as uow:
                if (
                    planning_period_id is not None
                    and uow.planning.get_period(planning_period_id) is None
                ):
                    raise NotFoundError("Planlægningsperioden blev ikke fundet.")

                created = uow.schedules.create_schedule(
                    name=clean_name,
                    start_date=start_date,
                    end_date=end_date,
                    planning_period_id=planning_period_id,
                    status="KLADDE",
                )
                return _to_schedule_summary(created)
        except (NotFoundError, ValidationError):
            raise
        except UniqueViolationError as exc:
            raise ConflictError(
                "Der findes allerede en vagtplan knyttet til denne planlægningsperiode.",
                code="DUPLICATE_SCHEDULE_FOR_PERIOD",
            ) from exc
        except CheckViolationError as exc:
            raise ValidationError("Ugyldigt datointerval for vagtplanen.") from exc
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Planlægningsperioden blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def get_schedule_detail(
        self,
        caller: AuthenticatedUser,
        schedule_id: UUID,
    ) -> ScheduleDetailData:
        """Fetch full schedule with shifts, opening-hour gaps, and manager unavailability."""
        is_manager = caller.role == "BUTIKSCHEF"
        try:
            with self._uow_factory() as uow:
                schedule = uow.schedules.get_schedule(schedule_id)
                if schedule is None:
                    raise NotFoundError("Vagtplanen blev ikke fundet.")
                if schedule.status == "KLADDE" and not is_manager:
                    raise ForbiddenError(
                        "Vagtplankladder er ikke synlige, før butikschefen udgiver planen.",
                        code="FORBIDDEN_DRAFT",
                    )

                shifts = uow.schedules.list_shifts_for_schedule(schedule_id)
                shift_types = {st.id: st for st in uow.store_settings.list_shift_types()}
                employees = {
                    emp.id: emp for emp in uow.employees.list_all_with_competencies()
                }
                opening_hours = [
                    _to_opening_hour(item) for item in uow.store_settings.get_opening_hours()
                ]
                pending_confs = uow.schedules.list_change_confirmations(
                    status="AFVENTER_MEDARBEJDER",
                    shift_ids=[s.id for s in shifts],
                )
                pending_by_shift: dict[UUID, UUID] = {}
                for conf in pending_confs:
                    pending_by_shift.setdefault(conf.shift_id, conf.id)

                enriched_shifts = tuple(
                    _enrich_shift(
                        s,
                        shift_types_by_id=shift_types,
                        employees_by_id=employees,
                        all_shifts=shifts,
                        pending_confirmations_by_shift=pending_by_shift,
                    )
                    for s in shifts
                )

                coverage_gaps = tuple(
                    evaluate_coverage_gaps(
                        start_date=schedule.start_date,
                        end_date=schedule.end_date,
                        shifts=[
                            ShiftCoverageInput(
                                local_date=s.local_date,
                                starts_at=s.starts_at,
                                ends_at=s.ends_at,
                                employee_id=s.employee_id,
                                is_sick_reported=s.is_sick_reported,
                                open_status=s.open_status,
                            )
                            for s in shifts
                        ],
                        employee_competencies={
                            emp_id: emp.competencies for emp_id, emp in employees.items()
                        },
                        opening_hours=opening_hours,
                        store_timezone=self._store_timezone,
                    )
                )

                unavailability: tuple[UnavailabilityItem, ...] = ()
                if is_manager:
                    sched_start_utc = datetime.combine(
                        schedule.start_date, time.min, tzinfo=self._tz
                    ).astimezone(UTC)
                    sched_end_utc = datetime.combine(
                        schedule.end_date + timedelta(days=1), time.min, tzinfo=self._tz
                    ).astimezone(UTC)
                    all_unavail = uow.planning.list_unavailability()
                    unavailability = tuple(
                        _to_unavailability_item(rec)
                        for rec in all_unavail
                        if rec.starts_at < sched_end_utc and rec.ends_at > sched_start_utc
                    )

                return ScheduleDetailData(
                    schedule=_to_schedule_summary(schedule),
                    shifts=enriched_shifts,
                    coverage_gaps=coverage_gaps,
                    warnings=(),
                    unavailability=unavailability,
                )
        except (ForbiddenError, NotFoundError):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def create_shift(
        self,
        schedule_id: UUID,
        *,
        shift_type_id: UUID,
        employee_id: UUID | None,
        starts_at: datetime,
        ends_at: datetime,
        break_minutes: int,
        notes: str | None = None,
    ) -> ShiftDetail:
        """Create a shift in a schedule (zero notifications emitted for KLADDE schedules)."""
        start_utc = self._normalize_to_utc(starts_at)
        end_utc = self._normalize_to_utc(ends_at)
        if end_utc <= start_utc:
            raise ValidationError("Sluttidspunktet skal ligge efter starttidspunktet.")
        if break_minutes < 0 or break_minutes >= 240:
            raise ValidationError("Pause skal være mellem 0 og 239 minutter.")

        local_date = start_utc.astimezone(self._tz).date()
        clean_notes = notes.strip() if notes is not None and notes.strip() else None

        try:
            with self._uow_factory() as uow:
                schedule = uow.schedules.get_schedule(schedule_id)
                if schedule is None:
                    raise NotFoundError("Vagtplanen blev ikke fundet.")

                shift_types = {st.id: st for st in uow.store_settings.list_shift_types()}
                if shift_type_id not in shift_types:
                    raise NotFoundError("Vagttypen blev ikke fundet.")

                if employee_id is not None:
                    emp = uow.employees.get_by_id(employee_id)
                    if emp is None:
                        raise NotFoundError("Medarbejderen blev ikke fundet.")
                    if not emp.is_active:
                        raise ValidationError(
                            "En deaktiveret medarbejder kan ikke tildeles nye vagter."
                        )

                created = uow.schedules.create_shift(
                    schedule_id=schedule_id,
                    shift_type_id=shift_type_id,
                    employee_id=employee_id,
                    local_date=local_date,
                    starts_at=start_utc,
                    ends_at=end_utc,
                    break_minutes=break_minutes,
                    notes=clean_notes,
                )

                shifts = uow.schedules.list_shifts_for_schedule(schedule_id)
                employees = {
                    e.id: e for e in uow.employees.list_all_with_competencies()
                }
                return _enrich_shift(
                    created,
                    shift_types_by_id=shift_types,
                    employees_by_id=employees,
                    all_shifts=shifts,
                    pending_confirmations_by_shift={},
                )
        except (NotFoundError, ValidationError):
            raise
        except CheckViolationError as exc:
            raise ValidationError("Ugyldige oplysninger for vagten.") from exc
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Vagtplan, vagttype eller medarbejder blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def update_shift(
        self,
        shift_id: UUID,
        *,
        shift_type_id: UUID,
        employee_id: UUID | None,
        starts_at: datetime,
        ends_at: datetime,
        break_minutes: int,
        notes: str | None = None,
    ) -> ShiftDetail:
        """Update an existing shift (zero notifications emitted for KLADDE schedules)."""
        start_utc = self._normalize_to_utc(starts_at)
        end_utc = self._normalize_to_utc(ends_at)
        if end_utc <= start_utc:
            raise ValidationError("Sluttidspunktet skal ligge efter starttidspunktet.")
        if break_minutes < 0 or break_minutes >= 240:
            raise ValidationError("Pause skal være mellem 0 og 239 minutter.")

        local_date = start_utc.astimezone(self._tz).date()
        clean_notes = notes.strip() if notes is not None and notes.strip() else None

        try:
            with self._uow_factory() as uow:
                existing = uow.schedules.get_shift(shift_id, for_update=True)
                if existing is None:
                    raise NotFoundError("Vagten blev ikke fundet.")

                shift_types = {st.id: st for st in uow.store_settings.list_shift_types()}
                if shift_type_id not in shift_types:
                    raise NotFoundError("Vagttypen blev ikke fundet.")

                if employee_id is not None:
                    emp = uow.employees.get_by_id(employee_id)
                    if emp is None:
                        raise NotFoundError("Medarbejderen blev ikke fundet.")
                    if not emp.is_active:
                        raise ValidationError(
                            "En deaktiveret medarbejder kan ikke tildeles vagter."
                        )

                updated = uow.schedules.update_shift(
                    shift_id,
                    shift_type_id=shift_type_id,
                    employee_id=employee_id,
                    local_date=local_date,
                    starts_at=start_utc,
                    ends_at=end_utc,
                    break_minutes=break_minutes,
                    notes=clean_notes,
                    increment_version=True,
                )
                if updated is None:
                    raise NotFoundError("Vagten blev ikke fundet.")

                shifts = uow.schedules.list_shifts_for_schedule(updated.schedule_id)
                employees = {
                    e.id: e for e in uow.employees.list_all_with_competencies()
                }
                pending_confs = uow.schedules.list_change_confirmations(
                    status="AFVENTER_MEDARBEJDER",
                    shift_ids=[updated.id],
                )
                pending_by_shift = {c.shift_id: c.id for c in pending_confs}
                return _enrich_shift(
                    updated,
                    shift_types_by_id=shift_types,
                    employees_by_id=employees,
                    all_shifts=shifts,
                    pending_confirmations_by_shift=pending_by_shift,
                )
        except (NotFoundError, ValidationError):
            raise
        except CheckViolationError as exc:
            raise ValidationError("Ugyldige oplysninger for vagten.") from exc
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Vagttype eller medarbejder blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def delete_shift(self, shift_id: UUID) -> None:
        """Delete a shift, returning 409 Conflict if linked time_entries/sick_reports exist."""
        try:
            with self._uow_factory() as uow:
                existing = uow.schedules.get_shift(shift_id, for_update=True)
                if existing is None:
                    raise NotFoundError("Vagten blev ikke fundet.")

                deleted = uow.schedules.delete_shift(shift_id)
                if not deleted:
                    raise NotFoundError("Vagten blev ikke fundet.")
        except NotFoundError:
            raise
        except ForeignKeyViolationError as exc:
            raise ConflictError(
                "Vagten kan ikke slettes, fordi der er tilknyttet timeregistreringer "
                "eller sygemeldinger.",
                code="SHIFT_DELETE_RESTRICTED",
            ) from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc
