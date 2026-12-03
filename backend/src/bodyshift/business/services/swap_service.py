"""Pre-validated shift swap, handover & open-shift claim service (T069, US-10; extended in T073).

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Enforces:
- All 7 Danish labour-law and competency rules (`engine.py`, `CONTEXT_SWAP_APPROVAL`)
  evaluated for every candidate colleague on `source_shift`, AND for both employees on
  both exchanged shifts when evaluating `DIRECT_SWAP_1_TO_1` (`FR-019`)
- Ineligible colleagues and open-shift claims blocked server-side with `409 Conflict`
- Distinct expiry rules (`FR-020`):
  - `AFVENTER_KOLLEGA`: `LEAST(created_at + 24h, earliest_shift.starts_at - 2h)`
  - `AFVENTER_CHEF`: `earliest_shift.starts_at`
- Lazy expiration (`expire_overdue_requests`) transitioning overdue requests to `UDLOEBET`
- Published schedule immutability prior to Butikschef approval (`FR-020`)
- Real-time `swap.updated` & `shift.updated` WebSocket broadcasts + Danish notifications.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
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
from bodyshift.business.models import (
    AuthenticatedUser,
    ColleagueSummary,
    ComplianceWarningData,
    EligibleColleagueItem,
    NotificationInput,
    NotificationItem,
    OpenShiftItem,
    OverrideRequestData,
    ShiftDetail,
    StoreOpeningHour,
    SwapRequestItem,
)
from bodyshift.business.rules.competencies import (
    RULE_KEYHOLDER_COVERAGE,
    is_keyholder,
)
from bodyshift.business.rules.engine import (
    CONTEXT_SWAP_APPROVAL,
    RuleEmployeeInput,
    RuleShiftInput,
    RuleTimeEntryInput,
    RuleUnavailabilityInput,
    evaluate_shift_assignment,
)
from bodyshift.business.services.notification_service import NotificationService
from bodyshift.data.db import DataError, DataUnavailableError
from bodyshift.data.records import (
    EmployeeRecord,
    ShiftRecord,
    ShiftTypeRecord,
    StoreOpeningHourRecord,
    SwapRequestRecord,
    TimeEntryRecord,
    UnavailabilityRecord,
)
from bodyshift.data.uow import UnitOfWork, UnitOfWorkFactory

ROLLING_COMPLIANCE_WINDOW_DAYS = 125
COLLEAGUE_EXPIRY_HOURS = 24
COLLEAGUE_MIN_LEAD_HOURS = 2
VALID_SWAP_TYPES = frozenset(
    {
        "DIRECT_SWAP_1_TO_1",
        "DIRECT_HANDOVER",
        "OPEN_SHIFT_CLAIM",
        "SICK_SHIFT_CLAIM",
    }
)
VALID_COLLEAGUE_DECISIONS = frozenset({"ACCEPTER", "AFVIS"})
VALID_MANAGER_DECISIONS = frozenset({"GODKEND", "AFVIS"})
MIN_OVERRIDE_JUSTIFICATION_LENGTH = 5


def _to_colleague_summary(record: EmployeeRecord) -> ColleagueSummary:
    return ColleagueSummary(
        id=record.id,
        full_name=record.full_name,
        role=record.role,
        competencies=record.competencies,
        is_active=record.is_active,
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


def _to_swap_item(
    record: SwapRequestRecord,
    *,
    compliance_warnings: Sequence[ComplianceWarningData] = (),
) -> SwapRequestItem:
    return SwapRequestItem(
        id=record.id,
        request_type=record.request_type,
        source_shift_id=record.source_shift_id,
        counter_shift_id=record.counter_shift_id,
        requester_id=record.requester_id,
        target_employee_id=record.target_employee_id,
        status=record.status,
        note=record.note,
        expires_at=record.expires_at,
        created_at=record.created_at,
        compliance_warnings=tuple(compliance_warnings),
        colleague_responded_at=record.colleague_responded_at,
        reviewed_by=record.reviewed_by,
        reviewed_at=record.reviewed_at,
    )


def _enrich_shift(
    shift: ShiftRecord,
    *,
    shift_types_by_id: Mapping[UUID, ShiftTypeRecord],
    employees_by_id: Mapping[UUID, EmployeeRecord],
    all_shifts: Sequence[ShiftRecord],
) -> ShiftDetail:
    st = shift_types_by_id[shift.shift_type_id]
    emp_rec = employees_by_id.get(shift.employee_id) if shift.employee_id is not None else None
    employee_summary = _to_colleague_summary(emp_rec) if emp_rec is not None else None

    co_workers: list[ColleagueSummary] = []
    seen_ids: set[UUID] = set()
    for other in all_shifts:
        if other.id == shift.id or other.employee_id is None or other.is_sick_reported:
            continue
        if other.employee_id == shift.employee_id or other.employee_id in seen_ids:
            continue
        if other.starts_at < shift.ends_at and other.ends_at > shift.starts_at:
            other_emp = employees_by_id.get(other.employee_id)
            if other_emp is not None:
                seen_ids.add(other.employee_id)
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
        pending_confirmation_id=None,
        version=shift.version,
    )


def _dedupe_warnings(warnings: Sequence[ComplianceWarningData]) -> list[ComplianceWarningData]:
    seen: set[tuple[str, str, UUID | None, date | None, str, bool]] = set()
    result: list[ComplianceWarningData] = []
    for w in warnings:
        key = (w.rule_code, w.severity, w.employee_id, w.local_date, w.message_da, w.can_override)
        if key not in seen:
            seen.add(key)
            result.append(w)
    result.sort(
        key=lambda w: (
            0 if w.severity == "BLOCKING" else 1,
            0 if not w.can_override else 1,
            w.local_date or date.min,
            w.rule_code,
            w.message_da,
        )
    )
    return result


class SwapService:
    """Use-case service for pre-validated shift swaps, handovers & Ledige vagter (US-10/US-11)."""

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

    def _emit_ws_event(
        self,
        event: str,
        recipient_ids: Sequence[UUID] | None,
        data: dict[str, Any],
    ) -> None:
        if self._notification_service is not None:
            self._notification_service.emit_realtime_event(event, recipient_ids, data)

    def _swap_ws_recipients(
        self,
        swap: SwapRequestRecord,
        employees: Mapping[UUID, EmployeeRecord],
    ) -> list[UUID]:
        recipients: set[UUID] = {swap.requester_id, swap.target_employee_id}
        for emp in employees.values():
            if emp.is_active and emp.role == "BUTIKSCHEF":
                recipients.add(emp.id)
        return sorted(recipients, key=str)

    def _swap_ws_payload(self, swap: SwapRequestRecord) -> dict[str, Any]:
        return {
            "swap_id": str(swap.id),
            "request_type": swap.request_type,
            "source_shift_id": str(swap.source_shift_id),
            "counter_shift_id": (
                str(swap.counter_shift_id) if swap.counter_shift_id is not None else None
            ),
            "requester_id": str(swap.requester_id),
            "target_employee_id": str(swap.target_employee_id),
            "status": swap.status,
            "expires_at": swap.expires_at.isoformat(),
        }

    def _evaluate_candidate_swap(
        self,
        *,
        source_shift: ShiftRecord,
        candidate_employee_id: UUID,
        counter_shift: ShiftRecord | None,
        shift_types: Mapping[UUID, ShiftTypeRecord],
        employees: Mapping[UUID, EmployeeRecord],
        opening_hours: Sequence[StoreOpeningHour],
        surrounding_rule_shifts: Sequence[RuleShiftInput],
        closed_rule_time_entries: Sequence[RuleTimeEntryInput],
        rule_unavailability: Sequence[RuleUnavailabilityInput],
    ) -> list[ComplianceWarningData]:
        """Evaluate all 7 compliance rules for a hypothetical swap/handover/claim (`FR-019`)."""
        rule_employees = {emp_id: _to_rule_employee(emp) for emp_id, emp in employees.items()}

        source_st = shift_types.get(source_shift.shift_type_id)
        new_source = RuleShiftInput(
            id=source_shift.id,
            employee_id=candidate_employee_id,
            starts_at=source_shift.starts_at,
            ends_at=source_shift.ends_at,
            break_minutes=source_shift.break_minutes,
            shift_type_code=source_st.code if source_st is not None else "AABNEVAGT",
            local_date=source_shift.local_date,
            is_sick_reported=False,
            open_status="NONE",
        )

        new_counter: RuleShiftInput | None = None
        if counter_shift is not None:
            counter_st = shift_types.get(counter_shift.shift_type_id)
            new_counter = RuleShiftInput(
                id=counter_shift.id,
                employee_id=source_shift.employee_id,
                starts_at=counter_shift.starts_at,
                ends_at=counter_shift.ends_at,
                break_minutes=counter_shift.break_minutes,
                shift_type_code=counter_st.code if counter_st is not None else "AABNEVAGT",
                local_date=counter_shift.local_date,
                is_sick_reported=False,
                open_status="NONE",
            )

        # Build the post-swap shift list with both shifted assignments applied simultaneously
        replaced_ids: set[UUID] = {source_shift.id}
        if counter_shift is not None:
            replaced_ids.add(counter_shift.id)

        post_swap_shifts = [
            s for s in surrounding_rule_shifts if s.id is None or s.id not in replaced_ids
        ]
        post_swap_shifts.append(new_source)
        if new_counter is not None:
            post_swap_shifts.append(new_counter)

        warnings = evaluate_shift_assignment(
            candidate=new_source,
            existing_shifts=post_swap_shifts,
            employees=rule_employees,
            opening_hours=opening_hours,
            unavailability=rule_unavailability,
            closed_time_entries=closed_rule_time_entries,
            context=CONTEXT_SWAP_APPROVAL,
            store_timezone=self._store_timezone,
        )

        if new_counter is not None:
            counter_warnings = evaluate_shift_assignment(
                candidate=new_counter,
                existing_shifts=post_swap_shifts,
                employees=rule_employees,
                opening_hours=opening_hours,
                unavailability=rule_unavailability,
                closed_time_entries=closed_rule_time_entries,
                context=CONTEXT_SWAP_APPROVAL,
                store_timezone=self._store_timezone,
            )
            warnings = _dedupe_warnings([*warnings, *counter_warnings])

        # Enforce shift-role keyholder competency on Åbnevagt / Lukkevagt swaps & open-shift claims
        # even when another keyholder happens to overlap opening/closing (e.g. Vareopfyldning).
        role_warnings: list[ComplianceWarningData] = []
        for target_shift, target_emp_id in (
            (new_source, candidate_employee_id),
            (new_counter, source_shift.employee_id if new_counter is not None else None),
        ):
            if target_shift is None or target_emp_id is None:
                continue
            code = (target_shift.shift_type_code or "").upper()
            if code not in ("AABNEVAGT", "LUKKEVAGT"):
                continue
            cand_emp = employees.get(target_emp_id)
            if cand_emp is not None and not is_keyholder(cand_emp.competencies):
                shift_label = "Åbnevagten" if code == "AABNEVAGT" else "Lukkevagten"
                day_str = (
                    target_shift.local_date.strftime("%d/%m/%Y")
                    if target_shift.local_date is not None
                    else target_shift.starts_at.astimezone(self._tz).strftime("%d/%m/%Y")
                )
                role_warnings.append(
                    ComplianceWarningData(
                        rule_code=RULE_KEYHOLDER_COVERAGE,
                        severity="BLOCKING",
                        employee_id=target_emp_id,
                        local_date=target_shift.local_date,
                        message_da=(
                            f"{shift_label} d. {day_str} kræver kompetencen "
                            f"Åbne-/lukkeansvarlig ({cand_emp.full_name} mangler denne kompetence)."
                        ),
                        can_override=True,
                    )
                )

        if role_warnings:
            warnings = _dedupe_warnings([*warnings, *role_warnings])

        return warnings

    def _load_compliance_context(
        self,
        uow: UnitOfWork,
        *,
        min_day: date,
        max_day: date,
    ) -> tuple[
        dict[UUID, ShiftTypeRecord],
        dict[UUID, EmployeeRecord],
        list[StoreOpeningHour],
        list[ShiftRecord],
        list[RuleShiftInput],
        list[RuleTimeEntryInput],
        list[RuleUnavailabilityInput],
    ]:
        shift_types = {st.id: st for st in uow.store_settings.list_shift_types()}
        employees = {emp.id: emp for emp in uow.employees.list_all_with_competencies()}
        opening_hours = [
            _to_opening_hour(item) for item in uow.store_settings.get_opening_hours()
        ]
        win_start, win_end = self._rolling_window_bounds_utc(min_day, max_day)
        surrounding_shifts = uow.schedules.list_shifts_in_window(
            win_start,
            win_end,
            schedule_status="UDGIVET",
        )
        closed_te = uow.schedules.list_closed_time_entries_in_window(win_start, win_end)
        unavail = uow.planning.list_unavailability()

        return (
            shift_types,
            employees,
            opening_hours,
            surrounding_shifts,
            [_to_rule_shift(s, shift_types) for s in surrounding_shifts],
            _to_rule_time_entries(closed_te),
            [_to_rule_unavailability(u) for u in unavail],
        )

    def _expire_in_uow(self, uow: UnitOfWork, now_utc: datetime) -> list[SwapRequestRecord]:
        return uow.swaps.expire_overdue_requests(now_utc)

    def _broadcast_expired(
        self,
        expired: Sequence[SwapRequestRecord],
        employees: Mapping[UUID, EmployeeRecord],
    ) -> None:
        for swap in expired:
            self._emit_ws_event(
                "swap.updated",
                self._swap_ws_recipients(swap, employees),
                self._swap_ws_payload(swap),
            )

    def get_eligible_colleagues(
        self,
        caller: AuthenticatedUser,
        shift_id: UUID,
        *,
        counter_shift_id: UUID | None = None,
    ) -> list[EligibleColleagueItem]:
        """Return active colleagues pre-validated against all 7 rules for `shift_id` (`US-10`)."""
        try:
            with self._uow_factory() as uow:
                source_shift = uow.schedules.get_shift(shift_id)
                if source_shift is None:
                    raise NotFoundError("Vagten blev ikke fundet.")

                schedule = uow.schedules.get_schedule(source_shift.schedule_id)
                if schedule is None:
                    raise NotFoundError("Vagtplanen blev ikke fundet.")
                if schedule.status != "UDGIVET":
                    if caller.role != "BUTIKSCHEF":
                        raise ForbiddenError(
                            "Vagtplankladder er ikke synlige, før butikschefen udgiver planen.",
                            code="FORBIDDEN_DRAFT",
                        )
                    raise ConflictError(
                        "Kollegaforslag kan kun hentes for udgivne vagter.",
                        code="SHIFT_NOT_PUBLISHED",
                    )

                counter_shift: ShiftRecord | None = None
                if counter_shift_id is not None:
                    counter_shift = uow.schedules.get_shift(counter_shift_id)
                    if counter_shift is None:
                        raise NotFoundError("Modvagten til 1-til-1-bytte blev ikke fundet.")
                    counter_sched = uow.schedules.get_schedule(counter_shift.schedule_id)
                    if counter_sched is None or counter_sched.status != "UDGIVET":
                        raise ConflictError(
                            "Modvagten skal tilhøre en udgivet vagtplan.",
                            code="COUNTER_SHIFT_NOT_PUBLISHED",
                        )
                    if counter_shift.employee_id is None:
                        raise ConflictError(
                            "Modvagten er ikke tildelt en medarbejder.",
                            code="COUNTER_SHIFT_UNASSIGNED",
                        )
                    if counter_shift.employee_id == source_shift.employee_id:
                        raise ValidationError(
                            "Du kan ikke vælge din egen vagt som modvagt ved et 1-til-1-bytte."
                        )

                min_day = source_shift.local_date
                max_day = source_shift.local_date
                if counter_shift is not None:
                    min_day = min(min_day, counter_shift.local_date)
                    max_day = max(max_day, counter_shift.local_date)

                (
                    shift_types,
                    employees,
                    opening_hours,
                    _surrounding_shifts,
                    surrounding_rule_shifts,
                    closed_rule_te,
                    rule_unavail,
                ) = self._load_compliance_context(uow, min_day=min_day, max_day=max_day)

                if counter_shift is not None and counter_shift.employee_id is not None:
                    owner = employees.get(counter_shift.employee_id)
                    candidate_list = [owner] if (owner is not None and owner.is_active) else []
                else:
                    candidate_list = [
                        emp
                        for emp in employees.values()
                        if emp.is_active and emp.id != source_shift.employee_id
                    ]

                results: list[EligibleColleagueItem] = []
                for emp in candidate_list:
                    warnings = self._evaluate_candidate_swap(
                        source_shift=source_shift,
                        candidate_employee_id=emp.id,
                        counter_shift=counter_shift,
                        shift_types=shift_types,
                        employees=employees,
                        opening_hours=opening_hours,
                        surrounding_rule_shifts=surrounding_rule_shifts,
                        closed_rule_time_entries=closed_rule_te,
                        rule_unavailability=rule_unavail,
                    )
                    blocking = [w for w in warnings if w.severity == "BLOCKING"]
                    reasons = tuple(dict.fromkeys(w.message_da for w in blocking))
                    results.append(
                        EligibleColleagueItem(
                            employee=_to_colleague_summary(emp),
                            is_eligible=len(blocking) == 0,
                            ineligible_reasons_da=reasons,
                        )
                    )

                results.sort(
                    key=lambda item: (
                        0 if item.is_eligible else 1,
                        item.employee.full_name.lower(),
                    )
                )
                return results
        except (ConflictError, ForbiddenError, NotFoundError, ValidationError):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def post_shift_open(
        self,
        caller: AuthenticatedUser,
        shift_id: UUID,
        *,
        now_utc: datetime | None = None,
    ) -> ShiftDetail:
        """Post caller's own upcoming published shift to *Ledige vagter* (`LEDIG_VAGT`, US-10)."""
        ref_now = now_utc or datetime.now(UTC)
        try:
            with self._uow_factory() as uow:
                shift = uow.schedules.get_shift(shift_id, for_update=True)
                if shift is None:
                    raise NotFoundError("Vagten blev ikke fundet.")

                schedule = uow.schedules.get_schedule(shift.schedule_id)
                if schedule is None:
                    raise NotFoundError("Vagtplanen blev ikke fundet.")
                if schedule.status != "UDGIVET":
                    if caller.role != "BUTIKSCHEF":
                        raise ForbiddenError(
                            "Vagtplankladder er ikke synlige, før butikschefen udgiver planen.",
                            code="FORBIDDEN_DRAFT",
                        )
                    raise ConflictError(
                        "Kun vagter i en udgivet vagtplan kan opslås under Ledige vagter.",
                        code="SHIFT_NOT_PUBLISHED",
                    )

                if shift.employee_id != caller.id:
                    raise ForbiddenError(
                        "Du kan kun opslå dine egne vagter under Ledige vagter.",
                        code="FORBIDDEN_OWNERSHIP",
                    )
                if shift.starts_at <= ref_now:
                    raise ConflictError(
                        "En vagt, der allerede er startet eller afsluttet, "
                        "kan ikke opslås som ledig.",
                        code="SHIFT_ALREADY_STARTED",
                    )
                if shift.is_sick_reported:
                    raise ConflictError(
                        "Sygemeldte vagter frigives direkte af butikschefen.",
                        code="SHIFT_SICK_REPORTED",
                    )

                was_already_open = shift.open_status == "LEDIG_VAGT"
                updated = uow.schedules.update_shift(
                    shift.id,
                    open_status="LEDIG_VAGT",
                    increment_version=False,
                )
                if updated is None:
                    raise NotFoundError("Vagten blev ikke fundet.")

                (
                    shift_types,
                    employees,
                    opening_hours,
                    surrounding_shifts,
                    surrounding_rule_shifts,
                    closed_rule_te,
                    rule_unavail,
                ) = self._load_compliance_context(
                    uow,
                    min_day=updated.local_date,
                    max_day=updated.local_date,
                )
                detail = _enrich_shift(
                    updated,
                    shift_types_by_id=shift_types,
                    employees_by_id=employees,
                    all_shifts=surrounding_shifts,
                )

                # Notify all eligible, active colleagues when a shift is newly posted open (FR-018)
                notifications_to_dispatch: list[NotificationItem] = []
                if not was_already_open and self._notification_service is not None:
                    date_str, time_range = self._format_shift_window_da(
                        updated.starts_at,
                        updated.ends_at,
                        updated.local_date,
                    )
                    st_rec = shift_types.get(updated.shift_type_id)
                    st_name_da = st_rec.name_da if st_rec is not None else "Vagt"
                    notif_inputs: list[NotificationInput] = []
                    for emp in employees.values():
                        if not emp.is_active or emp.id == caller.id:
                            continue
                        warnings = self._evaluate_candidate_swap(
                            source_shift=updated,
                            candidate_employee_id=emp.id,
                            counter_shift=None,
                            shift_types=shift_types,
                            employees=employees,
                            opening_hours=opening_hours,
                            surrounding_rule_shifts=surrounding_rule_shifts,
                            closed_rule_time_entries=closed_rule_te,
                            rule_unavailability=rule_unavail,
                        )
                        if any(w.severity == "BLOCKING" for w in warnings):
                            continue
                        notif_inputs.append(
                            NotificationInput(
                                recipient_id=emp.id,
                                category="SWAP_AND_SICK",
                                title_da=f"Ny ledig vagt ({date_str})",
                                body_da=(
                                    f"{caller.full_name} har opslået sin {st_name_da.lower()} "
                                    f"d. {date_str} ({time_range}) under Ledige vagter. "
                                    "Du opfylder alle regler og kan byde ind direkte i appen."
                                ),
                                link_path="/vagtbytte",
                            )
                        )
                    if notif_inputs:
                        notifications_to_dispatch.extend(
                            self._notification_service.persist_in_uow(uow, notif_inputs)
                        )

                ws_payload = {
                    "shift_id": str(updated.id),
                    "schedule_id": str(updated.schedule_id),
                    "open_status": updated.open_status,
                    "action": "posted_open",
                    "version": updated.version,
                }
        except (ConflictError, ForbiddenError, NotFoundError, ValidationError):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        if notifications_to_dispatch and self._notification_service is not None:
            self._notification_service.dispatch_notifications(notifications_to_dispatch)
        self._emit_ws_event("shift.updated", None, ws_payload)
        return detail

    def list_open_shifts_with_eligibility(
        self,
        caller: AuthenticatedUser,
        *,
        now_utc: datetime | None = None,
    ) -> list[OpenShiftItem]:
        """List *Ledige vagter* (`LEDIG_VAGT` & `LEDIG_GRUNDET_SYGDOM`) with caller eligibility."""
        ref_now = now_utc or datetime.now(UTC)
        expired_swaps: list[SwapRequestRecord] = []
        employees: dict[UUID, EmployeeRecord] = {}
        try:
            with self._uow_factory() as uow:
                expired_swaps = self._expire_in_uow(uow, ref_now)
                open_shifts = uow.schedules.list_open_published_shifts(ref_now)
                if not open_shifts:
                    if expired_swaps:
                        employees = {
                            emp.id: emp for emp in uow.employees.list_all_with_competencies()
                        }
                    result: list[OpenShiftItem] = []
                else:
                    min_day = min(s.local_date for s in open_shifts)
                    max_day = max(s.local_date for s in open_shifts)
                    (
                        shift_types,
                        employees,
                        opening_hours,
                        surrounding_shifts,
                        surrounding_rule_shifts,
                        closed_rule_te,
                        rule_unavail,
                    ) = self._load_compliance_context(uow, min_day=min_day, max_day=max_day)

                    result = []
                    for shift in open_shifts:
                        enriched = _enrich_shift(
                            shift,
                            shift_types_by_id=shift_types,
                            employees_by_id=employees,
                            all_shifts=surrounding_shifts,
                        )
                        if shift.employee_id == caller.id:
                            result.append(
                                OpenShiftItem(
                                    shift=enriched,
                                    is_eligible=False,
                                    ineligible_reasons_da=("Du er allerede tildelt denne vagt.",),
                                )
                            )
                            continue

                        warnings = self._evaluate_candidate_swap(
                            source_shift=shift,
                            candidate_employee_id=caller.id,
                            counter_shift=None,
                            shift_types=shift_types,
                            employees=employees,
                            opening_hours=opening_hours,
                            surrounding_rule_shifts=surrounding_rule_shifts,
                            closed_rule_time_entries=closed_rule_te,
                            rule_unavailability=rule_unavail,
                        )
                        blocking = [w for w in warnings if w.severity == "BLOCKING"]
                        reasons = tuple(dict.fromkeys(w.message_da for w in blocking))
                        result.append(
                            OpenShiftItem(
                                shift=enriched,
                                is_eligible=len(blocking) == 0,
                                ineligible_reasons_da=reasons,
                            )
                        )
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        if expired_swaps:
            self._broadcast_expired(expired_swaps, employees)
        return result

    def list_swap_requests(
        self,
        caller: AuthenticatedUser,
        *,
        now_utc: datetime | None = None,
    ) -> list[SwapRequestItem]:
        """List swap requests (all store items for Butikschef; own incoming/outgoing for staff)."""
        ref_now = now_utc or datetime.now(UTC)
        expired_swaps: list[SwapRequestRecord] = []
        employees: dict[UUID, EmployeeRecord] = {}

        try:
            with self._uow_factory() as uow:
                expired_swaps = self._expire_in_uow(uow, ref_now)
                if caller.role == "BUTIKSCHEF":
                    records = uow.swaps.list_all_store()
                else:
                    records = uow.swaps.list_for_employee(caller.id)

                if expired_swaps or (caller.role == "BUTIKSCHEF" and records):
                    employees = {
                        emp.id: emp for emp in uow.employees.list_all_with_competencies()
                    }

                # For manager queue, compute live compliance warnings on pending AFVENTER_CHEF items
                warnings_by_swap: dict[UUID, list[ComplianceWarningData]] = {}
                pending_for_manager = (
                    [r for r in records if r.status == "AFVENTER_CHEF"]
                    if caller.role == "BUTIKSCHEF"
                    else []
                )
                if pending_for_manager:
                    shift_cache: dict[UUID, ShiftRecord] = {}
                    relevant_days: list[date] = []
                    for req in pending_for_manager:
                        for sid in (req.source_shift_id, req.counter_shift_id):
                            if sid is not None and sid not in shift_cache:
                                s_rec = uow.schedules.get_shift(sid)
                                if s_rec is not None:
                                    shift_cache[sid] = s_rec
                                    relevant_days.append(s_rec.local_date)

                    if relevant_days:
                        (
                            shift_types,
                            employees,
                            opening_hours,
                            _surrounding_shifts,
                            surrounding_rule_shifts,
                            closed_rule_te,
                            rule_unavail,
                        ) = self._load_compliance_context(
                            uow,
                            min_day=min(relevant_days),
                            max_day=max(relevant_days),
                        )
                        for req in pending_for_manager:
                            src = shift_cache.get(req.source_shift_id)
                            if src is None:
                                continue
                            cnt = (
                                shift_cache.get(req.counter_shift_id)
                                if req.counter_shift_id is not None
                                else None
                            )
                            warnings_by_swap[req.id] = self._evaluate_candidate_swap(
                                source_shift=src,
                                candidate_employee_id=req.target_employee_id,
                                counter_shift=cnt,
                                shift_types=shift_types,
                                employees=employees,
                                opening_hours=opening_hours,
                                surrounding_rule_shifts=surrounding_rule_shifts,
                                closed_rule_time_entries=closed_rule_te,
                                rule_unavailability=rule_unavail,
                            )

                items = [
                    _to_swap_item(
                        rec,
                        compliance_warnings=warnings_by_swap.get(rec.id, ()),
                    )
                    for rec in records
                ]
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        if expired_swaps:
            self._broadcast_expired(expired_swaps, employees)
        return items

    def create_swap_request(
        self,
        caller: AuthenticatedUser,
        *,
        request_type: str,
        source_shift_id: UUID,
        counter_shift_id: UUID | None = None,
        target_employee_id: UUID | None = None,
        note: str | None = None,
        initiated_from_chat_message_id: UUID | None = None,
        before_insert_hook: (
            Callable[[UnitOfWork, ShiftRecord, Mapping[UUID, EmployeeRecord]], UUID | None] | None
        ) = None,
        now_utc: datetime | None = None,
    ) -> SwapRequestItem:
        """Create a pre-validated 1-to-1 swap, handover, or open/sick shift claim (`US-10`)."""
        if request_type not in VALID_SWAP_TYPES:
            raise ValidationError("Ugyldig type bytteanmodning.")

        ref_now = now_utc or datetime.now(UTC)
        clean_note = note.strip() if note is not None and note.strip() else None
        notifications_to_dispatch: list[NotificationItem] = []
        expired_swaps: list[SwapRequestRecord] = []

        try:
            with self._uow_factory() as uow:
                expired_swaps = self._expire_in_uow(uow, ref_now)

                source_shift = uow.schedules.get_shift(source_shift_id)
                if source_shift is None:
                    raise NotFoundError("Vagten blev ikke fundet.")
                source_sched = uow.schedules.get_schedule(source_shift.schedule_id)
                if source_sched is None or source_sched.status != "UDGIVET":
                    raise ConflictError(
                        "Vagtbytte er kun muligt på udgivne vagtplaner.",
                        code="SHIFT_NOT_PUBLISHED",
                    )
                if source_shift.starts_at <= ref_now:
                    raise ConflictError(
                        "En vagt, der allerede er startet eller afsluttet, "
                        "kan ikke byttes eller overtages.",
                        code="SHIFT_ALREADY_STARTED",
                    )

                counter_shift: ShiftRecord | None = None
                resolved_target_id: UUID
                initial_status: str
                expires_at: datetime

                if request_type == "DIRECT_HANDOVER":
                    if source_shift.employee_id != caller.id:
                        raise ForbiddenError(
                            "Du kan kun overdrage dine egne vagter.",
                            code="FORBIDDEN_OWNERSHIP",
                        )
                    if source_shift.is_sick_reported:
                        raise ConflictError(
                            "En sygemeldt vagt kan ikke overdrages direkte.",
                            code="SHIFT_SICK_REPORTED",
                        )
                    if counter_shift_id is not None:
                        raise ValidationError(
                            "Direkte overdragelse må ikke indeholde en modvagt."
                        )
                    if target_employee_id is None:
                        raise ValidationError(
                            "Vælg en kollega for at sende en direkte overdragelse."
                        )
                    if target_employee_id == caller.id:
                        raise ValidationError("Du kan ikke overdrage en vagt til dig selv.")

                    target_emp = uow.employees.get_by_id(target_employee_id)
                    if target_emp is None:
                        raise NotFoundError("Den valgte kollega blev ikke fundet.")
                    if not target_emp.is_active:
                        raise ConflictError(
                            "Den valgte kollega er ikke længere aktiv.",
                            code="TARGET_INACTIVE",
                        )

                    resolved_target_id = target_employee_id
                    initial_status = "AFVENTER_KOLLEGA"
                    expires_at = min(
                        ref_now + timedelta(hours=COLLEAGUE_EXPIRY_HOURS),
                        source_shift.starts_at - timedelta(hours=COLLEAGUE_MIN_LEAD_HOURS),
                    )
                    if expires_at <= ref_now:
                        raise ConflictError(
                            "Der skal være mindst 2 timer til vagtstart for at sende "
                            "en direkte anmodning.",
                            code="SWAP_WINDOW_CLOSED",
                        )

                elif request_type == "DIRECT_SWAP_1_TO_1":
                    if source_shift.employee_id != caller.id:
                        raise ForbiddenError(
                            "Du kan kun bytte dine egne vagter.",
                            code="FORBIDDEN_OWNERSHIP",
                        )
                    if source_shift.is_sick_reported:
                        raise ConflictError(
                            "En sygemeldt vagt kan ikke byttes 1-til-1.",
                            code="SHIFT_SICK_REPORTED",
                        )
                    if counter_shift_id is None:
                        raise ValidationError(
                            "Et 1-til-1-vagtbytte kræver valg af en kollegas modvagt."
                        )
                    if counter_shift_id == source_shift_id:
                        raise ValidationError("Du kan ikke bytte en vagt med sig selv.")

                    counter_shift = uow.schedules.get_shift(counter_shift_id)
                    if counter_shift is None:
                        raise NotFoundError("Den valgte modvagt blev ikke fundet.")
                    counter_sched = uow.schedules.get_schedule(counter_shift.schedule_id)
                    if counter_sched is None or counter_sched.status != "UDGIVET":
                        raise ConflictError(
                            "Modvagten skal tilhøre en udgivet vagtplan.",
                            code="COUNTER_SHIFT_NOT_PUBLISHED",
                        )
                    if counter_shift.starts_at <= ref_now:
                        raise ConflictError(
                            "Modvagten er allerede startet eller afsluttet.",
                            code="COUNTER_SHIFT_ALREADY_STARTED",
                        )
                    if counter_shift.is_sick_reported or counter_shift.employee_id is None:
                        raise ConflictError(
                            "Modvagten er ikke aktivt tildelt en kollega.",
                            code="COUNTER_SHIFT_UNAVAILABLE",
                        )
                    if counter_shift.employee_id == caller.id:
                        raise ValidationError("Du kan ikke bytte vagt med dig selv.")
                    if (
                        target_employee_id is not None
                        and target_employee_id != counter_shift.employee_id
                    ):
                        raise ValidationError(
                            "Den valgte modvagt tilhører ikke den angivne kollega."
                        )

                    target_emp = uow.employees.get_by_id(counter_shift.employee_id)
                    if target_emp is None or not target_emp.is_active:
                        raise ConflictError(
                            "Kollegaen på modvagten er ikke længere aktiv.",
                            code="TARGET_INACTIVE",
                        )

                    resolved_target_id = counter_shift.employee_id
                    initial_status = "AFVENTER_KOLLEGA"
                    earliest_start = min(source_shift.starts_at, counter_shift.starts_at)
                    expires_at = min(
                        ref_now + timedelta(hours=COLLEAGUE_EXPIRY_HOURS),
                        earliest_start - timedelta(hours=COLLEAGUE_MIN_LEAD_HOURS),
                    )
                    if expires_at <= ref_now:
                        raise ConflictError(
                            "Der skal være mindst 2 timer til vagtstart for at sende "
                            "en direkte bytteanmodning.",
                            code="SWAP_WINDOW_CLOSED",
                        )

                else:
                    # OPEN_SHIFT_CLAIM or SICK_SHIFT_CLAIM
                    if counter_shift_id is not None:
                        raise ValidationError(
                            "Overtagelse af en ledig vagt må ikke indeholde en modvagt."
                        )
                    if request_type == "OPEN_SHIFT_CLAIM" and source_shift.open_status not in (
                        "LEDIG_VAGT",
                        "LEDIG_GRUNDET_SYGDOM",
                    ):
                        raise ConflictError(
                            "Denne vagt er ikke opslået under Ledige vagter.",
                            code="SHIFT_NOT_OPEN",
                        )
                    if (
                        request_type == "SICK_SHIFT_CLAIM"
                        and source_shift.open_status != "LEDIG_GRUNDET_SYGDOM"
                    ):
                        raise ConflictError(
                            "Denne vagt er ikke frigivet som Ledig grundet Sygdom.",
                            code="SHIFT_NOT_OPEN_SICK",
                        )
                    if source_shift.employee_id == caller.id:
                        raise ConflictError(
                            "Du er allerede tildelt denne vagt.",
                            code="ALREADY_ASSIGNED",
                        )

                    resolved_target_id = caller.id
                    initial_status = "AFVENTER_CHEF"
                    expires_at = source_shift.starts_at

                # Guard against duplicate active requests for the same shift & target
                existing_pending = uow.swaps.list_pending_for_shift(source_shift.id)
                for prev in existing_pending:
                    if (
                        prev.source_shift_id == source_shift.id
                        and prev.counter_shift_id == counter_shift_id
                        and prev.requester_id == caller.id
                        and prev.target_employee_id == resolved_target_id
                    ):
                        raise ConflictError(
                            "Der findes allerede en aktiv anmodning for denne vagt.",
                            code="DUPLICATE_SWAP_REQUEST",
                        )

                # Run full 7-rule pre-validation (`FR-019`)
                min_day = source_shift.local_date
                max_day = source_shift.local_date
                if counter_shift is not None:
                    min_day = min(min_day, counter_shift.local_date)
                    max_day = max(max_day, counter_shift.local_date)

                (
                    shift_types,
                    employees,
                    opening_hours,
                    _surrounding_shifts,
                    surrounding_rule_shifts,
                    closed_rule_te,
                    rule_unavail,
                ) = self._load_compliance_context(uow, min_day=min_day, max_day=max_day)

                warnings = self._evaluate_candidate_swap(
                    source_shift=source_shift,
                    candidate_employee_id=resolved_target_id,
                    counter_shift=counter_shift,
                    shift_types=shift_types,
                    employees=employees,
                    opening_hours=opening_hours,
                    surrounding_rule_shifts=surrounding_rule_shifts,
                    closed_rule_time_entries=closed_rule_te,
                    rule_unavailability=rule_unavail,
                )
                blocking = [w for w in warnings if w.severity == "BLOCKING"]
                if blocking:
                    raise ComplianceViolationError(blocking)

                effective_chat_msg_id = initiated_from_chat_message_id
                if before_insert_hook is not None:
                    hook_msg_id = before_insert_hook(uow, source_shift, employees)
                    if hook_msg_id is not None:
                        effective_chat_msg_id = hook_msg_id

                created = uow.swaps.create_swap_request(
                    request_type=request_type,
                    source_shift_id=source_shift.id,
                    counter_shift_id=counter_shift.id if counter_shift is not None else None,
                    requester_id=caller.id,
                    target_employee_id=resolved_target_id,
                    status=initial_status,
                    expires_at=expires_at,
                    note=clean_note,
                    initiated_from_chat_message_id=effective_chat_msg_id,
                )

                # Persist Danish notifications
                if self._notification_service is not None:
                    date_str, time_range = self._format_shift_window_da(
                        source_shift.starts_at,
                        source_shift.ends_at,
                        source_shift.local_date,
                    )
                    notif_inputs: list[NotificationInput] = []
                    if initial_status == "AFVENTER_KOLLEGA":
                        kind_da = (
                            "1-til-1-vagtbytte"
                            if request_type == "DIRECT_SWAP_1_TO_1"
                            else "vagtoverdragelse"
                        )
                        notif_inputs.append(
                            NotificationInput(
                                recipient_id=resolved_target_id,
                                category="SWAP_AND_SICK",
                                title_da=f"Ny anmodning om {kind_da} ({date_str})",
                                body_da=(
                                    f"{caller.full_name} har sendt en forhåndsvalideret "
                                    f"anmodning om {kind_da} for vagten d. {date_str} "
                                    f"({time_range}). Svar under Ledige vagter & bytte."
                                ),
                                link_path="/vagtbytte",
                            )
                        )
                    else:
                        # OPEN_SHIFT_CLAIM / SICK_SHIFT_CLAIM -> notify active Butikschef(s)
                        for emp in employees.values():
                            if emp.is_active and emp.role == "BUTIKSCHEF" and emp.id != caller.id:
                                notif_inputs.append(
                                    NotificationInput(
                                        recipient_id=emp.id,
                                        category="SWAP_AND_SICK",
                                        title_da=f"Ny overtagelse af ledig vagt ({date_str})",
                                        body_da=(
                                            f"{caller.full_name} har budt ind på den ledige vagt "
                                            f"d. {date_str} ({time_range}) og afventer godkendelse."
                                        ),
                                        link_path="/vagtbytte",
                                    )
                                )
                        if (
                            source_shift.employee_id is not None
                            and source_shift.employee_id != caller.id
                        ):
                            notif_inputs.append(
                                NotificationInput(
                                    recipient_id=source_shift.employee_id,
                                    category="SWAP_AND_SICK",
                                    title_da=f"Kollega vil overtage din vagt ({date_str})",
                                    body_da=(
                                        f"{caller.full_name} har budt ind på din vagt d. "
                                        f"{date_str} ({time_range}). Afventer butikschefens "
                                        "godkendelse."
                                    ),
                                    link_path="/vagtbytte",
                                )
                            )
                    if notif_inputs:
                        notifications_to_dispatch.extend(
                            self._notification_service.persist_in_uow(uow, notif_inputs)
                        )

                ws_recipients = self._swap_ws_recipients(created, employees)
                ws_payload = self._swap_ws_payload(created)
                result = _to_swap_item(created, compliance_warnings=warnings)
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

        if expired_swaps:
            self._broadcast_expired(expired_swaps, employees)
        if notifications_to_dispatch and self._notification_service is not None:
            self._notification_service.dispatch_notifications(notifications_to_dispatch)
        self._emit_ws_event("swap.updated", ws_recipients, ws_payload)
        return result

    def respond_as_colleague(
        self,
        caller: AuthenticatedUser,
        swap_id: UUID,
        *,
        decision: str,
        now_utc: datetime | None = None,
    ) -> SwapRequestItem:
        """Target colleague accepts (`AFVENTER_CHEF`) or declines (`AFVIST_KOLLEGA`) a request."""
        if decision not in VALID_COLLEAGUE_DECISIONS:
            raise ValidationError("Ugyldigt svar. Vælg venligst ACCEPTER eller AFVIS.")

        ref_now = now_utc or datetime.now(UTC)
        notifications_to_dispatch: list[NotificationItem] = []
        expired_swaps: list[SwapRequestRecord] = []

        try:
            with self._uow_factory() as uow:
                expired_swaps = self._expire_in_uow(uow, ref_now)
                swap = uow.swaps.get_swap_request(swap_id, for_update=True)
                if swap is None:
                    raise NotFoundError("Bytteanmodningen blev ikke fundet.")

                if swap.request_type not in ("DIRECT_SWAP_1_TO_1", "DIRECT_HANDOVER"):
                    raise ConflictError(
                        "Denne anmodning kræver ikke kollegasvar.",
                        code="SWAP_NO_COLLEAGUE_STEP",
                    )
                if swap.target_employee_id != caller.id:
                    raise ForbiddenError(
                        "Kun den inviterede kollega kan besvare denne bytteanmodning.",
                        code="FORBIDDEN_OWNERSHIP",
                    )
                if swap.status == "UDLOEBET":
                    raise ConflictError(
                        "Bytteanmodningen er udløbet og kan ikke længere besvares.",
                        code="SWAP_EXPIRED",
                    )
                if swap.status != "AFVENTER_KOLLEGA":
                    raise ConflictError(
                        "Bytteanmodningen afventer ikke længere svar fra kollega.",
                        code="SWAP_NOT_PENDING_COLLEAGUE",
                    )

                source_shift = uow.schedules.get_shift(swap.source_shift_id)
                if source_shift is None:
                    raise NotFoundError("Vagten blev ikke fundet.")
                counter_shift = (
                    uow.schedules.get_shift(swap.counter_shift_id)
                    if swap.counter_shift_id is not None
                    else None
                )
                if swap.counter_shift_id is not None and counter_shift is None:
                    raise NotFoundError("Modvagten blev ikke fundet.")

                warnings: list[ComplianceWarningData] = []
                if decision == "ACCEPTER":
                    min_day = source_shift.local_date
                    max_day = source_shift.local_date
                    if counter_shift is not None:
                        min_day = min(min_day, counter_shift.local_date)
                        max_day = max(max_day, counter_shift.local_date)

                    (
                        shift_types,
                        employees,
                        opening_hours,
                        _surrounding_shifts,
                        surrounding_rule_shifts,
                        closed_rule_te,
                        rule_unavail,
                    ) = self._load_compliance_context(uow, min_day=min_day, max_day=max_day)

                    warnings = self._evaluate_candidate_swap(
                        source_shift=source_shift,
                        candidate_employee_id=swap.target_employee_id,
                        counter_shift=counter_shift,
                        shift_types=shift_types,
                        employees=employees,
                        opening_hours=opening_hours,
                        surrounding_rule_shifts=surrounding_rule_shifts,
                        closed_rule_time_entries=closed_rule_te,
                        rule_unavailability=rule_unavail,
                    )
                    blocking = [w for w in warnings if w.severity == "BLOCKING"]
                    if blocking:
                        raise ComplianceViolationError(blocking)

                    new_expires_at = (
                        min(source_shift.starts_at, counter_shift.starts_at)
                        if counter_shift is not None
                        else source_shift.starts_at
                    )
                    updated = uow.swaps.update_status(
                        swap.id,
                        status="AFVENTER_CHEF",
                        expires_at=new_expires_at,
                        colleague_responded_at=ref_now,
                    )
                else:
                    employees = {
                        emp.id: emp for emp in uow.employees.list_all_with_competencies()
                    }
                    updated = uow.swaps.update_status(
                        swap.id,
                        status="AFVIST_KOLLEGA",
                        colleague_responded_at=ref_now,
                    )

                if updated is None:
                    raise NotFoundError("Bytteanmodningen blev ikke fundet.")

                if self._notification_service is not None:
                    date_str, time_range = self._format_shift_window_da(
                        source_shift.starts_at,
                        source_shift.ends_at,
                        source_shift.local_date,
                    )
                    notif_inputs: list[NotificationInput] = []
                    if decision == "ACCEPTER":
                        notif_inputs.append(
                            NotificationInput(
                                recipient_id=updated.requester_id,
                                category="SWAP_AND_SICK",
                                title_da=(
                                    f"{caller.full_name} sagde ja til dit vagtbytte "
                                    f"({date_str})"
                                ),
                                body_da=(
                                    f"{caller.full_name} har accepteret vagtbyttet d. {date_str} "
                                    f"({time_range}). Anmodningen afventer nu butikschefens "
                                    "godkendelse."
                                ),
                                link_path="/vagtbytte",
                            )
                        )
                        for emp in employees.values():
                            if emp.is_active and emp.role == "BUTIKSCHEF":
                                notif_inputs.append(
                                    NotificationInput(
                                        recipient_id=emp.id,
                                        category="SWAP_AND_SICK",
                                        title_da=f"Vagtbytte afventer godkendelse ({date_str})",
                                        body_da=(
                                            f"{caller.full_name} har accepteret et vagtbytte "
                                            f"d. {date_str} ({time_range}). Gennemgå og godkend "
                                            "med ét klik under Ledige vagter & bytte."
                                        ),
                                        link_path="/vagtbytte",
                                    )
                                )
                    else:
                        notif_inputs.append(
                            NotificationInput(
                                recipient_id=updated.requester_id,
                                category="SWAP_AND_SICK",
                                title_da=f"{caller.full_name} afslog dit vagtbytte ({date_str})",
                                body_da=(
                                    f"{caller.full_name} kan desværre ikke overtage/bytte vagten "
                                    f"d. {date_str} ({time_range})."
                                ),
                                link_path="/vagtbytte",
                            )
                        )
                    notifications_to_dispatch.extend(
                        self._notification_service.persist_in_uow(uow, notif_inputs)
                    )

                ws_recipients = self._swap_ws_recipients(updated, employees)
                ws_payload = self._swap_ws_payload(updated)
                result = _to_swap_item(updated, compliance_warnings=warnings)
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

        if expired_swaps:
            self._broadcast_expired(expired_swaps, employees)
        if notifications_to_dispatch and self._notification_service is not None:
            self._notification_service.dispatch_notifications(notifications_to_dispatch)
        self._emit_ws_event("swap.updated", ws_recipients, ws_payload)
        return result

    def cancel_swap_request(
        self,
        caller: AuthenticatedUser,
        swap_id: UUID,
        *,
        now_utc: datetime | None = None,
    ) -> SwapRequestItem:
        """Requester withdraws own pending swap/claim before manager approval (`ANNULLERET`)."""
        ref_now = now_utc or datetime.now(UTC)
        notifications_to_dispatch: list[NotificationItem] = []
        expired_swaps: list[SwapRequestRecord] = []

        try:
            with self._uow_factory() as uow:
                expired_swaps = self._expire_in_uow(uow, ref_now)
                swap = uow.swaps.get_swap_request(swap_id, for_update=True)
                if swap is None:
                    raise NotFoundError("Bytteanmodningen blev ikke fundet.")

                if swap.requester_id != caller.id:
                    raise ForbiddenError(
                        "Du kan kun annullere dine egne bytteanmodninger.",
                        code="FORBIDDEN_OWNERSHIP",
                    )
                if swap.status not in ("AFVENTER_KOLLEGA", "AFVENTER_CHEF"):
                    raise ConflictError(
                        "Bytteanmodningen er allerede afsluttet og kan ikke annulleres.",
                        code="SWAP_ALREADY_FINALIZED",
                    )

                prev_status = swap.status
                updated = uow.swaps.update_status(swap.id, status="ANNULLERET")
                if updated is None:
                    raise NotFoundError("Bytteanmodningen blev ikke fundet.")

                employees = {emp.id: emp for emp in uow.employees.list_all_with_competencies()}
                source_shift = uow.schedules.get_shift(swap.source_shift_id)

                if self._notification_service is not None and source_shift is not None:
                    date_str, time_range = self._format_shift_window_da(
                        source_shift.starts_at,
                        source_shift.ends_at,
                        source_shift.local_date,
                    )
                    notif_inputs: list[NotificationInput] = []
                    if updated.target_employee_id != caller.id:
                        notif_inputs.append(
                            NotificationInput(
                                recipient_id=updated.target_employee_id,
                                category="SWAP_AND_SICK",
                                title_da=f"Vagtbytte annulleret ({date_str})",
                                body_da=(
                                    f"{caller.full_name} har trukket sin bytteanmodning "
                                    f"tilbage for vagten d. {date_str} ({time_range})."
                                ),
                                link_path="/vagtbytte",
                            )
                        )
                    if prev_status == "AFVENTER_CHEF":
                        for emp in employees.values():
                            if emp.is_active and emp.role == "BUTIKSCHEF" and emp.id != caller.id:
                                notif_inputs.append(
                                    NotificationInput(
                                        recipient_id=emp.id,
                                        category="SWAP_AND_SICK",
                                        title_da=f"Vagtbytte annulleret ({date_str})",
                                        body_da=(
                                            f"{caller.full_name} har annulleret anmodningen "
                                            f"for vagten d. {date_str} ({time_range})."
                                        ),
                                        link_path="/vagtbytte",
                                    )
                                )
                    if notif_inputs:
                        notifications_to_dispatch.extend(
                            self._notification_service.persist_in_uow(uow, notif_inputs)
                        )

                ws_recipients = self._swap_ws_recipients(updated, employees)
                ws_payload = self._swap_ws_payload(updated)
                result = _to_swap_item(updated)
        except (ConflictError, ForbiddenError, NotFoundError):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        if expired_swaps:
            self._broadcast_expired(expired_swaps, employees)
        if notifications_to_dispatch and self._notification_service is not None:
            self._notification_service.dispatch_notifications(notifications_to_dispatch)
        self._emit_ws_event("swap.updated", ws_recipients, ws_payload)
        return result

    def decide_swap(
        self,
        caller: AuthenticatedUser,
        swap_id: UUID,
        *,
        decision: str,
        override: OverrideRequestData | None = None,
        now_utc: datetime | None = None,
    ) -> SwapRequestItem:
        """One-click Butikschef approval or rejection of a pending swap/claim (`US-11`, `FR-021`).

        - On `GODKEND`: locks affected `shifts` rows (`SELECT ... FOR UPDATE`), re-evaluates all
          7 compliance rules via `engine.py`, blocks with `409 ComplianceViolationError` unless
          clean or accompanied by a valid manager `OverrideRequestData` (persisted immutably in
          `compliance_overrides` with `context_type='SWAP_APPROVAL'`), atomically swaps/reassigns
          `employee_id`, resets `open_status='NONE'` & `is_sick_reported=FALSE`, increments
          `version`, inserts `.ics` `shift_assignment_tombstones` for former assignee(s), cancels
          all competing pending requests on the same shift(s) (`ANNULLERET`), persists Danish
          notifications, and emits `swap.updated` + `shift.updated` WebSocket events.
        - On `AFVIS`: sets `AFVIST_CHEF` without altering shifts and notifies affected employees.
        """
        if caller.role != "BUTIKSCHEF":
            raise ForbiddenError(
                "Kun butikschefen kan godkende eller afvise vagtbytter.",
                code="FORBIDDEN_ROLE",
            )
        if decision not in VALID_MANAGER_DECISIONS:
            raise ValidationError("Ugyldig beslutning. Vælg venligst GODKEND eller AFVIS.")

        ref_now = now_utc or datetime.now(UTC)
        notifications_to_dispatch: list[NotificationItem] = []
        expired_swaps: list[SwapRequestRecord] = []
        competing_cancelled: list[SwapRequestRecord] = []
        shift_ws_payloads: list[dict[str, Any]] = []
        employees: dict[UUID, EmployeeRecord] = {}

        try:
            with self._uow_factory() as uow:
                expired_swaps = self._expire_in_uow(uow, ref_now)
                swap = uow.swaps.get_swap_request(swap_id, for_update=True)
                if swap is None:
                    raise NotFoundError("Bytteanmodningen blev ikke fundet.")

                if swap.status == "UDLOEBET":
                    raise ConflictError(
                        "Bytteanmodningen er udløbet og kan ikke længere behandles.",
                        code="SWAP_EXPIRED",
                    )
                if swap.status != "AFVENTER_CHEF":
                    raise ConflictError(
                        "Bytteanmodningen afventer ikke længere butikschefens godkendelse.",
                        code="SWAP_NOT_PENDING_MANAGER",
                    )

                # Lock affected shifts in deterministic UUID order to prevent deadlocks
                shift_ids_to_lock = sorted(
                    {
                        sid
                        for sid in (swap.source_shift_id, swap.counter_shift_id)
                        if sid is not None
                    },
                    key=str,
                )
                locked_shifts: dict[UUID, ShiftRecord] = {}
                for sid in shift_ids_to_lock:
                    locked_rec = uow.schedules.get_shift(sid, for_update=True)
                    if locked_rec is not None:
                        locked_shifts[sid] = locked_rec

                source_shift = locked_shifts.get(swap.source_shift_id)
                if source_shift is None:
                    raise NotFoundError("Vagten blev ikke fundet.")
                counter_shift = (
                    locked_shifts.get(swap.counter_shift_id)
                    if swap.counter_shift_id is not None
                    else None
                )
                if swap.counter_shift_id is not None and counter_shift is None:
                    raise NotFoundError("Modvagten blev ikke fundet.")

                date_str, time_range = self._format_shift_window_da(
                    source_shift.starts_at,
                    source_shift.ends_at,
                    source_shift.local_date,
                )

                if decision == "AFVIS":
                    employees = {
                        emp.id: emp for emp in uow.employees.list_all_with_competencies()
                    }
                    updated_swap = uow.swaps.update_status(
                        swap.id,
                        status="AFVIST_CHEF",
                        reviewed_by=caller.id,
                        reviewed_at=ref_now,
                    )
                    if updated_swap is None:
                        raise NotFoundError("Bytteanmodningen blev ikke fundet.")

                    if self._notification_service is not None:
                        affected_ids: list[UUID] = []
                        for emp_id in (
                            swap.requester_id,
                            swap.target_employee_id,
                            source_shift.employee_id,
                        ):
                            if (
                                emp_id is not None
                                and emp_id != caller.id
                                and emp_id not in affected_ids
                            ):
                                affected_ids.append(emp_id)
                        if affected_ids:
                            notifications_to_dispatch.extend(
                                self._notification_service.persist_in_uow(
                                    uow,
                                    [
                                        NotificationInput(
                                            recipient_id=emp_id,
                                            category="SWAP_AND_SICK",
                                            title_da=f"Vagtbytte afvist ({date_str})",
                                            body_da=(
                                                "Butikschefen har afvist anmodningen for vagten "
                                                f"d. {date_str} ({time_range}). "
                                                "Den oprindelige vagtplan forbliver uændret."
                                            ),
                                            link_path="/vagtbytte",
                                        )
                                        for emp_id in affected_ids
                                    ],
                                )
                            )

                    ws_recipients = self._swap_ws_recipients(updated_swap, employees)
                    ws_payload = self._swap_ws_payload(updated_swap)
                    result = _to_swap_item(updated_swap)
                else:
                    # GODKEND: verify schedules, active employees & re-evaluate all 7 rules
                    source_sched = uow.schedules.get_schedule(source_shift.schedule_id)
                    if source_sched is None or source_sched.status != "UDGIVET":
                        raise ConflictError(
                            "Kun vagtbytter i udgivne vagtplaner kan godkendes.",
                            code="SHIFT_NOT_PUBLISHED",
                        )
                    if source_shift.starts_at <= ref_now:
                        raise ConflictError(
                            "Vagten er allerede startet, og bytteanmodningen er udløbet.",
                            code="SWAP_EXPIRED",
                        )
                    if counter_shift is not None:
                        counter_sched = uow.schedules.get_schedule(counter_shift.schedule_id)
                        if counter_sched is None or counter_sched.status != "UDGIVET":
                            raise ConflictError(
                                "Modvagten skal tilhøre en udgivet vagtplan.",
                                code="COUNTER_SHIFT_NOT_PUBLISHED",
                            )
                        if counter_shift.starts_at <= ref_now:
                            raise ConflictError(
                                "Modvagten er allerede startet, og bytteanmodningen er udløbet.",
                                code="SWAP_EXPIRED",
                            )

                    min_day = source_shift.local_date
                    max_day = source_shift.local_date
                    if counter_shift is not None:
                        min_day = min(min_day, counter_shift.local_date)
                        max_day = max(max_day, counter_shift.local_date)

                    (
                        shift_types,
                        employees,
                        opening_hours,
                        _surrounding_shifts,
                        surrounding_rule_shifts,
                        closed_rule_te,
                        rule_unavail,
                    ) = self._load_compliance_context(uow, min_day=min_day, max_day=max_day)

                    target_emp = employees.get(swap.target_employee_id)
                    if target_emp is None or not target_emp.is_active:
                        raise ConflictError(
                            "Medarbejderen, der skulle overtage vagten, er ikke længere aktiv.",
                            code="TARGET_INACTIVE",
                        )
                    if counter_shift is not None:
                        if source_shift.employee_id is None or counter_shift.employee_id is None:
                            raise ConflictError(
                                "Begge vagter i et 1-til-1-bytte skal være tildelt aktive "
                                "medarbejdere.",
                                code="SHIFT_UNASSIGNED",
                            )
                        source_owner = employees.get(source_shift.employee_id)
                        if source_owner is None or not source_owner.is_active:
                            raise ConflictError(
                                "Medarbejderen på den oprindelige vagt er ikke længere aktiv.",
                                code="REQUESTER_INACTIVE",
                            )

                    warnings = self._evaluate_candidate_swap(
                        source_shift=source_shift,
                        candidate_employee_id=swap.target_employee_id,
                        counter_shift=counter_shift,
                        shift_types=shift_types,
                        employees=employees,
                        opening_hours=opening_hours,
                        surrounding_rule_shifts=surrounding_rule_shifts,
                        closed_rule_time_entries=closed_rule_te,
                        rule_unavailability=rule_unavail,
                    )
                    blocking = [w for w in warnings if w.severity == "BLOCKING"]

                    if blocking:
                        # Double-booking (`can_override=False`) is strictly non-overridable
                        if any(not w.can_override for w in blocking):
                            raise ComplianceViolationError(blocking)
                        if override is None or not override.override_confirmed:
                            raise ComplianceViolationError(blocking)
                        cleaned_justification = override.justification.strip()
                        if len(cleaned_justification) < MIN_OVERRIDE_JUSTIFICATION_LENGTH:
                            raise ValidationError(
                                "Begrundelse for nød-override skal indeholde mindst 5 tegn."
                            )
                        for warn in blocking:
                            uow.schedules.insert_compliance_override(
                                context_type="SWAP_APPROVAL",
                                schedule_id=source_shift.schedule_id,
                                shift_id=source_shift.id,
                                swap_request_id=swap.id,
                                rule_code=warn.rule_code,
                                warning_message_da=warn.message_da,
                                justification=cleaned_justification,
                                manager_id=caller.id,
                            )

                    former_source_emp_id = source_shift.employee_id
                    former_counter_emp_id = (
                        counter_shift.employee_id if counter_shift is not None else None
                    )

                    # Atomically reassign source shift, reset open/sick flags & bump version
                    updated_source = uow.schedules.update_shift(
                        source_shift.id,
                        employee_id=swap.target_employee_id,
                        open_status="NONE",
                        is_sick_reported=False,
                        increment_version=True,
                    )
                    if updated_source is None:
                        raise NotFoundError("Vagten blev ikke fundet.")

                    if (
                        former_source_emp_id is not None
                        and former_source_emp_id != swap.target_employee_id
                    ):
                        uow.schedules.create_tombstone(
                            shift_id=updated_source.id,
                            employee_id=former_source_emp_id,
                            starts_at=source_shift.starts_at,
                            ends_at=source_shift.ends_at,
                            sequence=updated_source.version,
                        )

                    shift_ws_payloads.append(
                        {
                            "shift_id": str(updated_source.id),
                            "schedule_id": str(updated_source.schedule_id),
                            "employee_id": (
                                str(updated_source.employee_id)
                                if updated_source.employee_id is not None
                                else None
                            ),
                            "open_status": updated_source.open_status,
                            "is_sick_reported": updated_source.is_sick_reported,
                            "action": "swap_approved",
                            "version": updated_source.version,
                        }
                    )

                    if counter_shift is not None:
                        updated_counter = uow.schedules.update_shift(
                            counter_shift.id,
                            employee_id=former_source_emp_id,
                            open_status="NONE",
                            is_sick_reported=False,
                            increment_version=True,
                        )
                        if updated_counter is None:
                            raise NotFoundError("Modvagten blev ikke fundet.")

                        if (
                            former_counter_emp_id is not None
                            and former_counter_emp_id != former_source_emp_id
                        ):
                            uow.schedules.create_tombstone(
                                shift_id=updated_counter.id,
                                employee_id=former_counter_emp_id,
                                starts_at=counter_shift.starts_at,
                                ends_at=counter_shift.ends_at,
                                sequence=updated_counter.version,
                            )

                        shift_ws_payloads.append(
                            {
                                "shift_id": str(updated_counter.id),
                                "schedule_id": str(updated_counter.schedule_id),
                                "employee_id": (
                                    str(updated_counter.employee_id)
                                    if updated_counter.employee_id is not None
                                    else None
                                ),
                                "open_status": updated_counter.open_status,
                                "is_sick_reported": updated_counter.is_sick_reported,
                                "action": "swap_approved",
                                "version": updated_counter.version,
                            }
                        )

                    updated_swap = uow.swaps.update_status(
                        swap.id,
                        status="GODKENDT",
                        reviewed_by=caller.id,
                        reviewed_at=ref_now,
                    )
                    if updated_swap is None:
                        raise NotFoundError("Bytteanmodningen blev ikke fundet.")

                    # Cancel all competing pending requests on affected shift(s)
                    seen_cancelled_ids: set[UUID] = set()
                    for sid in shift_ids_to_lock:
                        for comp in uow.swaps.cancel_competing_requests_for_shift(
                            sid, exclude_swap_id=swap.id
                        ):
                            if comp.id not in seen_cancelled_ids:
                                seen_cancelled_ids.add(comp.id)
                                competing_cancelled.append(comp)

                    if self._notification_service is not None:
                        notif_inputs: list[NotificationInput] = []

                        # 1. Confirm approval to all involved employees
                        approved_recipients: list[UUID] = []
                        for emp_id in (
                            swap.requester_id,
                            swap.target_employee_id,
                            former_source_emp_id,
                        ):
                            if (
                                emp_id is not None
                                and emp_id != caller.id
                                and emp_id not in approved_recipients
                            ):
                                approved_recipients.append(emp_id)

                        for emp_id in approved_recipients:
                            notif_inputs.append(
                                NotificationInput(
                                    recipient_id=emp_id,
                                    category="SWAP_AND_SICK",
                                    title_da=f"Vagtbytte godkendt ({date_str})",
                                    body_da=(
                                        f"Butikschefen har godkendt vagtbyttet for d. {date_str} "
                                        f"({time_range}). Din vagtplan og kalender er opdateret "
                                        "automatisk."
                                    ),
                                    link_path="/min-vagtplan",
                                )
                            )

                        # 2. Notify colleagues whose competing requests were auto-cancelled
                        competing_recipients: list[UUID] = []
                        approved_set = set(approved_recipients)
                        for comp in competing_cancelled:
                            for emp_id in (comp.requester_id, comp.target_employee_id):
                                if (
                                    emp_id != caller.id
                                    and emp_id not in approved_set
                                    and emp_id not in competing_recipients
                                ):
                                    competing_recipients.append(emp_id)

                        for emp_id in competing_recipients:
                            notif_inputs.append(
                                NotificationInput(
                                    recipient_id=emp_id,
                                    category="SWAP_AND_SICK",
                                    title_da=f"Anmodning annulleret ({date_str})",
                                    body_da=(
                                        "Annulleret – vagten er overtaget af en anden kollega "
                                        f"(d. {date_str}, {time_range})."
                                    ),
                                    link_path="/vagtbytte",
                                )
                            )

                        if notif_inputs:
                            notifications_to_dispatch.extend(
                                self._notification_service.persist_in_uow(uow, notif_inputs)
                            )

                    ws_recipients = self._swap_ws_recipients(updated_swap, employees)
                    ws_payload = self._swap_ws_payload(updated_swap)
                    result = _to_swap_item(updated_swap, compliance_warnings=warnings)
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

        if expired_swaps:
            self._broadcast_expired(expired_swaps, employees)
        if notifications_to_dispatch and self._notification_service is not None:
            self._notification_service.dispatch_notifications(notifications_to_dispatch)
        self._emit_ws_event("swap.updated", ws_recipients, ws_payload)
        for comp in competing_cancelled:
            self._emit_ws_event(
                "swap.updated",
                self._swap_ws_recipients(comp, employees),
                self._swap_ws_payload(comp),
            )
        for shift_payload in shift_ws_payloads:
            self._emit_ws_event("shift.updated", None, shift_payload)
        return result
