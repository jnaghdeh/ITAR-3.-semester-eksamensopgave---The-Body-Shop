"""Digital time tracking, ±5 min auto-approval & deviation service (T107, US-18, FR-029/030).

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Enforces:
- Active clock-in linked to caller's own published shift (inheriting `shift.break_minutes`)
  or unscheduled work (`break_minutes=0` on clock-in), blocking simultaneous double clock-in
  (`409 ALREADY_CLOCKED_IN`) and locked/exported pay periods (`409 PAYROLL_PERIOD_LOCKED`)
- Clock-out evaluating ±5 minute tolerance (`<= 300s` on both start and end) for automatic
  approval (`GODKENDT` / `AUTO_WITHIN_5M`), otherwise routing to `AFVENTER_GODKENDELSE`
- Break-minute auto-reset to `0` when a `>= 6h` planned shift clocks `< 6h` (unless explicitly
  overridden), and default `30` min break on unscheduled shifts `>= 6h` (`FR-029`)
- Post-shift deviation submission allowed on `REGISTRERET` (missed clock-out),
  `AFVENTER_GODKENDELSE`, `AFVIST_RETUR`, and `GODKENDT` (`AUTO_WITHIN_5M`) prior to payroll
  export, blocked with `409` once `MANAGER_APPROVED` or period exported (`FR-030`)
- Immutable before/after JSON snapshots persisted in `time_entry_audit_logs` on every transition
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any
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
from bodyshift.business.exporters.salary_csv import calculate_entry_supplements
from bodyshift.business.models import (
    AuthenticatedUser,
    NotificationInput,
    TimeControlPeriodData,
    TimeEntryDetailItem,
    TimeEntryItem,
)
from bodyshift.business.services.notification_service import NotificationService
from bodyshift.data.db import (
    CheckViolationError,
    DataError,
    DataUnavailableError,
    ForeignKeyViolationError,
    UniqueViolationError,
)
from bodyshift.data.records import EmployeeRecord, ShiftRecord, TimeEntryRecord
from bodyshift.data.repositories.time_entry_repo import PAY_PERIOD_PATTERN
from bodyshift.data.uow import UnitOfWorkFactory

MANAGER_ROLE = "BUTIKSCHEF"
AUTO_APPROVE_TOLERANCE_SECONDS = 300.0
SIX_HOURS_SECONDS = 6 * 3600.0
DEFAULT_LONG_SHIFT_BREAK_MINUTES = 30
MAX_BREAK_MINUTES = 239
MIN_DEVIATION_COMMENT_LEN = 3
DEFAULT_EVENING_SUPPLEMENT_DKK = Decimal("29.00")
DEFAULT_SATURDAY_SUPPLEMENT_DKK = Decimal("52.00")
DEFAULT_SUNDAY_HOLIDAY_SUPPLEMENT_DKK = Decimal("58.00")
VALID_MANAGER_DECISIONS = frozenset({"GODKEND", "RETURNER"})

BLOCKING_TIME_ENTRY_STATUSES = frozenset(
    {"REGISTRERET", "AFVENTER_GODKENDELSE", "AFVIST_RETUR"}
)


def _to_time_entry_item(record: TimeEntryRecord) -> TimeEntryItem:
    return TimeEntryItem(
        id=record.id,
        employee_id=record.employee_id,
        shift_id=record.shift_id,
        pay_period=record.pay_period,
        clock_in_at=record.clock_in_at,
        clock_out_at=record.clock_out_at,
        break_minutes=record.break_minutes,
        requested_clock_in_at=record.requested_clock_in_at,
        requested_clock_out_at=record.requested_clock_out_at,
        deviation_comment=record.deviation_comment,
        manager_note=record.manager_note,
        status=record.status,
        approval_source=record.approval_source,
        approved_by=record.approved_by,
        approved_at=record.approved_at,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _iso_or_none(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(UTC).isoformat()


def _snapshot_entry(record: TimeEntryRecord) -> dict[str, Any]:
    """Build a JSON-serializable immutable audit snapshot of a `TimeEntryRecord`."""
    return {
        "id": str(record.id),
        "employee_id": str(record.employee_id),
        "shift_id": str(record.shift_id) if record.shift_id is not None else None,
        "pay_period": record.pay_period,
        "clock_in_at": _iso_or_none(record.clock_in_at),
        "clock_out_at": _iso_or_none(record.clock_out_at),
        "break_minutes": record.break_minutes,
        "requested_clock_in_at": _iso_or_none(record.requested_clock_in_at),
        "requested_clock_out_at": _iso_or_none(record.requested_clock_out_at),
        "deviation_comment": record.deviation_comment,
        "manager_note": record.manager_note,
        "status": record.status,
        "approval_source": record.approval_source,
        "approved_by": str(record.approved_by) if record.approved_by is not None else None,
        "approved_at": _iso_or_none(record.approved_at),
    }


def _ensure_utc(value: datetime, field_label: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValidationError(f"{field_label} skal angives med tidszone (ISO-8601).")
    return value.astimezone(UTC)


def _resolve_now_utc(now_utc: datetime | None) -> datetime:
    if now_utc is None:
        return datetime.now(UTC)
    return _ensure_utc(now_utc, "Tidspunkt")


def _validate_pay_period(pay_period: str) -> str:
    cleaned = pay_period.strip()
    if not PAY_PERIOD_PATTERN.match(cleaned):
        raise ValidationError(
            "Ugyldig lønperiode. Brug formatet ÅÅÅÅ-MM, f.eks. 2026-12."
        )
    return cleaned


def _validate_break_minutes_range(break_minutes: int) -> None:
    if break_minutes < 0 or break_minutes > MAX_BREAK_MINUTES:
        raise ValidationError(
            f"Pausetid skal være mellem 0 og {MAX_BREAK_MINUTES} minutter."
        )


def _resolve_clock_out_break_minutes(
    *,
    requested_break_minutes: int | None,
    existing_break_minutes: int,
    gross_seconds: float,
    shift: ShiftRecord | None,
) -> int:
    """Resolve effective break minutes on clock-out per `FR-029`."""
    if requested_break_minutes is not None:
        return requested_break_minutes
    if shift is None:
        return (
            DEFAULT_LONG_SHIFT_BREAK_MINUTES
            if gross_seconds >= SIX_HOURS_SECONDS
            else 0
        )
    planned_gross_seconds = (
        shift.ends_at.astimezone(UTC) - shift.starts_at.astimezone(UTC)
    ).total_seconds()
    if planned_gross_seconds >= SIX_HOURS_SECONDS and gross_seconds < SIX_HOURS_SECONDS:
        return 0
    return existing_break_minutes


def _is_within_five_minutes_of_shift(
    *,
    clock_in_utc: datetime,
    clock_out_utc: datetime,
    shift: ShiftRecord | None,
) -> bool:
    if shift is None:
        return False
    start_diff = abs((clock_in_utc - shift.starts_at.astimezone(UTC)).total_seconds())
    end_diff = abs((clock_out_utc - shift.ends_at.astimezone(UTC)).total_seconds())
    return (
        start_diff <= AUTO_APPROVE_TOLERANCE_SECONDS
        and end_diff <= AUTO_APPROVE_TOLERANCE_SECONDS
    )


class TimeTrackingService:
    """Business logic for digital clock-in/clock-out, deviations, and pay-period overview."""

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

    def _derive_pay_period(self, ts_utc: datetime) -> str:
        return ts_utc.astimezone(self._tz).strftime("%Y-%m")

    def clock_in(
        self,
        caller: AuthenticatedUser,
        *,
        shift_id: UUID | None = None,
        now_utc: datetime | None = None,
    ) -> TimeEntryItem:
        """Record an active clock-in (`REGISTRERET`) for the authenticated employee (`US-18`)."""
        clock_in_utc = _resolve_now_utc(now_utc)
        pay_period = self._derive_pay_period(clock_in_utc)

        try:
            with self._uow_factory() as uow:
                if uow.time_entries.get_payroll_export(pay_period) is not None:
                    raise ConflictError(
                        "Lønperioden er allerede eksporteret og låst. "
                        "Du kan ikke stemple ind i en afsluttet lønperiode.",
                        code="PAYROLL_PERIOD_LOCKED",
                    )

                open_entry = uow.time_entries.get_open_entry_for_employee(caller.id)
                if open_entry is not None:
                    raise ConflictError(
                        "Du har allerede en aktiv indstempling. Stempel ud eller indsend "
                        "en afvigelse på din åbne vagt, før du kan stemple ind igen.",
                        code="ALREADY_CLOCKED_IN",
                    )

                resolved_shift_id = shift_id
                break_minutes = 0
                if resolved_shift_id is not None:
                    shift = uow.schedules.get_shift(resolved_shift_id)
                    if shift is None:
                        raise NotFoundError("Den valgte vagt blev ikke fundet.")

                    if shift.employee_id != caller.id:
                        raise ForbiddenError(
                            "Du kan kun stemple ind på dine egne vagter.",
                            code="FORBIDDEN_OWNERSHIP",
                        )

                    schedule = uow.schedules.get_schedule(shift.schedule_id)
                    if schedule is None or schedule.status != "UDGIVET":
                        if caller.role != MANAGER_ROLE:
                            raise ForbiddenError(
                                "Vagten tilhører en kladdevagtplan og er endnu ikke udgivet.",
                                code="FORBIDDEN_DRAFT",
                            )
                        raise ConflictError(
                            "Vagten tilhører en kladdevagtplan og skal udgives, "
                            "før der kan stemples ind.",
                            code="SHIFT_NOT_PUBLISHED",
                        )

                    if shift.is_sick_reported:
                        raise ConflictError(
                            "Du kan ikke stemple ind på en sygemeldt vagt.",
                            code="SHIFT_SICK_REPORTED",
                        )

                    break_minutes = shift.break_minutes
                else:
                    # Auto-bind to today's active published shift in Europe/Copenhagen (T158)
                    today_local = clock_in_utc.astimezone(self._tz).date()
                    day_start_utc = datetime.combine(
                        today_local, time.min, tzinfo=self._tz
                    ).astimezone(UTC)
                    day_end_utc = datetime.combine(
                        today_local + timedelta(days=1), time.min, tzinfo=self._tz
                    ).astimezone(UTC)
                    today_shifts = [
                        s
                        for s in uow.schedules.list_shifts_in_window(
                            day_start_utc,
                            day_end_utc,
                            schedule_status="UDGIVET",
                        )
                        if s.employee_id == caller.id
                        and s.local_date == today_local
                        and not s.is_sick_reported
                    ]
                    if today_shifts:
                        today_shifts.sort(
                            key=lambda s: abs(
                                (s.starts_at.astimezone(UTC) - clock_in_utc).total_seconds()
                            )
                        )
                        chosen = today_shifts[0]
                        resolved_shift_id = chosen.id
                        break_minutes = chosen.break_minutes
                    elif caller.role != MANAGER_ROLE:
                        raise ConflictError(
                            "Du har ingen planlagt vagt i dag og kan derfor ikke stemple ind. "
                            "Kontakt butikschefen, hvis du skal registreres på en ekstravagt.",
                            code="NO_SHIFT_TODAY",
                        )

                created = uow.time_entries.create_clock_in(
                    employee_id=caller.id,
                    shift_id=resolved_shift_id,
                    pay_period=pay_period,
                    clock_in_at=clock_in_utc,
                    break_minutes=break_minutes,
                    status="REGISTRERET",
                )
                uow.time_entries.insert_audit_log(
                    time_entry_id=created.id,
                    actor_id=caller.id,
                    action="CLOCK_IN",
                    previous_snapshot=None,
                    new_snapshot=_snapshot_entry(created),
                )
                return _to_time_entry_item(created)
        except BodyShiftError:
            raise
        except UniqueViolationError as exc:
            if exc.constraint_name == "uq_time_entries_single_open_clockin":
                raise ConflictError(
                    "Du har allerede en aktiv indstempling. Stempel ud eller indsend "
                    "en afvigelse på din åbne vagt, før du kan stemple ind igen.",
                    code="ALREADY_CLOCKED_IN",
                ) from exc
            raise ConflictError("Indstemplingen kunne ikke oprettes pga. en konflikt.") from exc
        except ForeignKeyViolationError as exc:
            raise NotFoundError("Den valgte vagt eller medarbejder blev ikke fundet.") from exc
        except CheckViolationError as exc:
            raise ValidationError("Ugyldige oplysninger til indstempling.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def clock_out(
        self,
        caller: AuthenticatedUser,
        entry_id: UUID,
        *,
        break_minutes: int | None = None,
        now_utc: datetime | None = None,
    ) -> TimeEntryItem:
        """Close an open clock-in and evaluate ±5 minute auto-approval (`FR-029`)."""
        clock_out_utc = _resolve_now_utc(now_utc)
        if break_minutes is not None:
            _validate_break_minutes_range(break_minutes)

        try:
            with self._uow_factory() as uow:
                existing = uow.time_entries.get_by_id(entry_id, for_update=True)
                if existing is None:
                    raise NotFoundError("Tidsregistreringen blev ikke fundet.")

                if existing.employee_id != caller.id:
                    raise ForbiddenError(
                        "Du kan kun stemple ud på dine egne tidsregistreringer.",
                        code="FORBIDDEN_OWNERSHIP",
                    )

                if uow.time_entries.get_payroll_export(existing.pay_period) is not None:
                    raise ConflictError(
                        "Lønperioden er allerede eksporteret og låst.",
                        code="PAYROLL_PERIOD_LOCKED",
                    )

                if existing.clock_out_at is not None:
                    raise ConflictError(
                        "Tidsregistreringen er allerede stemplet ud.",
                        code="ALREADY_CLOCKED_OUT",
                    )

                clock_in_utc = existing.clock_in_at.astimezone(UTC)
                gross_seconds = (clock_out_utc - clock_in_utc).total_seconds()
                if gross_seconds <= 0:
                    raise ValidationError(
                        "Udstemplingstidspunktet skal ligge efter indstemplingstidspunktet."
                    )

                shift = (
                    uow.schedules.get_shift(existing.shift_id)
                    if existing.shift_id is not None
                    else None
                )
                effective_break = _resolve_clock_out_break_minutes(
                    requested_break_minutes=break_minutes,
                    existing_break_minutes=existing.break_minutes,
                    gross_seconds=gross_seconds,
                    shift=shift,
                )
                if effective_break * 60 >= gross_seconds:
                    raise ValidationError(
                        "Pausetiden kan ikke være lige så lang som eller længere end "
                        "den samlede arbejdstid."
                    )

                if _is_within_five_minutes_of_shift(
                    clock_in_utc=clock_in_utc,
                    clock_out_utc=clock_out_utc,
                    shift=shift,
                ):
                    new_status = "GODKENDT"
                    approval_source: str | None = "AUTO_WITHIN_5M"
                    approved_at: datetime | None = clock_out_utc
                    audit_action = "CLOCK_OUT_AUTO_APPROVED"
                else:
                    new_status = "AFVENTER_GODKENDELSE"
                    approval_source = None
                    approved_at = None
                    audit_action = "CLOCK_OUT_DEVIATION"

                updated = uow.time_entries.update_clock_out(
                    existing.id,
                    clock_out_at=clock_out_utc,
                    break_minutes=effective_break,
                    status=new_status,
                    approval_source=approval_source,
                    approved_at=approved_at,
                )
                if updated is None:
                    raise NotFoundError("Tidsregistreringen blev ikke fundet.")

                uow.time_entries.insert_audit_log(
                    time_entry_id=updated.id,
                    actor_id=caller.id,
                    action=audit_action,
                    previous_snapshot=_snapshot_entry(existing),
                    new_snapshot=_snapshot_entry(updated),
                )
                return _to_time_entry_item(updated)
        except BodyShiftError:
            raise
        except CheckViolationError as exc:
            raise ValidationError("Ugyldige udstemplingsoplysninger.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def submit_deviation(
        self,
        caller: AuthenticatedUser,
        entry_id: UUID,
        *,
        requested_clock_in_at: datetime,
        requested_clock_out_at: datetime,
        deviation_comment: str,
        break_minutes: int | None = None,
    ) -> TimeEntryItem:
        """Submit an employee deviation/correction and route to manager approval (`FR-030`)."""
        req_in_utc = _ensure_utc(requested_clock_in_at, "Anmodet starttidspunkt")
        req_out_utc = _ensure_utc(requested_clock_out_at, "Anmodet sluttidspunkt")
        req_gross_seconds = (req_out_utc - req_in_utc).total_seconds()
        if req_gross_seconds <= 0:
            raise ValidationError(
                "Anmodet sluttidspunkt skal ligge efter anmodet starttidspunkt."
            )

        cleaned_comment = deviation_comment.strip()
        if len(cleaned_comment) < MIN_DEVIATION_COMMENT_LEN:
            raise ValidationError("Afvigelseskommentar skal indeholde mindst 3 tegn.")

        if break_minutes is not None:
            _validate_break_minutes_range(break_minutes)

        created_notifications = []
        try:
            with self._uow_factory() as uow:
                existing = uow.time_entries.get_by_id(entry_id, for_update=True)
                if existing is None:
                    raise NotFoundError("Tidsregistreringen blev ikke fundet.")

                if existing.employee_id != caller.id:
                    raise ForbiddenError(
                        "Du kan kun indsende afvigelser på dine egne tidsregistreringer.",
                        code="FORBIDDEN_OWNERSHIP",
                    )

                if uow.time_entries.get_payroll_export(existing.pay_period) is not None:
                    raise ConflictError(
                        "Lønperioden er allerede eksporteret og låst. "
                        "Afvigelser kan ikke længere indsendes.",
                        code="PAYROLL_PERIOD_LOCKED",
                    )

                if (
                    existing.status == "GODKENDT"
                    and existing.approval_source == "MANAGER_APPROVED"
                ):
                    raise ConflictError(
                        "Tidsregistreringen er allerede endeligt godkendt af butikschefen "
                        "og kan ikke ændres.",
                        code="ENTRY_MANAGER_LOCKED",
                    )

                effective_break = (
                    break_minutes if break_minutes is not None else existing.break_minutes
                )
                if effective_break * 60 >= req_gross_seconds:
                    raise ValidationError(
                        "Pausetiden kan ikke være lige så lang som eller længere end "
                        "den anmodede arbejdstid."
                    )

                update_kwargs: dict[str, Any] = {}
                if existing.clock_out_at is None:
                    # Close a missed clock-out so the open-entry unique index releases
                    # while keeping status=AFVENTER_GODKENDELSE until manager approval.
                    update_kwargs["clock_out_at"] = req_out_utc
                    if req_out_utc <= existing.clock_in_at.astimezone(UTC):
                        update_kwargs["clock_in_at"] = req_in_utc

                updated = uow.time_entries.submit_deviation(
                    existing.id,
                    requested_clock_in_at=req_in_utc,
                    requested_clock_out_at=req_out_utc,
                    break_minutes=effective_break,
                    deviation_comment=cleaned_comment,
                    **update_kwargs,
                )
                if updated is None:
                    raise NotFoundError("Tidsregistreringen blev ikke fundet.")

                uow.time_entries.insert_audit_log(
                    time_entry_id=updated.id,
                    actor_id=caller.id,
                    action="DEVIATION_SUBMITTED",
                    previous_snapshot=_snapshot_entry(existing),
                    new_snapshot=_snapshot_entry(updated),
                )

                if self._notification_service is not None:
                    employees = uow.employees.list_all_with_competencies()
                    manager_ids = [
                        emp.id
                        for emp in employees
                        if emp.is_active
                        and emp.role == MANAGER_ROLE
                        and emp.id != caller.id
                    ]
                    if manager_ids:
                        local_day = req_in_utc.astimezone(self._tz).strftime("%d/%m-%Y")
                        notif_items = [
                            NotificationInput(
                                recipient_id=manager_id,
                                category="TIME_AND_PAYROLL",
                                title_da=f"Ny tidsafvigelse fra {caller.full_name}",
                                body_da=(
                                    f"{caller.full_name} har indsendt en afvigelse for "
                                    f"{local_day}: {cleaned_comment[:140]}"
                                ),
                                link_path="/loenkontrol",
                            )
                            for manager_id in manager_ids
                        ]
                        created_notifications = self._notification_service.persist_in_uow(
                            uow, notif_items
                        )
        except BodyShiftError:
            raise
        except CheckViolationError as exc:
            raise ValidationError("Ugyldige afvigelsesoplysninger.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        if self._notification_service is not None and created_notifications:
            self._notification_service.dispatch_notifications(created_notifications)

        return _to_time_entry_item(updated)

    def list_period_entries(
        self,
        caller: AuthenticatedUser,
        pay_period: str,
    ) -> TimeControlPeriodData:
        """List time entries for `pay_period` (`YYYY-MM`) scoped by caller role.

        Employees receive their own entries; `BUTIKSCHEF` receives all store entries enriched
        with `salary_csv.py` supplement & gross-pay breakdowns and `>= 6h` break warnings (`US-19`).
        """
        period = _validate_pay_period(pay_period)
        is_manager = caller.role == MANAGER_ROLE

        try:
            with self._uow_factory() as uow:
                records = uow.time_entries.list_by_period(
                    period,
                    employee_id=None if is_manager else caller.id,
                )

                employee_names_by_id: dict[UUID, str] = {caller.id: caller.full_name}
                employees_by_id: dict[UUID, EmployeeRecord] = {}
                evening_rate = DEFAULT_EVENING_SUPPLEMENT_DKK
                saturday_rate = DEFAULT_SATURDAY_SUPPLEMENT_DKK
                sunday_holiday_rate = DEFAULT_SUNDAY_HOLIDAY_SUPPLEMENT_DKK
                effective_tz = self._store_timezone

                manager_ids: set[UUID] = set()
                if is_manager:
                    for emp in uow.employees.list_all_with_competencies():
                        employee_names_by_id[emp.id] = emp.full_name
                        employees_by_id[emp.id] = emp
                        if emp.role == MANAGER_ROLE:
                            manager_ids.add(emp.id)
                    # Exclude Butikschef from store payroll control (T167)
                    records = [rec for rec in records if rec.employee_id not in manager_ids]
                    settings_row = uow.store_settings.get_settings()
                    if settings_row is not None:
                        evening_rate = settings_row.supplement_evening_dkk
                        saturday_rate = settings_row.supplement_saturday_dkk
                        sunday_holiday_rate = settings_row.supplement_sunday_holiday_dkk
                        effective_tz = settings_row.timezone or self._store_timezone

                shifts_by_id: dict[UUID, ShiftRecord] = {}
                for rec in records:
                    if rec.shift_id is not None and rec.shift_id not in shifts_by_id:
                        shift = uow.schedules.get_shift(rec.shift_id)
                        if shift is not None:
                            shifts_by_id[rec.shift_id] = shift

                if is_manager:
                    blocking_count = sum(
                        1
                        for rec in uow.time_entries.list_blocking_entries_for_period(period)
                        if rec.employee_id not in manager_ids
                    )
                else:
                    blocking_count = sum(
                        1
                        for rec in records
                        if rec.clock_out_at is None
                        or rec.status in BLOCKING_TIME_ENTRY_STATUSES
                    )

                details: list[TimeEntryDetailItem] = []
                for rec in records:
                    shift = shifts_by_id.get(rec.shift_id) if rec.shift_id is not None else None
                    supplements = None
                    break_warning_da = None

                    if rec.clock_out_at is not None:
                        gross_seconds = (
                            rec.clock_out_at.astimezone(UTC)
                            - rec.clock_in_at.astimezone(UTC)
                        ).total_seconds()
                        if (
                            gross_seconds >= SIX_HOURS_SECONDS
                            and rec.break_minutes < DEFAULT_LONG_SHIFT_BREAK_MINUTES
                        ):
                            break_warning_da = (
                                f"Vagt på mindst 6 timer har kun {rec.break_minutes} min. "
                                "pause (lovpligtig pause er mindst 30 min.)."
                            )

                        if is_manager:
                            emp_rec = employees_by_id.get(rec.employee_id)
                            if emp_rec is not None:
                                supplements = calculate_entry_supplements(
                                    clock_in_at=rec.clock_in_at,
                                    clock_out_at=rec.clock_out_at,
                                    break_minutes=rec.break_minutes,
                                    hourly_wage_dkk=emp_rec.hourly_wage_dkk,
                                    supplement_evening_dkk=evening_rate,
                                    supplement_saturday_dkk=saturday_rate,
                                    supplement_sunday_holiday_dkk=sunday_holiday_rate,
                                    store_timezone=effective_tz,
                                )

                    details.append(
                        TimeEntryDetailItem(
                            entry=_to_time_entry_item(rec),
                            employee_name=employee_names_by_id.get(rec.employee_id),
                            planned_starts_at=shift.starts_at if shift is not None else None,
                            planned_ends_at=shift.ends_at if shift is not None else None,
                            planned_break_minutes=(
                                shift.break_minutes if shift is not None else None
                            ),
                            supplements=supplements,
                            break_warning_da=break_warning_da,
                        )
                    )

                return TimeControlPeriodData(
                    pay_period=period,
                    entries=tuple(details),
                    can_export_payroll=(blocking_count == 0),
                    blocking_count=blocking_count,
                )
        except BodyShiftError:
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def approve_or_return_entry(
        self,
        manager: AuthenticatedUser,
        entry_id: UUID,
        *,
        decision: str,
        adjusted_clock_in_at: datetime | None = None,
        adjusted_clock_out_at: datetime | None = None,
        adjusted_break_minutes: int | None = None,
        manager_note: str | None = None,
        now_utc: datetime | None = None,
    ) -> TimeEntryItem:
        """Approve, adjust & approve, or return a time entry with immutable audit log (`US-19`)."""
        if manager.role != MANAGER_ROLE:
            raise ForbiddenError()

        normalized_decision = decision.strip().upper()
        if normalized_decision not in VALID_MANAGER_DECISIONS:
            raise ValidationError(
                "Ugyldig beslutning. Vælg enten 'GODKEND' eller 'RETURNER'."
            )

        if adjusted_break_minutes is not None:
            _validate_break_minutes_range(adjusted_break_minutes)

        cleaned_note = manager_note.strip() if manager_note else None
        if cleaned_note == "":
            cleaned_note = None

        decision_utc = _resolve_now_utc(now_utc)
        created_notifications = []

        try:
            with self._uow_factory() as uow:
                existing = uow.time_entries.get_by_id(entry_id, for_update=True)
                if existing is None:
                    raise NotFoundError("Tidsregistreringen blev ikke fundet.")

                if uow.time_entries.get_payroll_export(existing.pay_period) is not None:
                    raise ConflictError(
                        "Lønperioden er allerede eksporteret og låst. "
                        "Tidsregistreringer kan ikke længere ændres.",
                        code="PAYROLL_PERIOD_LOCKED",
                    )

                if normalized_decision == "GODKEND":
                    has_adjustment = (
                        adjusted_clock_in_at is not None
                        or adjusted_clock_out_at is not None
                        or adjusted_break_minutes is not None
                    )
                    final_in_utc = (
                        _ensure_utc(adjusted_clock_in_at, "Justeret starttidspunkt")
                        if adjusted_clock_in_at is not None
                        else (existing.requested_clock_in_at or existing.clock_in_at).astimezone(
                            UTC
                        )
                    )
                    raw_out = (
                        _ensure_utc(adjusted_clock_out_at, "Justeret sluttidspunkt")
                        if adjusted_clock_out_at is not None
                        else (existing.requested_clock_out_at or existing.clock_out_at)
                    )
                    if raw_out is None:
                        raise ValidationError(
                            "En åben indstempling uden udstemplingstidspunkt kan ikke godkendes "
                            "uden et justeret sluttidspunkt."
                        )
                    final_out_utc = raw_out.astimezone(UTC)

                    gross_seconds = (final_out_utc - final_in_utc).total_seconds()
                    if gross_seconds <= 0:
                        raise ValidationError(
                            "Sluttidspunktet skal ligge efter starttidspunktet."
                        )

                    final_break = (
                        adjusted_break_minutes
                        if adjusted_break_minutes is not None
                        else existing.break_minutes
                    )
                    if final_break * 60 >= gross_seconds:
                        raise ValidationError(
                            "Pausetiden kan ikke være lige så lang som eller længere end "
                            "den samlede arbejdstid."
                        )

                    audit_action = (
                        "MANAGER_ADJUSTED_APPROVED"
                        if has_adjustment
                        else "MANAGER_APPROVED"
                    )
                    updated = uow.time_entries.apply_manager_decision(
                        existing.id,
                        status="GODKENDT",
                        approved_by=manager.id,
                        approval_source="MANAGER_APPROVED",
                        approved_at=decision_utc,
                        manager_note=cleaned_note,
                        clock_in_at=final_in_utc,
                        clock_out_at=final_out_utc,
                        break_minutes=final_break,
                    )
                    if updated is None:
                        raise NotFoundError("Tidsregistreringen blev ikke fundet.")

                    uow.time_entries.insert_audit_log(
                        time_entry_id=updated.id,
                        actor_id=manager.id,
                        action=audit_action,
                        previous_snapshot=_snapshot_entry(existing),
                        new_snapshot=_snapshot_entry(updated),
                    )

                    if (
                        self._notification_service is not None
                        and existing.employee_id != manager.id
                    ):
                        local_day = final_in_utc.astimezone(self._tz).strftime("%d/%m-%Y")
                        body_msg = (
                            f"Dine timer for {local_day} er justeret og godkendt af "
                            f"{manager.full_name}."
                            if has_adjustment
                            else f"Dine timer for {local_day} er godkendt af {manager.full_name}."
                        )
                        if cleaned_note:
                            body_msg = f"{body_msg} Note: {cleaned_note[:140]}"
                        created_notifications = self._notification_service.persist_in_uow(
                            uow,
                            [
                                NotificationInput(
                                    recipient_id=existing.employee_id,
                                    category="TIME_AND_PAYROLL",
                                    title_da="Tidsregistrering godkendt",
                                    body_da=body_msg,
                                    link_path="/timer",
                                )
                            ],
                        )
                else:
                    updated = uow.time_entries.apply_manager_decision(
                        existing.id,
                        status="AFVIST_RETUR",
                        approved_by=None,
                        approval_source=None,
                        approved_at=None,
                        manager_note=cleaned_note,
                    )
                    if updated is None:
                        raise NotFoundError("Tidsregistreringen blev ikke fundet.")

                    uow.time_entries.insert_audit_log(
                        time_entry_id=updated.id,
                        actor_id=manager.id,
                        action="MANAGER_REJECTED_RETURN",
                        previous_snapshot=_snapshot_entry(existing),
                        new_snapshot=_snapshot_entry(updated),
                    )

                    if (
                        self._notification_service is not None
                        and existing.employee_id != manager.id
                    ):
                        local_day = existing.clock_in_at.astimezone(self._tz).strftime(
                            "%d/%m-%Y"
                        )
                        note_suffix = (
                            f" Begrundelse: {cleaned_note[:160]}"
                            if cleaned_note
                            else " Ret venligst tiderne og indsend igen."
                        )
                        created_notifications = self._notification_service.persist_in_uow(
                            uow,
                            [
                                NotificationInput(
                                    recipient_id=existing.employee_id,
                                    category="TIME_AND_PAYROLL",
                                    title_da="Tidsregistrering returneret",
                                    body_da=(
                                        f"{manager.full_name} har returneret din "
                                        f"tidsregistrering for {local_day}.{note_suffix}"
                                    ),
                                    link_path="/timer",
                                )
                            ],
                        )
        except BodyShiftError:
            raise
        except CheckViolationError as exc:
            raise ValidationError("Ugyldige oplysninger ved godkendelse.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        if self._notification_service is not None and created_notifications:
            self._notification_service.dispatch_notifications(created_notifications)

        return _to_time_entry_item(updated)

    def list_my_entries(
        self,
        caller: AuthenticatedUser,
        pay_period: str,
    ) -> TimeControlPeriodData:
        """Alias for `list_period_entries` returning the caller's pay-period overview."""
        return self.list_period_entries(caller, pay_period)
