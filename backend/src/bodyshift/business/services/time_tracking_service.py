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

from datetime import UTC, datetime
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
from bodyshift.data.records import ShiftRecord, TimeEntryRecord
from bodyshift.data.repositories.time_entry_repo import PAY_PERIOD_PATTERN
from bodyshift.data.uow import UnitOfWorkFactory

MANAGER_ROLE = "BUTIKSCHEF"
AUTO_APPROVE_TOLERANCE_SECONDS = 300.0
SIX_HOURS_SECONDS = 6 * 3600.0
DEFAULT_LONG_SHIFT_BREAK_MINUTES = 30
MAX_BREAK_MINUTES = 239
MIN_DEVIATION_COMMENT_LEN = 3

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

                break_minutes = 0
                if shift_id is not None:
                    shift = uow.schedules.get_shift(shift_id)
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

                created = uow.time_entries.create_clock_in(
                    employee_id=caller.id,
                    shift_id=shift_id,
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
        """List time entries for `pay_period` (`YYYY-MM`) scoped by caller role."""
        period = _validate_pay_period(pay_period)
        is_manager = caller.role == MANAGER_ROLE

        try:
            with self._uow_factory() as uow:
                records = uow.time_entries.list_by_period(
                    period,
                    employee_id=None if is_manager else caller.id,
                )

                employees_by_id: dict[UUID, str] = {caller.id: caller.full_name}
                if is_manager:
                    for emp in uow.employees.list_all_with_competencies():
                        employees_by_id[emp.id] = emp.full_name

                shifts_by_id: dict[UUID, ShiftRecord] = {}
                for rec in records:
                    if rec.shift_id is not None and rec.shift_id not in shifts_by_id:
                        shift = uow.schedules.get_shift(rec.shift_id)
                        if shift is not None:
                            shifts_by_id[rec.shift_id] = shift

                if is_manager:
                    blocking_count = len(
                        uow.time_entries.list_blocking_entries_for_period(period)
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
                    details.append(
                        TimeEntryDetailItem(
                            entry=_to_time_entry_item(rec),
                            employee_name=employees_by_id.get(rec.employee_id),
                            planned_starts_at=shift.starts_at if shift is not None else None,
                            planned_ends_at=shift.ends_at if shift is not None else None,
                            planned_break_minutes=(
                                shift.break_minutes if shift is not None else None
                            ),
                            supplements=None,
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

    def list_my_entries(
        self,
        caller: AuthenticatedUser,
        pay_period: str,
    ) -> TimeControlPeriodData:
        """Alias for `list_period_entries` returning the caller's pay-period overview."""
        return self.list_period_entries(caller, pay_period)
