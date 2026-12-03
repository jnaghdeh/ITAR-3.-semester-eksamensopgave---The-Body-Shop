"""Schedule & shift management service (T042, US-04; T050, US-05; T056, US-06; extended in T061).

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
- One-click SSOT schedule publishing (`UDGIVET`), linked planning-period transition (`PUBLISHED`),
  `schedule.published` / `shift.updated` WebSocket broadcasts, automatic post-publish shift edit
  & delete change notifications, `.ics` cancellation tombstones, pending swap cancellation
  (`ANNULLERET`), `< 4 weeks` (`< 28 days`) short-notice edit `shift_change_confirmations`,
  and employee `ACCEPTER` / `AFVIS` responses (`FR-012`, `FR-013`, `US-06`)
- `409 Conflict` when deleting shifts referenced by `time_entries` or `sick_reports`.
"""

from __future__ import annotations

import secrets
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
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
from bodyshift.business.exporters.ics_builder import (
    TOMBSTONE_RETENTION_DAYS,
    IcsCancellationTombstone,
    IcsShiftEvent,
    build_ics_calendar,
)
from bodyshift.business.exporters.salary_csv import (
    SIXTY,
    ZERO,
    SupplementMinuteSlice,
    calculate_breakdown_from_slice,
    quantize_two_dp,
    slice_interval_minutes,
)
from bodyshift.business.models import (
    AuthenticatedUser,
    CalendarTokenData,
    ColleagueSummary,
    ComplianceWarningData,
    CoverageGap,
    EmployeeNormSummaryData,
    NotificationInput,
    NotificationItem,
    OverrideRequestData,
    ScheduleBudgetSummaryData,
    ScheduleDetailData,
    ScheduleSummaryItem,
    ScheduleValidationResult,
    ShiftChangeConfirmationItem,
    ShiftDetail,
    StoreOpeningHour,
    UnavailabilityItem,
)
from bodyshift.business.rules.competencies import (
    check_day_keyholder_coverage,
    check_nyansat_supervision_for_date,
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
    ShiftChangeConfirmationRecord,
    ShiftRecord,
    ShiftTypeRecord,
    StoreOpeningHourRecord,
    TimeEntryRecord,
    UnavailabilityRecord,
)
from bodyshift.data.uow import UnitOfWork, UnitOfWorkFactory

ROLLING_COMPLIANCE_WINDOW_DAYS = 125
MIN_OVERRIDE_JUSTIFICATION_LENGTH = 5
SHORT_NOTICE_DAYS = 28
VALID_CONFIRMATION_DECISIONS = frozenset({"ACCEPTER", "AFVIS"})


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


def _to_confirmation_item(
    record: ShiftChangeConfirmationRecord,
) -> ShiftChangeConfirmationItem:
    return ShiftChangeConfirmationItem(
        id=record.id,
        shift_id=record.shift_id,
        employee_id=record.employee_id,
        reason_type=record.reason_type,
        override_id=record.override_id,
        previous_starts_at=record.previous_starts_at,
        previous_ends_at=record.previous_ends_at,
        new_starts_at=record.new_starts_at,
        new_ends_at=record.new_ends_at,
        status=record.status,
        employee_note=record.employee_note,
        responded_at=record.responded_at,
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

    def _format_shift_window_da(
        self,
        starts_at: datetime,
        ends_at: datetime,
        local_date: date | None = None,
    ) -> tuple[str, str]:
        start_local = starts_at.astimezone(self._tz)
        end_local = ends_at.astimezone(self._tz)
        day = local_date or start_local.date()
        return day.strftime("%d/%m/%Y"), (
            f"{start_local.strftime('%H:%M')}–{end_local.strftime('%H:%M')}"
        )

    def _is_short_notice_edit(
        self,
        *,
        previous_starts_at: datetime,
        new_starts_at: datetime,
        now_utc: datetime | None = None,
    ) -> bool:
        """Return True when either original or new shift start is < 28 days away in Copenhagen."""
        now_local = (now_utc or datetime.now(UTC)).astimezone(self._tz)
        threshold = timedelta(days=SHORT_NOTICE_DAYS)
        orig_local = previous_starts_at.astimezone(self._tz)
        new_local = new_starts_at.astimezone(self._tz)
        return (orig_local - now_local) < threshold or (new_local - now_local) < threshold

    def _emit_ws_event(
        self,
        event: str,
        recipient_ids: Sequence[UUID] | None,
        data: dict[str, Any],
    ) -> None:
        if self._notification_service is not None:
            self._notification_service.emit_realtime_event(event, recipient_ids, data)

    def _cancel_swaps_and_prepare_notifications(
        self,
        uow: UnitOfWork,
        *,
        shift_id: UUID,
        date_str: str,
        reason_da: str,
    ) -> list[NotificationItem]:
        cancelled = uow.schedules.cancel_pending_swaps_for_shift(shift_id)
        if not cancelled or self._notification_service is None:
            return []

        affected_ids: list[UUID] = []
        seen: set[UUID] = set()
        for _swap_id, req_id, target_id in cancelled:
            for emp_id in (req_id, target_id):
                if emp_id is not None and emp_id not in seen:
                    seen.add(emp_id)
                    affected_ids.append(emp_id)

        if not affected_ids:
            return []

        return self._notification_service.persist_in_uow(
            uow,
            [
                NotificationInput(
                    recipient_id=emp_id,
                    category="SWAP_AND_SICK",
                    title_da=f"Vagtbytte annulleret ({date_str})",
                    body_da=reason_da,
                    link_path="/vagtbytte",
                )
                for emp_id in affected_ids
            ],
        )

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

    def evaluate_draft_in_uow(
        self,
        uow: UnitOfWork,
        *,
        schedule: ScheduleRecord,
        shifts: Sequence[ShiftRecord],
        shift_types: Mapping[UUID, ShiftTypeRecord],
        employees: Mapping[UUID, EmployeeRecord],
    ) -> tuple[list[ComplianceWarningData], list[CoverageGap]]:
        """Evaluate full compliance & coverage gaps inside an active UoW (used by templates)."""
        opening_hours = [
            _to_opening_hour(item) for item in uow.store_settings.get_opening_hours()
        ]
        return self._run_schedule_compliance(
            uow,
            schedule=schedule,
            shifts=shifts,
            shift_types=shift_types,
            employees=employees,
            opening_hours=opening_hours,
            context=CONTEXT_SCHEDULE_PUBLISH,
        )

    def _calculate_budget_summary(
        self,
        uow: UnitOfWork,
        *,
        shifts: Sequence[ShiftRecord],
        employees: Mapping[UUID, EmployeeRecord],
    ) -> ScheduleBudgetSummaryData:
        """Compute live per-employee norm hours and estimated store wage cost (US-08)."""
        settings_row = uow.store_settings.get_settings()
        evening_rate = (
            settings_row.supplement_evening_dkk
            if settings_row is not None
            else Decimal("29.00")
        )
        saturday_rate = (
            settings_row.supplement_saturday_dkk
            if settings_row is not None
            else Decimal("52.00")
        )
        sunday_holiday_rate = (
            settings_row.supplement_sunday_holiday_dkk
            if settings_row is not None
            else Decimal("58.00")
        )
        effective_tz = (
            settings_row.timezone
            if settings_row is not None and settings_row.timezone
            else self._store_timezone
        )
        weekly_budget = (
            settings_row.weekly_wage_budget_dkk if settings_row is not None else None
        )

        shifts_by_emp: dict[UUID, list[ShiftRecord]] = defaultdict(list)
        for shift in shifts:
            if shift.employee_id is not None and not shift.is_sick_reported:
                shifts_by_emp[shift.employee_id].append(shift)

        included_employees = sorted(
            (
                emp
                for emp in employees.values()
                if emp.role != "BUTIKSCHEF" and (emp.is_active or emp.id in shifts_by_emp)
            ),
            key=lambda emp: (emp.full_name.casefold(), str(emp.id)),
        )

        emp_summaries: list[EmployeeNormSummaryData] = []
        total_hours = Decimal("0.00")
        total_base = Decimal("0.00")
        total_supplements = Decimal("0.00")
        total_gross = Decimal("0.00")

        for emp in included_employees:
            normal_min = ZERO
            evening_min = ZERO
            saturday_min = ZERO
            sun_hol_min = ZERO

            for shift in shifts_by_emp.get(emp.id, ()):
                sliced = slice_interval_minutes(
                    clock_in_at=shift.starts_at,
                    clock_out_at=shift.ends_at,
                    break_minutes=shift.break_minutes,
                    supplement_evening_dkk=evening_rate,
                    supplement_saturday_dkk=saturday_rate,
                    supplement_sunday_holiday_dkk=sunday_holiday_rate,
                    store_timezone=effective_tz,
                )
                normal_min += sliced.normal_minutes
                evening_min += sliced.evening_minutes
                saturday_min += sliced.saturday_minutes
                sun_hol_min += sliced.sunday_holiday_minutes

            combined = SupplementMinuteSlice(
                normal_minutes=normal_min,
                evening_minutes=evening_min,
                saturday_minutes=saturday_min,
                sunday_holiday_minutes=sun_hol_min,
            )
            breakdown = calculate_breakdown_from_slice(
                combined,
                hourly_wage_dkk=emp.hourly_wage_dkk,
                supplement_evening_dkk=evening_rate,
                supplement_saturday_dkk=saturday_rate,
                supplement_sunday_holiday_dkk=sunday_holiday_rate,
            )
            est_base = quantize_two_dp((combined.total_net_minutes / SIXTY) * emp.hourly_wage_dkk)
            est_sup = breakdown.supplements_dkk
            est_gross = quantize_two_dp(est_base + est_sup)

            emp_summaries.append(
                EmployeeNormSummaryData(
                    employee_id=emp.id,
                    full_name=emp.full_name,
                    contract_weekly_hours=emp.contract_weekly_hours,
                    planned_net_hours=breakdown.total_net_hours,
                    estimated_base_pay_dkk=est_base,
                    estimated_supplements_dkk=est_sup,
                    estimated_gross_pay_dkk=est_gross,
                )
            )
            total_hours += breakdown.total_net_hours
            total_base += est_base
            total_supplements += est_sup
            total_gross += est_gross

        return ScheduleBudgetSummaryData(
            total_planned_hours=quantize_two_dp(total_hours),
            total_base_pay_dkk=quantize_two_dp(total_base),
            total_supplements_dkk=quantize_two_dp(total_supplements),
            total_gross_pay_dkk=quantize_two_dp(total_gross),
            weekly_wage_budget_dkk=weekly_budget,
            employees=tuple(emp_summaries),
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

    def publish_schedule(
        self,
        schedule_id: UUID,
        *,
        manager_id: UUID,
        actor_role: str = "BUTIKSCHEF",
        override: OverrideRequestData | None = None,
    ) -> ScheduleSummaryItem:
        """Publish a KLADDE schedule as SSOT (UDGIVET), notifying staff & emitting WS (US-06)."""
        notifications_to_dispatch: list[NotificationItem] = []

        try:
            with self._uow_factory() as uow:
                schedule = uow.schedules.get_schedule(schedule_id)
                if schedule is None:
                    raise NotFoundError("Vagtplanen blev ikke fundet.")
                if schedule.status == "UDGIVET":
                    raise ConflictError(
                        "Vagtplanen er allerede udgivet.",
                        code="SCHEDULE_ALREADY_PUBLISHED",
                    )

                shifts = uow.schedules.list_shifts_for_schedule(schedule_id)
                shift_types = {st.id: st for st in uow.store_settings.list_shift_types()}
                employees = {
                    emp.id: emp for emp in uow.employees.list_all_with_competencies()
                }
                opening_hours = [
                    _to_opening_hour(item) for item in uow.store_settings.get_opening_hours()
                ]

                warnings, _gaps = self._run_schedule_compliance(
                    uow,
                    schedule=schedule,
                    shifts=shifts,
                    shift_types=shift_types,
                    employees=employees,
                    opening_hours=opening_hours,
                    context=CONTEXT_SCHEDULE_PUBLISH,
                )
                blocking_warnings = [w for w in warnings if w.severity == "BLOCKING"]

                override_justification = self._validate_override(
                    blocking_warnings=blocking_warnings,
                    override=override,
                    actor_role=actor_role,
                    manager_id=manager_id,
                )

                overridden_emp_ids: set[UUID] = set()
                if override_justification is not None:
                    pending_confs = uow.schedules.list_change_confirmations(
                        status="AFVENTER_MEDARBEJDER",
                        shift_ids=[s.id for s in shifts],
                    )
                    shifts_with_pending = {c.shift_id for c in pending_confs}

                    for warn in blocking_warnings:
                        inserted_ov = uow.schedules.insert_compliance_override(
                            context_type="SCHEDULE_PUBLISH",
                            schedule_id=schedule.id,
                            shift_id=None,
                            swap_request_id=None,
                            rule_code=warn.rule_code,
                            warning_message_da=warn.message_da,
                            justification=override_justification,
                            manager_id=manager_id,
                        )
                        if warn.employee_id is None:
                            continue
                        matching_shifts = [
                            s
                            for s in shifts
                            if s.employee_id == warn.employee_id
                            and (warn.local_date is None or s.local_date == warn.local_date)
                        ]
                        if not matching_shifts:
                            matching_shifts = [
                                s for s in shifts if s.employee_id == warn.employee_id
                            ][:1]
                        for affected_shift in matching_shifts:
                            if affected_shift.id in shifts_with_pending:
                                continue
                            uow.schedules.create_change_confirmation(
                                shift_id=affected_shift.id,
                                employee_id=warn.employee_id,
                                reason_type="EMERGENCY_OVERRIDE",
                                override_id=inserted_ov.id,
                                previous_starts_at=None,
                                previous_ends_at=None,
                                new_starts_at=affected_shift.starts_at,
                                new_ends_at=affected_shift.ends_at,
                            )
                            shifts_with_pending.add(affected_shift.id)
                            overridden_emp_ids.add(warn.employee_id)

                published_at = datetime.now(UTC)
                updated_schedule = uow.schedules.update_schedule_status(
                    schedule_id,
                    status="UDGIVET",
                    published_by=manager_id,
                    published_at=published_at,
                )
                if updated_schedule is None:
                    raise NotFoundError("Vagtplanen blev ikke fundet.")

                if schedule.planning_period_id is not None:
                    uow.planning.update_period_status(
                        schedule.planning_period_id,
                        status="PUBLISHED",
                    )

                if self._notification_service is not None:
                    assigned_emp_ids = {
                        s.employee_id for s in shifts if s.employee_id is not None
                    }
                    recipient_ids = sorted(
                        {
                            emp.id
                            for emp in employees.values()
                            if emp.is_active
                            and (emp.id != manager_id or emp.id in assigned_emp_ids)
                        },
                        key=str,
                    )
                    notif_inputs: list[NotificationInput] = []
                    for emp_id in recipient_ids:
                        if emp_id in overridden_emp_ids:
                            body_da = (
                                f"Vagtplanen \"{updated_schedule.name}\" er nu udgivet med "
                                "nød-override på en af dine vagter. Åbn Min vagtplan for at "
                                "se dine vagter og acceptere eller afvise vagten."
                            )
                        else:
                            body_da = (
                                f"Vagtplanen \"{updated_schedule.name}\" er nu udgivet. "
                                "Se dine opdaterede vagter i Min vagtplan."
                            )
                        notif_inputs.append(
                            NotificationInput(
                                recipient_id=emp_id,
                                category="CRITICAL_SHIFT",
                                title_da=f"Ny vagtplan udgivet: {updated_schedule.name}",
                                body_da=body_da,
                                link_path="/min-vagtplan",
                            )
                        )
                    notifications_to_dispatch.extend(
                        self._notification_service.persist_in_uow(uow, notif_inputs)
                    )

                summary = _to_schedule_summary(updated_schedule)
        except (
            ComplianceViolationError,
            ConflictError,
            ForbiddenError,
            NotFoundError,
            ValidationError,
        ):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        if notifications_to_dispatch and self._notification_service is not None:
            self._notification_service.dispatch_notifications(notifications_to_dispatch)
        self._emit_ws_event(
            "schedule.published",
            None,
            {
                "schedule_id": str(summary.id),
                "name": summary.name,
                "start_date": summary.start_date.isoformat(),
                "end_date": summary.end_date.isoformat(),
                "published_at": (
                    summary.published_at.isoformat() if summary.published_at is not None else None
                ),
            },
        )
        return summary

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

                budget_summary = (
                    self._calculate_budget_summary(
                        uow,
                        shifts=shifts,
                        employees=employees,
                    )
                    if is_manager
                    else None
                )

                return ScheduleDetailData(
                    schedule=_to_schedule_summary(schedule),
                    shifts=enriched_shifts,
                    coverage_gaps=coverage_gaps,
                    warnings=warnings,
                    unavailability=unavailability,
                    budget_summary=budget_summary,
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
                notified_emp_ids: set[UUID] = set()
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
                    if created.employee_id is not None:
                        notified_emp_ids.add(created.employee_id)

                if (
                    schedule.status == "UDGIVET"
                    and created.employee_id is not None
                    and created.employee_id not in notified_emp_ids
                    and self._notification_service is not None
                ):
                    date_str, time_range = self._format_shift_window_da(
                        created.starts_at, created.ends_at, created.local_date
                    )
                    notifications_to_dispatch.extend(
                        self._notification_service.persist_in_uow(
                            uow,
                            [
                                NotificationInput(
                                    recipient_id=created.employee_id,
                                    category="CRITICAL_SHIFT",
                                    title_da=f"Ny vagt tilføjet ({date_str})",
                                    body_da=(
                                        f"Butikschefen har tilføjet en ny vagt til dig d. "
                                        f"{date_str} ({time_range}) i den udgivne vagtplan."
                                    ),
                                    link_path="/min-vagtplan",
                                )
                            ],
                        )
                    )

                is_published = schedule.status == "UDGIVET"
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
        if is_published:
            self._emit_ws_event(
                "shift.updated",
                None,
                {
                    "shift_id": str(result.id),
                    "schedule_id": str(result.schedule_id),
                    "action": "created",
                    "version": result.version,
                },
            )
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
                notified_emp_ids: set[UUID] = set()
                created_override_conf = False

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
                        created_override_conf = True
                    notifications_to_dispatch.extend(persisted_notifs)
                    if updated.employee_id is not None:
                        notified_emp_ids.add(updated.employee_id)

                is_published = schedule.status == "UDGIVET"
                if is_published:
                    core_changed = (
                        updated.starts_at != existing.starts_at
                        or updated.ends_at != existing.ends_at
                        or updated.employee_id != existing.employee_id
                        or updated.shift_type_id != existing.shift_type_id
                        or updated.break_minutes != existing.break_minutes
                    )
                    time_changed = (
                        updated.starts_at != existing.starts_at
                        or updated.ends_at != existing.ends_at
                    )
                    reassigned = updated.employee_id != existing.employee_id

                    old_date_str, old_range = self._format_shift_window_da(
                        existing.starts_at, existing.ends_at, existing.local_date
                    )
                    new_date_str, new_range = self._format_shift_window_da(
                        updated.starts_at, updated.ends_at, updated.local_date
                    )

                    # 1. Emit .ics cancellation tombstone when removing/replacing previous assignee
                    if existing.employee_id is not None and reassigned:
                        uow.schedules.create_tombstone(
                            shift_id=existing.id,
                            employee_id=existing.employee_id,
                            starts_at=existing.starts_at,
                            ends_at=existing.ends_at,
                            sequence=updated.version,
                        )
                        if self._notification_service is not None:
                            notifications_to_dispatch.extend(
                                self._notification_service.persist_in_uow(
                                    uow,
                                    [
                                        NotificationInput(
                                            recipient_id=existing.employee_id,
                                            category="CRITICAL_SHIFT",
                                            title_da=f"Vagt fjernet fra din plan ({old_date_str})",
                                            body_da=(
                                                f"Butikschefen har fjernet dig fra vagten d. "
                                                f"{old_date_str} ({old_range}) i den udgivne "
                                                "vagtplan."
                                            ),
                                            link_path="/min-vagtplan",
                                        )
                                    ],
                                )
                            )

                    # 2. Cancel pending swap/claim requests when any core shift field changes
                    if core_changed:
                        notifications_to_dispatch.extend(
                            self._cancel_swaps_and_prepare_notifications(
                                uow,
                                shift_id=updated.id,
                                date_str=new_date_str,
                                reason_da=(
                                    f"En afventende bytteanmodning på vagten d. {old_date_str} "
                                    "er blevet annulleret, fordi butikschefen ændrede vagten."
                                ),
                            )
                        )

                    # 3. < 4 weeks (< 28 days) published-shift time change requires accept/decline
                    if (
                        time_changed
                        and not reassigned
                        and updated.employee_id is not None
                        and not created_override_conf
                        and self._is_short_notice_edit(
                            previous_starts_at=existing.starts_at,
                            new_starts_at=updated.starts_at,
                        )
                    ):
                        short_conf = uow.schedules.create_change_confirmation(
                            shift_id=updated.id,
                            employee_id=updated.employee_id,
                            reason_type="SHORT_NOTICE_EDIT",
                            override_id=None,
                            previous_starts_at=existing.starts_at,
                            previous_ends_at=existing.ends_at,
                            new_starts_at=updated.starts_at,
                            new_ends_at=updated.ends_at,
                        )
                        pending_by_shift[updated.id] = short_conf.id
                        if self._notification_service is not None:
                            notifications_to_dispatch.extend(
                                self._notification_service.persist_in_uow(
                                    uow,
                                    [
                                        NotificationInput(
                                            recipient_id=updated.employee_id,
                                            category="CRITICAL_SHIFT",
                                            title_da=(
                                                f"Vagtændring med kort varsel ({new_date_str})"
                                            ),
                                            body_da=(
                                                f"Butikschefen har ændret din udgivne vagt fra "
                                                f"{old_date_str} ({old_range}) til {new_date_str} "
                                                f"({new_range}) med under 4 ugers varsel. "
                                                "Åbn Min vagtplan for at acceptere eller afvise."
                                            ),
                                            link_path="/min-vagtplan",
                                        )
                                    ],
                                )
                            )
                            notified_emp_ids.add(updated.employee_id)

                    # 4. Standard change/assignment notification for published shift edits
                    if (
                        updated.employee_id is not None
                        and updated.employee_id not in notified_emp_ids
                        and self._notification_service is not None
                    ):
                        if reassigned:
                            title_da = f"Ny vagt tildelt ({new_date_str})"
                            body_da = (
                                f"Butikschefen har tildelt dig vagten d. {new_date_str} "
                                f"({new_range}) i den udgivne vagtplan."
                            )
                        else:
                            title_da = f"Din vagt er ændret ({new_date_str})"
                            body_da = (
                                f"Butikschefen har opdateret din udgivne vagt d. {new_date_str} "
                                f"(ny tid: {new_range}, pause: {updated.break_minutes} min.)."
                            )
                        notifications_to_dispatch.extend(
                            self._notification_service.persist_in_uow(
                                uow,
                                [
                                    NotificationInput(
                                        recipient_id=updated.employee_id,
                                        category="CRITICAL_SHIFT",
                                        title_da=title_da,
                                        body_da=body_da,
                                        link_path="/min-vagtplan",
                                    )
                                ],
                            )
                        )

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
        if is_published:
            self._emit_ws_event(
                "shift.updated",
                None,
                {
                    "shift_id": str(result.id),
                    "schedule_id": str(result.schedule_id),
                    "action": "updated",
                    "version": result.version,
                },
            )
        return result

    def delete_shift(self, shift_id: UUID) -> None:
        """Delete a shift, enforcing FR-012/FR-013 checks, swap cancellation & tombstones."""
        notifications_to_dispatch: list[NotificationItem] = []
        ws_payload: dict[str, Any] | None = None

        try:
            with self._uow_factory() as uow:
                existing = uow.schedules.get_shift(shift_id, for_update=True)
                if existing is None:
                    raise NotFoundError("Vagten blev ikke fundet.")

                schedule = uow.schedules.get_schedule(existing.schedule_id)
                is_published = schedule is not None and schedule.status == "UDGIVET"

                if (
                    is_published
                    and existing.employee_id is not None
                    and not existing.is_sick_reported
                ):
                    schedule_shifts = uow.schedules.list_shifts_for_schedule(existing.schedule_id)
                    shift_types = {st.id: st for st in uow.store_settings.list_shift_types()}
                    employees = {
                        e.id: _to_rule_employee(e)
                        for e in uow.employees.list_all_with_competencies()
                    }
                    opening_hours = [
                        _to_opening_hour(item) for item in uow.store_settings.get_opening_hours()
                    ]
                    before_shifts = [_to_rule_shift(s, shift_types) for s in schedule_shifts]
                    after_shifts = [s for s in before_shifts if s.id != shift_id]

                    before_keys = {
                        (w.rule_code, w.employee_id, w.local_date, w.message_da)
                        for w in [
                            *check_day_keyholder_coverage(
                                local_date=existing.local_date,
                                shifts=before_shifts,
                                employees=employees,
                                opening_hours=opening_hours,
                                day_severity="BLOCKING",
                                store_timezone=self._store_timezone,
                            ),
                            *check_nyansat_supervision_for_date(
                                local_date=existing.local_date,
                                shifts=before_shifts,
                                employees=employees,
                                store_timezone=self._store_timezone,
                            ),
                        ]
                    }
                    after_warnings = [
                        *check_day_keyholder_coverage(
                            local_date=existing.local_date,
                            shifts=after_shifts,
                            employees=employees,
                            opening_hours=opening_hours,
                            day_severity="BLOCKING",
                            store_timezone=self._store_timezone,
                        ),
                        *check_nyansat_supervision_for_date(
                            local_date=existing.local_date,
                            shifts=after_shifts,
                            employees=employees,
                            store_timezone=self._store_timezone,
                        ),
                    ]
                    new_violations = [
                        w
                        for w in after_warnings
                        if (w.rule_code, w.employee_id, w.local_date, w.message_da)
                        not in before_keys
                    ]
                    if new_violations:
                        raise ComplianceViolationError(new_violations)

                date_str, time_range = self._format_shift_window_da(
                    existing.starts_at, existing.ends_at, existing.local_date
                )

                # Cancel pending swaps BEFORE deleting (captures participants before CASCADE)
                if is_published:
                    notifications_to_dispatch.extend(
                        self._cancel_swaps_and_prepare_notifications(
                            uow,
                            shift_id=shift_id,
                            date_str=date_str,
                            reason_da=(
                                f"En afventende bytteanmodning på vagten d. {date_str} "
                                "er blevet annulleret, fordi vagten blev slettet af butikschefen."
                            ),
                        )
                    )

                deleted = uow.schedules.delete_shift(shift_id)
                if not deleted:
                    raise NotFoundError("Vagten blev ikke fundet.")

                if is_published:
                    if existing.employee_id is not None:
                        uow.schedules.create_tombstone(
                            shift_id=existing.id,
                            employee_id=existing.employee_id,
                            starts_at=existing.starts_at,
                            ends_at=existing.ends_at,
                            sequence=existing.version + 1,
                        )
                        if self._notification_service is not None:
                            notifications_to_dispatch.extend(
                                self._notification_service.persist_in_uow(
                                    uow,
                                    [
                                        NotificationInput(
                                            recipient_id=existing.employee_id,
                                            category="CRITICAL_SHIFT",
                                            title_da=f"Vagt slettet ({date_str})",
                                            body_da=(
                                                f"Din udgivne vagt d. {date_str} ({time_range}) "
                                                "er blevet fjernet af butikschefen."
                                            ),
                                            link_path="/min-vagtplan",
                                        )
                                    ],
                                )
                            )
                    ws_payload = {
                        "shift_id": str(existing.id),
                        "schedule_id": str(existing.schedule_id),
                        "action": "deleted",
                    }
        except (ComplianceViolationError, NotFoundError):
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

        if notifications_to_dispatch and self._notification_service is not None:
            self._notification_service.dispatch_notifications(notifications_to_dispatch)
        if ws_payload is not None:
            self._emit_ws_event("shift.updated", None, ws_payload)

    def list_change_confirmations(
        self,
        caller: AuthenticatedUser,
    ) -> list[ShiftChangeConfirmationItem]:
        """List shift-change confirmations (all store items for manager; own items for staff)."""
        emp_filter = None if caller.role == "BUTIKSCHEF" else caller.id
        try:
            with self._uow_factory() as uow:
                records = uow.schedules.list_change_confirmations(employee_id=emp_filter)
                return [_to_confirmation_item(rec) for rec in records]
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def respond_to_change_confirmation(
        self,
        caller: AuthenticatedUser,
        confirmation_id: UUID,
        *,
        decision: str,
        note: str | None = None,
    ) -> ShiftChangeConfirmationItem:
        """Accept or decline an EMERGENCY_OVERRIDE or SHORT_NOTICE_EDIT confirmation (FR-012)."""
        if decision not in VALID_CONFIRMATION_DECISIONS:
            raise ValidationError("Ugyldigt svar. Vælg venligst ACCEPTER eller AFVIS.")

        clean_note = note.strip() if note is not None and note.strip() else None
        notifications_to_dispatch: list[NotificationItem] = []
        ws_payload: dict[str, Any] | None = None

        try:
            with self._uow_factory() as uow:
                conf = uow.schedules.get_change_confirmation(confirmation_id)
                if conf is None:
                    raise NotFoundError("Bekræftelsesanmodningen blev ikke fundet.")
                if conf.employee_id != caller.id:
                    raise ForbiddenError(
                        "Du kan kun besvare dine egne vagtbekræftelser.",
                        code="FORBIDDEN_OWNERSHIP",
                    )
                if conf.status != "AFVENTER_MEDARBEJDER":
                    raise ConflictError(
                        "Denne vagtbekræftelse er allerede besvaret.",
                        code="CONFIRMATION_ALREADY_DECIDED",
                    )

                shift = uow.schedules.get_shift(conf.shift_id, for_update=True)
                if shift is None:
                    raise NotFoundError("Vagten blev ikke fundet.")
                schedule = uow.schedules.get_schedule(shift.schedule_id)
                is_published = schedule is not None and schedule.status == "UDGIVET"

                employees = uow.employees.list_all_with_competencies()
                active_manager_ids = [
                    emp.id for emp in employees if emp.is_active and emp.role == "BUTIKSCHEF"
                ]

                date_str, time_range = self._format_shift_window_da(
                    shift.starts_at, shift.ends_at, shift.local_date
                )
                note_suffix = f" Kommentar: \"{clean_note}\"" if clean_note else ""

                if decision == "ACCEPTER":
                    updated_conf = uow.schedules.update_change_confirmation_status(
                        confirmation_id,
                        status="ACCEPTERET",
                        employee_note=clean_note,
                    )
                    if updated_conf is None:
                        raise NotFoundError("Bekræftelsesanmodningen blev ikke fundet.")

                    if self._notification_service is not None and active_manager_ids:
                        notifications_to_dispatch.extend(
                            self._notification_service.persist_in_uow(
                                uow,
                                [
                                    NotificationInput(
                                        recipient_id=mgr_id,
                                        category="CRITICAL_SHIFT",
                                        title_da=(
                                            f"{caller.full_name} har accepteret vagtændring "
                                            f"({date_str})"
                                        ),
                                        body_da=(
                                            f"{caller.full_name} har accepteret vagten d. "
                                            f"{date_str} ({time_range}).{note_suffix}"
                                        ),
                                        link_path="/planlaegger",
                                    )
                                    for mgr_id in active_manager_ids
                                ],
                            )
                        )
                    ws_payload = {
                        "shift_id": str(shift.id),
                        "schedule_id": str(shift.schedule_id),
                        "action": "confirmation_accepted",
                        "version": shift.version,
                    }
                else:
                    updated_conf = uow.schedules.update_change_confirmation_status(
                        confirmation_id,
                        status="AFVIST",
                        employee_note=clean_note,
                    )
                    if updated_conf is None:
                        raise NotFoundError("Bekræftelsesanmodningen blev ikke fundet.")

                    reverted = False
                    updated_shift: ShiftRecord | None = None

                    if (
                        conf.reason_type == "SHORT_NOTICE_EDIT"
                        and conf.previous_starts_at is not None
                        and conf.previous_ends_at is not None
                    ):
                        # Check whether reverting to prior times would cause a double-booking
                        overlapping = [
                            s
                            for s in uow.schedules.list_shifts_in_window(
                                conf.previous_starts_at,
                                conf.previous_ends_at,
                                employee_id=conf.employee_id,
                            )
                            if s.id != shift.id and not s.is_sick_reported
                        ]
                        if not overlapping:
                            prev_local_date = conf.previous_starts_at.astimezone(self._tz).date()
                            updated_shift = uow.schedules.update_shift(
                                shift.id,
                                local_date=prev_local_date,
                                starts_at=conf.previous_starts_at,
                                ends_at=conf.previous_ends_at,
                                increment_version=True,
                            )
                            reverted = True

                    if not reverted:
                        # EMERGENCY_OVERRIDE decline OR SHORT_NOTICE_EDIT revert collision:
                        # unassign employee (creating "Ikke dækket" gap) + .ics tombstone
                        updated_shift = uow.schedules.update_shift(
                            shift.id,
                            employee_id=None,
                            increment_version=True,
                        )
                        if is_published and updated_shift is not None:
                            uow.schedules.create_tombstone(
                                shift_id=shift.id,
                                employee_id=conf.employee_id,
                                starts_at=shift.starts_at,
                                ends_at=shift.ends_at,
                                sequence=updated_shift.version,
                            )

                    notifications_to_dispatch.extend(
                        self._cancel_swaps_and_prepare_notifications(
                            uow,
                            shift_id=shift.id,
                            date_str=date_str,
                            reason_da=(
                                f"En afventende bytteanmodning på vagten d. {date_str} er "
                                "annulleret, fordi medarbejderen afviste vagtændringen."
                            ),
                        )
                    )

                    if self._notification_service is not None and active_manager_ids:
                        if reverted and conf.previous_starts_at and conf.previous_ends_at:
                            prev_d, prev_r = self._format_shift_window_da(
                                conf.previous_starts_at, conf.previous_ends_at
                            )
                            mgr_title = (
                                f"Vagtændring afvist af {caller.full_name} ({prev_d})"
                            )
                            mgr_body = (
                                f"{caller.full_name} har afvist varselsændringen (< 4 uger). "
                                f"Vagten er automatisk tilbageført til {prev_d} ({prev_r})."
                                f"{note_suffix}"
                            )
                        elif conf.reason_type == "EMERGENCY_OVERRIDE":
                            mgr_title = (
                                f"Akut: {caller.full_name} afviste nød-override ({date_str})"
                            )
                            mgr_body = (
                                f"{caller.full_name} har afvist vagten d. {date_str} "
                                f"({time_range}) efter nød-override. Vagten er nu Ikke dækket."
                                f"{note_suffix}"
                            )
                        else:
                            mgr_title = (
                                f"Akut: {caller.full_name} afviste vagtændring ({date_str})"
                            )
                            mgr_body = (
                                f"{caller.full_name} har afvist varselsændringen (< 4 uger) d. "
                                f"{date_str}, og det oprindelige tidspunkt overlapper nu en anden "
                                f"vagt. Vagten er derfor markeret som Ikke dækket.{note_suffix}"
                            )

                        notifications_to_dispatch.extend(
                            self._notification_service.persist_in_uow(
                                uow,
                                [
                                    NotificationInput(
                                        recipient_id=mgr_id,
                                        category="CRITICAL_SHIFT",
                                        title_da=mgr_title,
                                        body_da=mgr_body,
                                        link_path="/planlaegger",
                                    )
                                    for mgr_id in active_manager_ids
                                ],
                            )
                        )

                    ws_payload = {
                        "shift_id": str(shift.id),
                        "schedule_id": str(shift.schedule_id),
                        "action": "confirmation_declined",
                        "version": (
                            updated_shift.version if updated_shift is not None else shift.version
                        ),
                    }

                item = _to_confirmation_item(updated_conf)
        except (ConflictError, ForbiddenError, NotFoundError, ValidationError):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        if notifications_to_dispatch and self._notification_service is not None:
            self._notification_service.dispatch_notifications(notifications_to_dispatch)
        if ws_payload is not None:
            self._emit_ws_event("shift.updated", None, ws_payload)
        return item

    def get_my_shifts(self, caller: AuthenticatedUser) -> list[ShiftDetail]:
        """Return caller's published (`UDGIVET`) shifts with overlapping co-workers (US-07)."""
        try:
            with self._uow_factory() as uow:
                my_shifts = uow.schedules.list_published_shifts_for_employee(caller.id)
                if not my_shifts:
                    return []

                min_start = min(s.starts_at for s in my_shifts)
                max_end = max(s.ends_at for s in my_shifts)
                overlapping_published = uow.schedules.list_shifts_in_window(
                    min_start,
                    max_end,
                    schedule_status="UDGIVET",
                )
                shift_types = {st.id: st for st in uow.store_settings.list_shift_types()}
                employees = {
                    emp.id: emp for emp in uow.employees.list_all_with_competencies()
                }
                pending_confs = uow.schedules.list_change_confirmations(
                    employee_id=caller.id,
                    status="AFVENTER_MEDARBEJDER",
                    shift_ids=[s.id for s in my_shifts],
                )
                pending_by_shift: dict[UUID, UUID] = {}
                for conf in pending_confs:
                    pending_by_shift.setdefault(conf.shift_id, conf.id)

                return [
                    _enrich_shift(
                        shift,
                        shift_types_by_id=shift_types,
                        employees_by_id=employees,
                        all_shifts=overlapping_published,
                        pending_confirmations_by_shift=pending_by_shift,
                    )
                    for shift in my_shifts
                ]
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def _build_calendar_token_data(self, token: str) -> CalendarTokenData:
        feed_path = f"/api/v1/calendar/{token}.ics"
        return CalendarTokenData(
            calendar_token=token,
            subscription_path=feed_path,
            download_path=feed_path,
        )

    def get_or_init_calendar_token(self, caller: AuthenticatedUser) -> CalendarTokenData:
        """Return caller's existing `.ics` token or lazily generate a 256-bit secret token."""
        try:
            with self._uow_factory() as uow:
                emp = uow.employees.get_by_id(caller.id)
                if emp is None or not emp.is_active:
                    raise NotFoundError("Medarbejderen blev ikke fundet.")

                token = emp.calendar_token
                if not token:
                    token = secrets.token_urlsafe(32)
                    updated = uow.employees.update_calendar_token(caller.id, token)
                    if updated is None:
                        raise NotFoundError("Medarbejderen blev ikke fundet.")
                return self._build_calendar_token_data(token)
        except NotFoundError:
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def rotate_calendar_token(self, caller: AuthenticatedUser) -> CalendarTokenData:
        """Issue a fresh 256-bit `.ics` token, immediately invalidating any previous link."""
        try:
            with self._uow_factory() as uow:
                emp = uow.employees.get_by_id(caller.id)
                if emp is None or not emp.is_active:
                    raise NotFoundError("Medarbejderen blev ikke fundet.")

                new_token = secrets.token_urlsafe(32)
                updated = uow.employees.update_calendar_token(caller.id, new_token)
                if updated is None:
                    raise NotFoundError("Medarbejderen blev ikke fundet.")
                return self._build_calendar_token_data(new_token)
        except NotFoundError:
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def render_ics_feed_by_token(self, calendar_token: str) -> str:
        """Render RFC 5545 `.ics` feed for an active employee's secret token (404 if invalid)."""
        cleaned = calendar_token.strip()
        if not cleaned:
            raise NotFoundError("Kalenderlinket er ugyldigt eller tilbagekaldt.")

        try:
            with self._uow_factory() as uow:
                emp = uow.employees.get_by_calendar_token(cleaned)
                if emp is None or not emp.is_active:
                    raise NotFoundError("Kalenderlinket er ugyldigt eller tilbagekaldt.")

                published_shifts = [
                    s
                    for s in uow.schedules.list_published_shifts_for_employee(emp.id)
                    if not s.is_sick_reported
                ]

                ics_events: list[IcsShiftEvent] = []
                if published_shifts:
                    min_start = min(s.starts_at for s in published_shifts)
                    max_end = max(s.ends_at for s in published_shifts)
                    overlapping_published = uow.schedules.list_shifts_in_window(
                        min_start,
                        max_end,
                        schedule_status="UDGIVET",
                    )
                    shift_types = {st.id: st for st in uow.store_settings.list_shift_types()}
                    employees = {
                        e.id: e for e in uow.employees.list_all_with_competencies()
                    }

                    for shift in published_shifts:
                        st = shift_types[shift.shift_type_id]
                        co_worker_names: list[str] = []
                        seen_ids: set[UUID] = set()
                        for other in overlapping_published:
                            if (
                                other.id == shift.id
                                or other.employee_id is None
                                or other.is_sick_reported
                                or other.employee_id == emp.id
                                or other.employee_id in seen_ids
                            ):
                                continue
                            if other.starts_at < shift.ends_at and other.ends_at > shift.starts_at:
                                other_emp = employees.get(other.employee_id)
                                if other_emp is not None and other_emp.full_name.strip():
                                    seen_ids.add(other.employee_id)
                                    co_worker_names.append(other_emp.full_name.strip().split()[0])
                        co_worker_names.sort(key=str.lower)

                        ics_events.append(
                            IcsShiftEvent(
                                shift_id=shift.id,
                                shift_type_name_da=st.name_da,
                                starts_at=shift.starts_at,
                                ends_at=shift.ends_at,
                                break_minutes=shift.break_minutes,
                                version=shift.version,
                                co_worker_first_names=tuple(co_worker_names),
                                updated_at=shift.updated_at,
                            )
                        )

                now_utc = datetime.now(UTC)
                since_utc = now_utc - timedelta(days=TOMBSTONE_RETENTION_DAYS)
                tombstone_records = uow.schedules.list_tombstones_for_employee(
                    emp.id,
                    since=since_utc,
                )
                ics_tombstones = [
                    IcsCancellationTombstone(
                        shift_id=tomb.shift_id,
                        starts_at=tomb.starts_at,
                        ends_at=tomb.ends_at,
                        sequence=tomb.sequence,
                        cancelled_at=tomb.cancelled_at,
                    )
                    for tomb in tombstone_records
                ]

                return build_ics_calendar(
                    ics_events,
                    ics_tombstones,
                    timezone_name=self._store_timezone,
                    now_utc=now_utc,
                )
        except NotFoundError:
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc
