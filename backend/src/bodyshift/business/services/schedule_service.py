"""Schedule & shift management service (T042, US-04; T050, US-05; extended in T056/T061).

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Enforces:
- Draft (`KLADDE`) schedules are strictly hidden (`403`) from `BUTIKSMEDARBEJDER`
- Draft schedule & shift CRUD without emergency overrides emits ZERO employee notifications (FR-009)
- `local_date` derived authoritatively in `Europe/Copenhagen`
- Real-time opening-hour coverage-gap detection & manager unavailability overlays (FR-010)
- Unified 7-rule Danish labour-law & competency engine (`FR-011`, `FR-012`) blocking `BLOCKING`
  violations by default (`409 ComplianceViolationError`), surfacing non-blocking `KLADDE`
  `KEYHOLDER_COVERAGE` and pending `FERIEOENSKE` advisories in `ShiftDetail.warnings`, and
  logging `BUTIKSCHEF` emergency overrides immutably to `compliance_overrides` + creating
  `shift_change_confirmations` (`EMERGENCY_OVERRIDE`) & `CRITICAL_SHIFT` notifications
- `409 Conflict` when deleting shifts referenced by `time_entries` or `sick_reports`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from bodyshift.business.exceptions import (
    BodyShiftError,
    ComplianceViolationError,
    ConflictError,
    DatabaseUnavailableError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from bodyshift.business.models import (
    AuthenticatedUser,
    ColleagueSummary,
    ComplianceWarningData,
    CoverageGap,
    NotificationInput,
    NotificationItem,
    OverrideRequestData,
    ScheduleDetailData,
    ScheduleSummaryItem,
    ScheduleValidationResult,
    ShiftDetail,
    StoreOpeningHour,
    UnavailabilityItem,
)
from bodyshift.business.rules.engine import (
    CONTEXT_KLADDE_SHIFT_SAVE,
    CONTEXT_PUBLISHED_SHIFT_EDIT,
    CONTEXT_SCHEDULE_PUBLISH,
    RuleEmployeeInput,
    RuleShiftInput,
    RuleTimeEntryInput,
    RuleUnavailabilityInput,
    ShiftCoverageInput,
    evaluate_coverage_gaps,
    evaluate_schedule_compliance,
    evaluate_shift_assignment,
)
from bodyshift.business.services.notification_service import NotificationService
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
    TimeEntryRecord,
    UnavailabilityRecord,
)
from bodyshift.data.uow import UnitOfWork, UnitOfWorkFactory

ROLLING_COMPLIANCE_WINDOW_DAYS = 125
MIN_OVERRIDE_JUSTIFICATION_LENGTH = 5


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


def _to_rule_employee(record: EmployeeRecord) -> RuleEmployeeInput:
    return RuleEmployeeInput(
        id=record.id,
        full_name=record.full_name,
        competencies=record.competencies,
        contract_weekly_hours=record.contract_weekly_hours,
        is_active=record.is_active,
    )


def _to_rule_shift(
    record: ShiftRecord,
    shift_types_by_id: Mapping[UUID, ShiftTypeRecord],
) -> RuleShiftInput:
    st = shift_types_by_id.get(record.shift_type_id)
    return RuleShiftInput(
        id=record.id,
        employee_id=record.employee_id,
        starts_at=record.starts_at,
        ends_at=record.ends_at,
        break_minutes=record.break_minutes,
        shift_type_code=st.code if st is not None else "AABNEVAGT",
        local_date=record.local_date,
        is_sick_reported=record.is_sick_reported,
        open_status=record.open_status,
    )


def _to_rule_unavailability(record: UnavailabilityRecord) -> RuleUnavailabilityInput:
    return RuleUnavailabilityInput(
        id=record.id,
        employee_id=record.employee_id,
        record_type=record.record_type,
        starts_at=record.starts_at,
        ends_at=record.ends_at,
        status=record.status,
    )


def _to_rule_time_entries(records: Sequence[TimeEntryRecord]) -> list[RuleTimeEntryInput]:
    return [
        RuleTimeEntryInput(
            id=rec.id,
            employee_id=rec.employee_id,
            shift_id=rec.shift_id,
            clock_in_at=rec.clock_in_at,
            clock_out_at=rec.clock_out_at,
            break_minutes=rec.break_minutes,
        )
        for rec in records
        if rec.clock_out_at is not None
    ]


def _enrich_shift(
    shift: ShiftRecord,
    *,
    shift_types_by_id: Mapping[UUID, ShiftTypeRecord],
    employees_by_id: Mapping[UUID, EmployeeRecord],
    all_shifts: Sequence[ShiftRecord],
    pending_confirmations_by_shift: Mapping[UUID, UUID],
    warnings: Sequence[ComplianceWarningData] = (),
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
        warnings=tuple(warnings),
        pending_confirmation_id=pending_confirmations_by_shift.get(shift.id),
        version=shift.version,
    )


class ScheduleService:
    """Use-case service for draft/published schedules, shifts, compliance & gap overlays."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        notification_service: NotificationService | None = None,
        store_timezone: str = "Europe/Copenhagen",
    ) -> None:
        self._uow_factory = uow_factory
        self._notification_service = notification_service
        self._store_timezone = store_timezone
        self._tz = ZoneInfo(store_timezone)

    def _normalize_to_utc(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=self._tz).astimezone(UTC)
        return value.astimezone(UTC)

    def _rolling_window_bounds_utc(
        self,
        start_day: date,
        end_day: date,
    ) -> tuple[datetime, datetime]:
        win_start = datetime.combine(
            start_day - timedelta(days=ROLLING_COMPLIANCE_WINDOW_DAYS),
            time.min,
            tzinfo=self._tz,
        ).astimezone(UTC)
        win_end = datetime.combine(
            end_day + timedelta(days=ROLLING_COMPLIANCE_WINDOW_DAYS + 1),
            time.min,
            tzinfo=self._tz,
        ).astimezone(UTC)
        return win_start, win_end

    def _validate_override(
        self,
        *,
        blocking_warnings: Sequence[ComplianceWarningData],
        override: OverrideRequestData | None,
        actor_role: str,
        manager_id: UUID | None,
    ) -> str | None:
        """Validate manager emergency override against blocking findings (FR-012)."""
        if not blocking_warnings:
            return None

        # Double-booking (`can_override=False`) is strictly non-overridable even for Butikschef.
        if any(not w.can_override for w in blocking_warnings):
            raise ComplianceViolationError(blocking_warnings)

        if override is None or not override.override_confirmed:
            raise ComplianceViolationError(blocking_warnings)

        if actor_role != "BUTIKSCHEF" or manager_id is None:
            raise ForbiddenError("Kun butikschefen kan udføre en nød-override.")

        cleaned = override.justification.strip()
        if len(cleaned) < MIN_OVERRIDE_JUSTIFICATION_LENGTH:
            raise ValidationError(
                "Begrundelse for nød-override skal indeholde mindst 5 tegn."
            )
        return cleaned

    def _persist_shift_override_and_confirmation(
        self,
        uow: UnitOfWork,
        *,
        schedule_id: UUID,
        saved_shift: ShiftRecord,
        blocking_warnings: Sequence[ComplianceWarningData],
        justification: str,
        manager_id: UUID,
        previous_starts_at: datetime | None,
        previous_ends_at: datetime | None,
    ) -> tuple[UUID | None, list[NotificationItem]]:
        """Persist immutable override rows + employee confirmation & CRITICAL_SHIFT notice."""
        first_override_id: UUID | None = None
        for warn in blocking_warnings:
            inserted = uow.schedules.insert_compliance_override(
                context_type="SHIFT_SAVE",
                schedule_id=schedule_id,
                shift_id=saved_shift.id,
                swap_request_id=None,
                rule_code=warn.rule_code,
                warning_message_da=warn.message_da,
                justification=justification,
                manager_id=manager_id,
            )
            if first_override_id is None:
                first_override_id = inserted.id

        if saved_shift.employee_id is None:
            return None, []

        confirmation = uow.schedules.create_change_confirmation(
            shift_id=saved_shift.id,
            employee_id=saved_shift.employee_id,
            reason_type="EMERGENCY_OVERRIDE",
            override_id=first_override_id,
            previous_starts_at=previous_starts_at,
            previous_ends_at=previous_ends_at,
            new_starts_at=saved_shift.starts_at,
            new_ends_at=saved_shift.ends_at,
        )

        persisted_notifs: list[NotificationItem] = []
        if self._notification_service is not None:
            start_local = saved_shift.starts_at.astimezone(self._tz)
            end_local = saved_shift.ends_at.astimezone(self._tz)
            date_str = saved_shift.local_date.strftime("%d/%m/%Y")
            time_range = f"{start_local.strftime('%H:%M')}–{end_local.strftime('%H:%M')}"
            persisted_notifs = self._notification_service.persist_in_uow(
                uow,
                [
                    NotificationInput(
                        recipient_id=saved_shift.employee_id,
                        category="CRITICAL_SHIFT",
                        title_da=f"Vagt kræver din accept ({date_str})",
                        body_da=(
                            f"Butikschefen har tildelt eller ændret din vagt d. {date_str} "
                            f"({time_range}) via nød-override. "
                            f"Åbn Min vagtplan for at acceptere eller afvise vagten."
                        ),
                        link_path="/min-vagtplan",
                    )
                ],
            )

        return confirmation.id, persisted_notifs

    def _run_schedule_compliance(
        self,
        uow: UnitOfWork,
        *,
        schedule: ScheduleRecord,
        shifts: Sequence[ShiftRecord],
        shift_types: Mapping[UUID, ShiftTypeRecord],
        employees: Mapping[UUID, EmployeeRecord],
        opening_hours: Sequence[StoreOpeningHour],
        context: str,
    ) -> tuple[list[ComplianceWarningData], list[CoverageGap]]:
        win_start, win_end = self._rolling_window_bounds_utc(
            schedule.start_date,
            schedule.end_date,
        )
        surrounding_records = uow.schedules.list_shifts_in_window(win_start, win_end)
        closed_te_records = uow.schedules.list_closed_time_entries_in_window(win_start, win_end)
        unavail_records = uow.planning.list_unavailability()

        rule_employees = {
            emp_id: _to_rule_employee(emp) for emp_id, emp in employees.items()
        }
        rule_schedule_shifts = [_to_rule_shift(s, shift_types) for s in shifts]
        rule_surrounding_shifts = [_to_rule_shift(s, shift_types) for s in surrounding_records]
        rule_unavail = [_to_rule_unavailability(u) for u in unavail_records]
        rule_time_entries = _to_rule_time_entries(closed_te_records)

        return evaluate_schedule_compliance(
            start_date=schedule.start_date,
            end_date=schedule.end_date,
            schedule_shifts=rule_schedule_shifts,
            surrounding_shifts=rule_surrounding_shifts,
            employees=rule_employees,
            opening_hours=opening_hours,
            unavailability=rule_unavail,
            closed_time_entries=rule_time_entries,
            context=context,
            store_timezone=self._store_timezone,
        )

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

    def validate_schedule(self, schedule_id: UUID) -> ScheduleValidationResult:
        """Run full 7-rule compliance and FR-010 coverage-gap validation on a schedule (US-05)."""
        try:
            with self._uow_factory() as uow:
                schedule = uow.schedules.get_schedule(schedule_id)
                if schedule is None:
                    raise NotFoundError("Vagtplanen blev ikke fundet.")

                shifts = uow.schedules.list_shifts_for_schedule(schedule_id)
                shift_types = {st.id: st for st in uow.store_settings.list_shift_types()}
                employees = {
                    emp.id: emp for emp in uow.employees.list_all_with_competencies()
                }
                opening_hours = [
                    _to_opening_hour(item) for item in uow.store_settings.get_opening_hours()
                ]

                warnings, coverage_gaps = self._run_schedule_compliance(
                    uow,
                    schedule=schedule,
                    shifts=shifts,
                    shift_types=shift_types,
                    employees=employees,
                    opening_hours=opening_hours,
                    context=CONTEXT_SCHEDULE_PUBLISH,
                )
                is_valid = not any(w.severity == "BLOCKING" for w in warnings)
                return ScheduleValidationResult(
                    schedule_id=schedule.id,
                    is_valid=is_valid,
                    warnings=tuple(warnings),
                    coverage_gaps=tuple(coverage_gaps),
                )
        except NotFoundError:
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def get_schedule_detail(
        self,
        caller: AuthenticatedUser,
        schedule_id: UUID,
    ) -> ScheduleDetailData:
        """Fetch full schedule with shifts, opening-hour gaps, warnings & manager overlays."""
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

                warnings: tuple[ComplianceWarningData, ...] = ()
                if is_manager:
                    computed_warnings, computed_gaps = self._run_schedule_compliance(
                        uow,
                        schedule=schedule,
                        shifts=shifts,
                        shift_types=shift_types,
                        employees=employees,
                        opening_hours=opening_hours,
                        context=CONTEXT_SCHEDULE_PUBLISH,
                    )
                    warnings = tuple(computed_warnings)
                    coverage_gaps = tuple(computed_gaps)
                else:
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
                    warnings=warnings,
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
        manager_id: UUID | None = None,
        actor_role: str = "BUTIKSCHEF",
        override: OverrideRequestData | None = None,
    ) -> ShiftDetail:
        """Create a shift with real-time 7-rule compliance validation (US-04/US-05)."""
        start_utc = self._normalize_to_utc(starts_at)
        end_utc = self._normalize_to_utc(ends_at)
        if end_utc <= start_utc:
            raise ValidationError("Sluttidspunktet skal ligge efter starttidspunktet.")
        if break_minutes < 0 or break_minutes >= 240:
            raise ValidationError("Pause skal være mellem 0 og 239 minutter.")

        local_date = start_utc.astimezone(self._tz).date()
        clean_notes = notes.strip() if notes is not None and notes.strip() else None
        notifications_to_dispatch: list[NotificationItem] = []

        try:
            with self._uow_factory() as uow:
                schedule = uow.schedules.get_schedule(schedule_id)
                if schedule is None:
                    raise NotFoundError("Vagtplanen blev ikke fundet.")

                shift_types = {st.id: st for st in uow.store_settings.list_shift_types()}
                if shift_type_id not in shift_types:
                    raise NotFoundError("Vagttypen blev ikke fundet.")

                employees = {
                    e.id: e for e in uow.employees.list_all_with_competencies()
                }
                if employee_id is not None:
                    emp = employees.get(employee_id)
                    if emp is None:
                        raise NotFoundError("Medarbejderen blev ikke fundet.")
                    if not emp.is_active:
                        raise ValidationError(
                            "En deaktiveret medarbejder kan ikke tildeles nye vagter."
                        )

                opening_hours = [
                    _to_opening_hour(item) for item in uow.store_settings.get_opening_hours()
                ]
                schedule_shifts = uow.schedules.list_shifts_for_schedule(schedule_id)
                existing_rule_shifts = [_to_rule_shift(s, shift_types) for s in schedule_shifts]
                seen_ids = {s.id for s in schedule_shifts}

                closed_te_records: list[TimeEntryRecord] = []
                unavail_records: list[UnavailabilityRecord] = []
                if employee_id is not None:
                    win_start, win_end = self._rolling_window_bounds_utc(local_date, local_date)
                    for other in uow.schedules.list_shifts_in_window(
                        win_start, win_end, employee_id=employee_id
                    ):
                        if other.id not in seen_ids:
                            seen_ids.add(other.id)
                            existing_rule_shifts.append(_to_rule_shift(other, shift_types))
                    closed_te_records = uow.schedules.list_closed_time_entries_in_window(
                        win_start, win_end, employee_id=employee_id
                    )
                    unavail_records = uow.planning.list_unavailability(employee_id=employee_id)

                candidate = RuleShiftInput(
                    id=None,
                    employee_id=employee_id,
                    starts_at=start_utc,
                    ends_at=end_utc,
                    break_minutes=break_minutes,
                    shift_type_code=shift_types[shift_type_id].code,
                    local_date=local_date,
                    is_sick_reported=False,
                    open_status="NONE",
                )
                context = (
                    CONTEXT_KLADDE_SHIFT_SAVE
                    if schedule.status == "KLADDE"
                    else CONTEXT_PUBLISHED_SHIFT_EDIT
                )
                all_warnings = evaluate_shift_assignment(
                    candidate=candidate,
                    existing_shifts=existing_rule_shifts,
                    employees={
                        emp_id: _to_rule_employee(e) for emp_id, e in employees.items()
                    },
                    opening_hours=opening_hours,
                    unavailability=[_to_rule_unavailability(u) for u in unavail_records],
                    closed_time_entries=_to_rule_time_entries(closed_te_records),
                    context=context,
                    store_timezone=self._store_timezone,
                )
                blocking_warnings = [w for w in all_warnings if w.severity == "BLOCKING"]
                advisory_warnings = [w for w in all_warnings if w.severity != "BLOCKING"]

                override_justification = self._validate_override(
                    blocking_warnings=blocking_warnings,
                    override=override,
                    actor_role=actor_role,
                    manager_id=manager_id,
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

                pending_by_shift: dict[UUID, UUID] = {}
                if override_justification is not None and manager_id is not None:
                    conf_id, persisted_notifs = self._persist_shift_override_and_confirmation(
                        uow,
                        schedule_id=schedule_id,
                        saved_shift=created,
                        blocking_warnings=blocking_warnings,
                        justification=override_justification,
                        manager_id=manager_id,
                        previous_starts_at=None,
                        previous_ends_at=None,
                    )
                    if conf_id is not None:
                        pending_by_shift[created.id] = conf_id
                    notifications_to_dispatch.extend(persisted_notifs)

                shifts_after = [*schedule_shifts, created]
                result = _enrich_shift(
                    created,
                    shift_types_by_id=shift_types,
                    employees_by_id=employees,
                    all_shifts=shifts_after,
                    pending_confirmations_by_shift=pending_by_shift,
                    warnings=advisory_warnings,
                )
        except (
            ComplianceViolationError,
            ConflictError,
            ForbiddenError,
            NotFoundError,
            ValidationError,
        ):
            raise
        except CheckViolationError as exc:
            raise ValidationError("Ugyldige oplysninger for vagten.") from exc
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Vagtplan, vagttype eller medarbejder blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        if notifications_to_dispatch and self._notification_service is not None:
            self._notification_service.dispatch_notifications(notifications_to_dispatch)
        return result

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
        manager_id: UUID | None = None,
        actor_role: str = "BUTIKSCHEF",
        override: OverrideRequestData | None = None,
    ) -> ShiftDetail:
        """Update an existing shift with real-time 7-rule compliance validation (US-04/US-05)."""
        start_utc = self._normalize_to_utc(starts_at)
        end_utc = self._normalize_to_utc(ends_at)
        if end_utc <= start_utc:
            raise ValidationError("Sluttidspunktet skal ligge efter starttidspunktet.")
        if break_minutes < 0 or break_minutes >= 240:
            raise ValidationError("Pause skal være mellem 0 og 239 minutter.")

        local_date = start_utc.astimezone(self._tz).date()
        clean_notes = notes.strip() if notes is not None and notes.strip() else None
        notifications_to_dispatch: list[NotificationItem] = []

        try:
            with self._uow_factory() as uow:
                existing = uow.schedules.get_shift(shift_id, for_update=True)
                if existing is None:
                    raise NotFoundError("Vagten blev ikke fundet.")

                schedule = uow.schedules.get_schedule(existing.schedule_id)
                if schedule is None:
                    raise NotFoundError("Vagtplanen blev ikke fundet.")

                shift_types = {st.id: st for st in uow.store_settings.list_shift_types()}
                if shift_type_id not in shift_types:
                    raise NotFoundError("Vagttypen blev ikke fundet.")

                employees = {
                    e.id: e for e in uow.employees.list_all_with_competencies()
                }
                if employee_id is not None:
                    emp = employees.get(employee_id)
                    if emp is None:
                        raise NotFoundError("Medarbejderen blev ikke fundet.")
                    if not emp.is_active:
                        raise ValidationError(
                            "En deaktiveret medarbejder kan ikke tildeles vagter."
                        )

                opening_hours = [
                    _to_opening_hour(item) for item in uow.store_settings.get_opening_hours()
                ]
                schedule_shifts = uow.schedules.list_shifts_for_schedule(existing.schedule_id)
                existing_rule_shifts = [_to_rule_shift(s, shift_types) for s in schedule_shifts]
                seen_ids = {s.id for s in schedule_shifts}

                closed_te_records: list[TimeEntryRecord] = []
                unavail_records: list[UnavailabilityRecord] = []
                if employee_id is not None:
                    min_day = min(existing.local_date, local_date)
                    max_day = max(existing.local_date, local_date)
                    win_start, win_end = self._rolling_window_bounds_utc(min_day, max_day)
                    for other in uow.schedules.list_shifts_in_window(
                        win_start, win_end, employee_id=employee_id
                    ):
                        if other.id not in seen_ids:
                            seen_ids.add(other.id)
                            existing_rule_shifts.append(_to_rule_shift(other, shift_types))
                    closed_te_records = uow.schedules.list_closed_time_entries_in_window(
                        win_start, win_end, employee_id=employee_id
                    )
                    unavail_records = uow.planning.list_unavailability(employee_id=employee_id)

                candidate = RuleShiftInput(
                    id=shift_id,
                    employee_id=employee_id,
                    starts_at=start_utc,
                    ends_at=end_utc,
                    break_minutes=break_minutes,
                    shift_type_code=shift_types[shift_type_id].code,
                    local_date=local_date,
                    is_sick_reported=existing.is_sick_reported,
                    open_status=existing.open_status,
                )
                context = (
                    CONTEXT_KLADDE_SHIFT_SAVE
                    if schedule.status == "KLADDE"
                    else CONTEXT_PUBLISHED_SHIFT_EDIT
                )
                all_warnings = evaluate_shift_assignment(
                    candidate=candidate,
                    existing_shifts=existing_rule_shifts,
                    employees={
                        emp_id: _to_rule_employee(e) for emp_id, e in employees.items()
                    },
                    opening_hours=opening_hours,
                    unavailability=[_to_rule_unavailability(u) for u in unavail_records],
                    closed_time_entries=_to_rule_time_entries(closed_te_records),
                    context=context,
                    previous_local_date=existing.local_date,
                    store_timezone=self._store_timezone,
                )
                blocking_warnings = [w for w in all_warnings if w.severity == "BLOCKING"]
                advisory_warnings = [w for w in all_warnings if w.severity != "BLOCKING"]

                override_justification = self._validate_override(
                    blocking_warnings=blocking_warnings,
                    override=override,
                    actor_role=actor_role,
                    manager_id=manager_id,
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

                pending_confs = uow.schedules.list_change_confirmations(
                    status="AFVENTER_MEDARBEJDER",
                    shift_ids=[updated.id],
                )
                pending_by_shift = {c.shift_id: c.id for c in pending_confs}

                if override_justification is not None and manager_id is not None:
                    conf_id, persisted_notifs = self._persist_shift_override_and_confirmation(
                        uow,
                        schedule_id=updated.schedule_id,
                        saved_shift=updated,
                        blocking_warnings=blocking_warnings,
                        justification=override_justification,
                        manager_id=manager_id,
                        previous_starts_at=existing.starts_at,
                        previous_ends_at=existing.ends_at,
                    )
                    if conf_id is not None:
                        pending_by_shift[updated.id] = conf_id
                    notifications_to_dispatch.extend(persisted_notifs)

                shifts_after = [
                    updated if s.id == updated.id else s for s in schedule_shifts
                ]
                result = _enrich_shift(
                    updated,
                    shift_types_by_id=shift_types,
                    employees_by_id=employees,
                    all_shifts=shifts_after,
                    pending_confirmations_by_shift=pending_by_shift,
                    warnings=advisory_warnings,
                )
        except (
            ComplianceViolationError,
            ConflictError,
            ForbiddenError,
            NotFoundError,
            ValidationError,
        ):
            raise
        except CheckViolationError as exc:
            raise ValidationError("Ugyldige oplysninger for vagten.") from exc
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Vagttype eller medarbejder blev ikke fundet.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        if notifications_to_dispatch and self._notification_service is not None:
            self._notification_service.dispatch_notifications(notifications_to_dispatch)
        return result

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
