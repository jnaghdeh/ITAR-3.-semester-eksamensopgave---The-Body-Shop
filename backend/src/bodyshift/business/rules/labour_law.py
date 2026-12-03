"""Statutory Danish labour-law compliance rules (T047, US-05, FR-011.1–FR-011.5).

Layer 2 (business) ONLY: pure Python, zero FastAPI, Pydantic, or psycopg imports.
All calendar-day calculations are anchored to `ZoneInfo("Europe/Copenhagen")`, while
elapsed durations (rest gaps, gross/net shift hours across 23h/25h DST transitions) are
computed in exact UTC elapsed seconds and exact rational arithmetic (`fractions.Fraction`).

Implements the 5 statutory Danish labour-law rules:
1. `REST_11H`: >= 660 minutes daily rest between distinct local workdays across midnight/DST
   (non-overlapping shifts on the same local workday are treated as one workday).
2. `WEEKLY_DAY_OFF`: <= 6 consecutive local working dates in any 7-day sliding window.
3. `MAX_48H_AVG`: rolling 17-week (119 local calendar days) average <= 48.00 net hours/week
   (fixed /17 divisor, unpaid breaks excluded, closed linked `time_entries` replace planned
   shift hours, unscheduled closed `time_entries` & unclocked/future shifts included,
   `GODKENDT` `FERIEOENSKE` credited at prorated `contract_weekly_hours`, `is_sick_reported`
   shifts retain scheduled net hours).
4. `MANDATORY_BREAK_6H`: shifts with gross duration >= 360 minutes require `break_minutes >= 30`.
5. `SHIFT_CONFLICT`: overlapping shifts for the same employee (`can_override=False`),
   registered unavailability (`UTILGAENGELIGHED` + `REGISTRERET`), approved vacation
   (`FERIEOENSKE` + `GODKENDT`), and registered sick leave (`BLOCKING`, `can_override=True`);
   pending vacation wishes (`FERIEOENSKE` + `AFVENTER`) emit non-blocking `WARNING`.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from uuid import UUID
from zoneinfo import ZoneInfo

from bodyshift.business.models import ComplianceWarningData

DEFAULT_STORE_TIMEZONE = "Europe/Copenhagen"

RULE_REST_11H = "REST_11H"
RULE_WEEKLY_DAY_OFF = "WEEKLY_DAY_OFF"
RULE_MAX_48H_AVG = "MAX_48H_AVG"
RULE_MANDATORY_BREAK_6H = "MANDATORY_BREAK_6H"
RULE_SHIFT_CONFLICT = "SHIFT_CONFLICT"

MIN_REST_MINUTES = 660
MAX_CONSECUTIVE_WORK_DAYS = 6
ROLLING_WEEKS = 17
ROLLING_DAYS = ROLLING_WEEKS * 7  # 119 local calendar days
MAX_WEEKLY_AVG_HOURS = Fraction(48, 1)
MAX_17W_TOTAL_HOURS = MAX_WEEKLY_AVG_HOURS * ROLLING_WEEKS  # 816 exact hours
MANDATORY_BREAK_THRESHOLD_MINUTES = 360
MIN_MANDATORY_BREAK_MINUTES = 30


@dataclass(frozen=True, slots=True)
class RuleShiftInput:
    """Pure-Python shift representation consumed by the compliance engine."""

    id: UUID | None
    employee_id: UUID | None
    starts_at: datetime
    ends_at: datetime
    break_minutes: int
    shift_type_code: str = "AABNEVAGT"
    local_date: date | None = None
    is_sick_reported: bool = False
    open_status: str = "NONE"


@dataclass(frozen=True, slots=True)
class RuleTimeEntryInput:
    """Pure-Python closed time-entry input used for 17-week 48h deduplication."""

    id: UUID
    employee_id: UUID
    shift_id: UUID | None
    clock_in_at: datetime
    clock_out_at: datetime
    break_minutes: int = 0


@dataclass(frozen=True, slots=True)
class RuleUnavailabilityInput:
    """Pure-Python unavailability or vacation record input."""

    id: UUID
    employee_id: UUID
    record_type: str
    starts_at: datetime
    ends_at: datetime
    status: str


@dataclass(frozen=True, slots=True)
class RuleEmployeeInput:
    """Pure-Python employee metadata needed by labour-law and competency rules."""

    id: UUID
    full_name: str
    competencies: tuple[str, ...] = ()
    contract_weekly_hours: Decimal = Decimal("37.0")
    is_active: bool = True


def _to_utc(dt: datetime, tz: ZoneInfo) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz).astimezone(UTC)
    return dt.astimezone(UTC)


def _to_local(dt: datetime, tz: ZoneInfo) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def resolve_shift_local_date(shift: RuleShiftInput, tz: ZoneInfo) -> date:
    """Return authoritative store-local calendar date for a shift."""
    if shift.local_date is not None:
        return shift.local_date
    return _to_local(shift.starts_at, tz).date()


def elapsed_seconds(start: datetime, end: datetime, tz: ZoneInfo) -> int:
    """Compute exact physical elapsed seconds between two datetimes across DST."""
    delta = _to_utc(end, tz) - _to_utc(start, tz)
    return int(delta.total_seconds())


def net_hours_fraction(
    start: datetime,
    end: datetime,
    break_minutes: int,
    tz: ZoneInfo,
) -> Fraction:
    """Compute exact net working hours (gross elapsed minus unpaid break, floor 0)."""
    gross_sec = elapsed_seconds(start, end, tz)
    net_sec = max(0, gross_sec - max(0, break_minutes) * 60)
    return Fraction(net_sec, 3600)


def _format_da_number(value: Decimal, places: int = 2) -> str:
    quantum = Decimal(10) ** (-places)
    rounded = value.quantize(quantum, rounding=ROUND_HALF_UP)
    return f"{rounded:.{places}f}".replace(".", ",")


def _format_da_date(day: date) -> str:
    return day.strftime("%d/%m/%Y")


def _format_da_time(dt: datetime, tz: ZoneInfo) -> str:
    return _to_local(dt, tz).strftime("%H:%M")


def _employee_label(
    employee_id: UUID | None,
    employees: Mapping[UUID, RuleEmployeeInput],
) -> str:
    if employee_id is None:
        return "Medarbejder"
    emp = employees.get(employee_id)
    return emp.full_name if emp is not None else "Medarbejder"


def _same_shift(a: RuleShiftInput, b: RuleShiftInput) -> bool:
    if a is b:
        return True
    return a.id is not None and b.id is not None and a.id == b.id


def _vacation_local_dates(
    rec: RuleUnavailabilityInput,
    tz: ZoneInfo,
) -> list[date]:
    """Expand a vacation record into its inclusive store-local calendar dates.

    Handles both exclusive-midnight intervals (`2026-07-06 00:00` -> `2026-07-13 00:00` = 7 days)
    and inclusive end-of-day intervals (`2026-07-06 00:00` -> `2026-07-12 23:59` = 7 days).
    """
    start_local = _to_local(rec.starts_at, tz)
    end_local = _to_local(rec.ends_at, tz)
    if end_local <= start_local:
        return []
    start_day = start_local.date()
    end_day = end_local.date()
    if end_local.time() == time(0, 0) and end_day > start_day:
        end_day = end_day - timedelta(days=1)

    dates: list[date] = []
    cursor = start_day
    while cursor <= end_day:
        dates.append(cursor)
        cursor += timedelta(days=1)
    return dates


# ---------------------------------------------------------------------------
# Rule 1: REST_11H (FR-011.1)
# ---------------------------------------------------------------------------


def _build_rest_warning(
    *,
    prev_shift: RuleShiftInput,
    next_shift: RuleShiftInput,
    gap_seconds: int,
    employee_id: UUID,
    employees: Mapping[UUID, RuleEmployeeInput],
    tz: ZoneInfo,
) -> ComplianceWarningData:
    emp_name = _employee_label(employee_id, employees)
    rest_hours = Decimal(gap_seconds) / Decimal(3600)
    hours_da = _format_da_number(rest_hours, places=1)
    prev_date_str = _format_da_date(resolve_shift_local_date(prev_shift, tz))
    next_date = resolve_shift_local_date(next_shift, tz)
    next_date_str = _format_da_date(next_date)
    prev_end_str = _format_da_time(prev_shift.ends_at, tz)
    next_start_str = _format_da_time(next_shift.starts_at, tz)
    return ComplianceWarningData(
        rule_code=RULE_REST_11H,
        severity="BLOCKING",
        employee_id=employee_id,
        local_date=next_date,
        message_da=(
            f"Brud på 11-timers reglen for {emp_name} – kun {hours_da} timers hvile "
            f"mellem vagt d. {prev_date_str} kl. {prev_end_str} og vagt d. {next_date_str} "
            f"kl. {next_start_str} (krav: mindst 11 timer)."
        ),
        can_override=True,
    )


def check_rest_11h_for_shift(
    *,
    candidate: RuleShiftInput,
    other_shifts: Sequence[RuleShiftInput],
    employees: Mapping[UUID, RuleEmployeeInput],
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> list[ComplianceWarningData]:
    """Check 11-hour daily rest (`>= 660` min) between distinct local workdays.

    Non-overlapping shifts on the same `Europe/Copenhagen` local workday (e.g.
    `10:00-14:30` + `14:30-19:00` or same-day split shifts) are treated as part of
    the same workday rather than triggering a false `0,0`h `REST_11H` block, while
    actual overlaps remain strictly blocked by `SHIFT_CONFLICT` (`can_override=False`).
    """
    if candidate.employee_id is None or candidate.is_sick_reported:
        return []

    tz = ZoneInfo(store_timezone)
    cand_date = resolve_shift_local_date(candidate, tz)
    cand_start = _to_utc(candidate.starts_at, tz)
    cand_end = _to_utc(candidate.ends_at, tz)

    nearest_prev: tuple[datetime, RuleShiftInput] | None = None
    nearest_next: tuple[datetime, RuleShiftInput] | None = None

    for other in other_shifts:
        if _same_shift(candidate, other):
            continue
        if other.employee_id != candidate.employee_id or other.is_sick_reported:
            continue
        if resolve_shift_local_date(other, tz) == cand_date:
            continue
        other_start = _to_utc(other.starts_at, tz)
        other_end = _to_utc(other.ends_at, tz)
        if other_end <= cand_start and (nearest_prev is None or other_end > nearest_prev[0]):
            nearest_prev = (other_end, other)
        if other_start >= cand_end and (nearest_next is None or other_start < nearest_next[0]):
            nearest_next = (other_start, other)

    warnings: list[ComplianceWarningData] = []
    min_rest_seconds = MIN_REST_MINUTES * 60

    if nearest_prev is not None:
        prev_end, prev_shift = nearest_prev
        gap_sec = int((cand_start - prev_end).total_seconds())
        if 0 <= gap_sec < min_rest_seconds:
            warnings.append(
                _build_rest_warning(
                    prev_shift=prev_shift,
                    next_shift=candidate,
                    gap_seconds=gap_sec,
                    employee_id=candidate.employee_id,
                    employees=employees,
                    tz=tz,
                )
            )

    if nearest_next is not None:
        next_start, next_shift = nearest_next
        gap_sec = int((next_start - cand_end).total_seconds())
        if 0 <= gap_sec < min_rest_seconds:
            warnings.append(
                _build_rest_warning(
                    prev_shift=candidate,
                    next_shift=next_shift,
                    gap_seconds=gap_sec,
                    employee_id=candidate.employee_id,
                    employees=employees,
                    tz=tz,
                )
            )

    return warnings


def check_rest_11h_for_schedule(
    *,
    schedule_shifts: Sequence[RuleShiftInput],
    all_shifts: Sequence[RuleShiftInput],
    employees: Mapping[UUID, RuleEmployeeInput],
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> list[ComplianceWarningData]:
    """Check 11-hour daily rest across distinct local workdays for all scheduled staff."""
    tz = ZoneInfo(store_timezone)
    schedule_ids = {s.id for s in schedule_shifts if s.id is not None}
    schedule_objs = {id(s) for s in schedule_shifts}
    target_employees = {
        s.employee_id
        for s in schedule_shifts
        if s.employee_id is not None and not s.is_sick_reported
    }

    by_emp_day: dict[UUID, dict[date, list[RuleShiftInput]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for shift in all_shifts:
        if shift.employee_id in target_employees and not shift.is_sick_reported:
            day = resolve_shift_local_date(shift, tz)
            by_emp_day[shift.employee_id][day].append(shift)

    min_rest_seconds = MIN_REST_MINUTES * 60
    warnings: list[ComplianceWarningData] = []

    for emp_id, shifts_by_day in by_emp_day.items():
        ordered_days = sorted(shifts_by_day.keys())
        for idx in range(len(ordered_days) - 1):
            prev_day_shifts = shifts_by_day[ordered_days[idx]]
            next_day_shifts = shifts_by_day[ordered_days[idx + 1]]

            prev_shift = max(prev_day_shifts, key=lambda s: _to_utc(s.ends_at, tz))
            next_shift = min(next_day_shifts, key=lambda s: _to_utc(s.starts_at, tz))

            in_schedule = (
                (prev_shift.id in schedule_ids)
                or (next_shift.id in schedule_ids)
                or (id(prev_shift) in schedule_objs)
                or (id(next_shift) in schedule_objs)
            )
            if not in_schedule:
                continue
            next_start_utc = _to_utc(next_shift.starts_at, tz)
            prev_end_utc = _to_utc(prev_shift.ends_at, tz)
            gap_sec = int((next_start_utc - prev_end_utc).total_seconds())
            if 0 <= gap_sec < min_rest_seconds:
                warnings.append(
                    _build_rest_warning(
                        prev_shift=prev_shift,
                        next_shift=next_shift,
                        gap_seconds=gap_sec,
                        employee_id=emp_id,
                        employees=employees,
                        tz=tz,
                    )
                )

    return warnings


# ---------------------------------------------------------------------------
# Rule 2: WEEKLY_DAY_OFF (FR-011.2)
# ---------------------------------------------------------------------------


def _consecutive_runs(work_dates: set[date]) -> list[tuple[date, date, int]]:
    if not work_dates:
        return []
    ordered = sorted(work_dates)
    runs: list[tuple[date, date, int]] = []
    run_start = ordered[0]
    run_end = ordered[0]
    for day in ordered[1:]:
        if day == run_end + timedelta(days=1):
            run_end = day
        else:
            runs.append((run_start, run_end, (run_end - run_start).days + 1))
            run_start = day
            run_end = day
    runs.append((run_start, run_end, (run_end - run_start).days + 1))
    return runs


def _build_weekly_day_off_warning(
    *,
    employee_id: UUID,
    anchor_date: date,
    run_start: date,
    run_end: date,
    run_length: int,
    employees: Mapping[UUID, RuleEmployeeInput],
) -> ComplianceWarningData:
    emp_name = _employee_label(employee_id, employees)
    return ComplianceWarningData(
        rule_code=RULE_WEEKLY_DAY_OFF,
        severity="BLOCKING",
        employee_id=employee_id,
        local_date=anchor_date,
        message_da=(
            f"Brud på ugentligt fridøgn for {emp_name} – {run_length} arbejdsdage i træk "
            f"({run_start.strftime('%d/%m')}–{run_end.strftime('%d/%m')}; "
            f"maks. {MAX_CONSECUTIVE_WORK_DAYS} sammenhængende arbejdsdage)."
        ),
        can_override=True,
    )


def check_weekly_day_off_for_shift(
    *,
    candidate: RuleShiftInput,
    all_employee_shifts: Sequence[RuleShiftInput],
    employees: Mapping[UUID, RuleEmployeeInput],
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> list[ComplianceWarningData]:
    """Check that adding/updating `candidate` creates at most 6 consecutive working days."""
    if candidate.employee_id is None or candidate.is_sick_reported:
        return []

    tz = ZoneInfo(store_timezone)
    cand_date = resolve_shift_local_date(candidate, tz)
    work_dates = {
        resolve_shift_local_date(s, tz)
        for s in all_employee_shifts
        if s.employee_id == candidate.employee_id and not s.is_sick_reported
    }
    work_dates.add(cand_date)

    for run_start, run_end, run_len in _consecutive_runs(work_dates):
        if run_start <= cand_date <= run_end and run_len > MAX_CONSECUTIVE_WORK_DAYS:
            return [
                _build_weekly_day_off_warning(
                    employee_id=candidate.employee_id,
                    anchor_date=cand_date,
                    run_start=run_start,
                    run_end=run_end,
                    run_length=run_len,
                    employees=employees,
                )
            ]
    return []


def check_weekly_day_off_for_schedule(
    *,
    start_date: date,
    end_date: date,
    schedule_shifts: Sequence[RuleShiftInput],
    all_shifts: Sequence[RuleShiftInput],
    employees: Mapping[UUID, RuleEmployeeInput],
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> list[ComplianceWarningData]:
    """Check weekly day-off runs overlapping `[start_date, end_date]` for all scheduled staff."""
    tz = ZoneInfo(store_timezone)
    target_employees = {
        s.employee_id
        for s in schedule_shifts
        if s.employee_id is not None and not s.is_sick_reported
    }
    work_dates_by_emp: dict[UUID, set[date]] = defaultdict(set)
    for shift in all_shifts:
        if shift.employee_id in target_employees and not shift.is_sick_reported:
            work_dates_by_emp[shift.employee_id].add(resolve_shift_local_date(shift, tz))

    warnings: list[ComplianceWarningData] = []
    for emp_id, work_dates in work_dates_by_emp.items():
        for run_start, run_end, run_len in _consecutive_runs(work_dates):
            if run_len > MAX_CONSECUTIVE_WORK_DAYS and (
                run_start <= end_date and run_end >= start_date
            ):
                seventh_day = run_start + timedelta(days=MAX_CONSECUTIVE_WORK_DAYS)
                anchor = min(max(seventh_day, start_date), run_end)
                warnings.append(
                    _build_weekly_day_off_warning(
                        employee_id=emp_id,
                        anchor_date=anchor,
                        run_start=run_start,
                        run_end=run_end,
                        run_length=run_len,
                        employees=employees,
                    )
                )
    return warnings


# ---------------------------------------------------------------------------
# Rule 3: MAX_48H_AVG (FR-011.3)
# ---------------------------------------------------------------------------


def _build_employee_daily_net_hours(
    *,
    employee_id: UUID,
    employee_shifts: Sequence[RuleShiftInput],
    closed_time_entries: Sequence[RuleTimeEntryInput],
    unavailability: Sequence[RuleUnavailabilityInput],
    contract_weekly_hours: Decimal,
    tz: ZoneInfo,
) -> dict[date, Fraction]:
    """Compute exact net hours per `Europe/Copenhagen` local calendar date for an employee.

    FR-011.3 rules:
    - Closed linked `time_entries` (`shift_id IS NOT NULL`) replace their linked `shift`'s
      planned hours (zero double-counting).
    - Unscheduled closed `time_entries` (`shift_id IS NULL`) contribute their net hours.
    - Unclocked/future `shifts` (including `is_sick_reported=True`) contribute planned net hours.
    - Approved vacations (`FERIEOENSKE` with `status == 'GODKENDT'`) credit prorated
      `contract_weekly_hours / 7` per covered local calendar date.
    """
    daily_hours: dict[date, Fraction] = defaultdict(Fraction)
    linked_shift_ids: set[UUID] = set()

    for te in closed_time_entries:
        if te.employee_id != employee_id:
            continue
        if te.shift_id is not None:
            linked_shift_ids.add(te.shift_id)
        te_date = _to_local(te.clock_in_at, tz).date()
        daily_hours[te_date] += net_hours_fraction(
            te.clock_in_at, te.clock_out_at, te.break_minutes, tz
        )

    for shift in employee_shifts:
        if shift.employee_id != employee_id:
            continue
        if shift.id is not None and shift.id in linked_shift_ids:
            continue
        shift_date = resolve_shift_local_date(shift, tz)
        daily_hours[shift_date] += net_hours_fraction(
            shift.starts_at, shift.ends_at, shift.break_minutes, tz
        )

    approved_vacation_dates: set[date] = set()
    for rec in unavailability:
        if (
            rec.employee_id == employee_id
            and rec.record_type == "FERIEOENSKE"
            and rec.status == "GODKENDT"
        ):
            approved_vacation_dates.update(_vacation_local_dates(rec, tz))

    if approved_vacation_dates and contract_weekly_hours > 0:
        daily_credit = Fraction(contract_weekly_hours) / Fraction(7, 1)
        for vac_date in approved_vacation_dates:
            daily_hours[vac_date] += daily_credit

    return daily_hours


def _find_worst_17w_window(
    *,
    daily_hours: Mapping[date, Fraction],
    eval_start: date,
    eval_end: date,
) -> tuple[Fraction, date, date]:
    """Find the 119-day sliding window overlapping `[eval_start, eval_end]` with maximum hours."""
    first_window_start = eval_start - timedelta(days=ROLLING_DAYS - 1)
    last_window_start = eval_end
    last_covered_day = last_window_start + timedelta(days=ROLLING_DAYS - 1)
    total_span_days = (last_covered_day - first_window_start).days + 1

    # Prefix sum array over dense local calendar days for exact O(N) sliding window evaluation.
    prefix: list[Fraction] = [Fraction(0, 1)] * (total_span_days + 1)
    for idx in range(total_span_days):
        day = first_window_start + timedelta(days=idx)
        prefix[idx + 1] = prefix[idx] + daily_hours.get(day, Fraction(0, 1))

    worst_total = Fraction(-1, 1)
    worst_start = first_window_start
    worst_end = first_window_start + timedelta(days=ROLLING_DAYS - 1)

    window_count = (last_window_start - first_window_start).days + 1
    for offset in range(window_count):
        window_total = prefix[offset + ROLLING_DAYS] - prefix[offset]
        if window_total > worst_total:
            worst_total = window_total
            worst_start = first_window_start + timedelta(days=offset)
            worst_end = worst_start + timedelta(days=ROLLING_DAYS - 1)

    return worst_total, worst_start, worst_end


def _build_max_48h_warning(
    *,
    employee_id: UUID,
    anchor_date: date,
    total_hours: Fraction,
    window_start: date,
    window_end: date,
    employees: Mapping[UUID, RuleEmployeeInput],
) -> ComplianceWarningData:
    emp_name = _employee_label(employee_id, employees)
    avg_fraction = total_hours / Fraction(ROLLING_WEEKS, 1)
    avg_dec = (Decimal(avg_fraction.numerator) / Decimal(avg_fraction.denominator)).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )
    if avg_dec <= Decimal("48.00"):
        avg_dec = Decimal("48.01")
    avg_da = _format_da_number(avg_dec, places=2)
    return ComplianceWarningData(
        rule_code=RULE_MAX_48H_AVG,
        severity="BLOCKING",
        employee_id=employee_id,
        local_date=anchor_date,
        message_da=(
            f"Brud på 48-timers reglen for {emp_name} – gennemsnit på {avg_da} timer/uge "
            f"over 17 uger ({_format_da_date(window_start)}–{_format_da_date(window_end)}; "
            f"maks. 48,00 timer/uge)."
        ),
        can_override=True,
    )


def check_max_48h_avg_for_shift(
    *,
    candidate: RuleShiftInput,
    all_employee_shifts: Sequence[RuleShiftInput],
    employees: Mapping[UUID, RuleEmployeeInput],
    closed_time_entries: Sequence[RuleTimeEntryInput] = (),
    unavailability: Sequence[RuleUnavailabilityInput] = (),
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> list[ComplianceWarningData]:
    """Check rolling 17-week (119-day) 48.00h/week average for `candidate`'s employee."""
    if candidate.employee_id is None:
        return []

    tz = ZoneInfo(store_timezone)
    emp_id = candidate.employee_id
    cand_date = resolve_shift_local_date(candidate, tz)
    emp_info = employees.get(emp_id)
    contract_hours = emp_info.contract_weekly_hours if emp_info is not None else Decimal("37.0")

    combined_shifts = [
        s for s in all_employee_shifts if s.employee_id == emp_id and not _same_shift(candidate, s)
    ]
    combined_shifts.append(candidate)

    daily_hours = _build_employee_daily_net_hours(
        employee_id=emp_id,
        employee_shifts=combined_shifts,
        closed_time_entries=closed_time_entries,
        unavailability=unavailability,
        contract_weekly_hours=contract_hours,
        tz=tz,
    )
    worst_total, win_start, win_end = _find_worst_17w_window(
        daily_hours=daily_hours,
        eval_start=cand_date,
        eval_end=cand_date,
    )
    if worst_total > MAX_17W_TOTAL_HOURS:
        return [
            _build_max_48h_warning(
                employee_id=emp_id,
                anchor_date=cand_date,
                total_hours=worst_total,
                window_start=win_start,
                window_end=win_end,
                employees=employees,
            )
        ]
    return []


def check_max_48h_avg_for_schedule(
    *,
    start_date: date,
    end_date: date,
    schedule_shifts: Sequence[RuleShiftInput],
    all_shifts: Sequence[RuleShiftInput],
    employees: Mapping[UUID, RuleEmployeeInput],
    closed_time_entries: Sequence[RuleTimeEntryInput] = (),
    unavailability: Sequence[RuleUnavailabilityInput] = (),
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> list[ComplianceWarningData]:
    """Check rolling 17-week 48.00h/week average for every employee on the schedule."""
    tz = ZoneInfo(store_timezone)
    target_employees = {s.employee_id for s in schedule_shifts if s.employee_id is not None}
    shifts_by_emp: dict[UUID, list[RuleShiftInput]] = defaultdict(list)
    for shift in all_shifts:
        if shift.employee_id in target_employees:
            shifts_by_emp[shift.employee_id].append(shift)

    warnings: list[ComplianceWarningData] = []
    for emp_id in sorted(target_employees, key=str):
        emp_info = employees.get(emp_id)
        contract_hours = emp_info.contract_weekly_hours if emp_info is not None else Decimal("37.0")
        daily_hours = _build_employee_daily_net_hours(
            employee_id=emp_id,
            employee_shifts=shifts_by_emp.get(emp_id, ()),
            closed_time_entries=closed_time_entries,
            unavailability=unavailability,
            contract_weekly_hours=contract_hours,
            tz=tz,
        )
        worst_total, win_start, win_end = _find_worst_17w_window(
            daily_hours=daily_hours,
            eval_start=start_date,
            eval_end=end_date,
        )
        if worst_total > MAX_17W_TOTAL_HOURS:
            anchor = min(max(win_end, start_date), end_date)
            warnings.append(
                _build_max_48h_warning(
                    employee_id=emp_id,
                    anchor_date=anchor,
                    total_hours=worst_total,
                    window_start=win_start,
                    window_end=win_end,
                    employees=employees,
                )
            )
    return warnings


# ---------------------------------------------------------------------------
# Rule 4: MANDATORY_BREAK_6H (FR-011.4)
# ---------------------------------------------------------------------------


def check_mandatory_break_6h(
    shift: RuleShiftInput,
    *,
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> list[ComplianceWarningData]:
    """Shifts with gross elapsed duration >= 360 min require break_minutes >= 30."""
    tz = ZoneInfo(store_timezone)
    gross_sec = elapsed_seconds(shift.starts_at, shift.ends_at, tz)
    if gross_sec >= MANDATORY_BREAK_THRESHOLD_MINUTES * 60 and (
        shift.break_minutes < MIN_MANDATORY_BREAK_MINUTES
    ):
        local_day = resolve_shift_local_date(shift, tz)
        gross_hours_da = _format_da_number(Decimal(gross_sec) / Decimal(3600), places=1)
        start_str = _format_da_time(shift.starts_at, tz)
        end_str = _format_da_time(shift.ends_at, tz)
        return [
            ComplianceWarningData(
                rule_code=RULE_MANDATORY_BREAK_6H,
                severity="BLOCKING",
                employee_id=shift.employee_id,
                local_date=local_day,
                message_da=(
                    f"Manglende lovpligtig pause på vagt d. {_format_da_date(local_day)} "
                    f"({start_str}–{end_str}, {gross_hours_da} timer) – vagter på 6 timer eller "
                    f"derover skal have mindst {MIN_MANDATORY_BREAK_MINUTES} minutters "
                    f"sammenhængende pause (angivet: {shift.break_minutes} min.)."
                ),
                can_override=True,
            )
        ]
    return []


# ---------------------------------------------------------------------------
# Rule 5: SHIFT_CONFLICT (FR-011.5)
# ---------------------------------------------------------------------------


def check_shift_conflicts_for_shift(
    *,
    candidate: RuleShiftInput,
    other_shifts: Sequence[RuleShiftInput],
    unavailability: Sequence[RuleUnavailabilityInput],
    employees: Mapping[UUID, RuleEmployeeInput],
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> list[ComplianceWarningData]:
    """Check double-booking (non-overridable), unavailability, vacation, and sick conflicts."""
    if candidate.employee_id is None or candidate.is_sick_reported:
        return []

    tz = ZoneInfo(store_timezone)
    emp_id = candidate.employee_id
    emp_name = _employee_label(emp_id, employees)
    cand_start = _to_utc(candidate.starts_at, tz)
    cand_end = _to_utc(candidate.ends_at, tz)
    cand_date = resolve_shift_local_date(candidate, tz)
    cand_date_str = _format_da_date(cand_date)

    warnings: list[ComplianceWarningData] = []
    seen_sick_conflict = False

    # 1. Double-booking against active non-sick shifts (strictly non-overridable!)
    #    and sick-leave conflicts against sick-reported shifts (BLOCKING, overridable).
    for other in other_shifts:
        if _same_shift(candidate, other) or other.employee_id != emp_id:
            continue
        other_start = _to_utc(other.starts_at, tz)
        other_end = _to_utc(other.ends_at, tz)
        overlaps = other_start < cand_end and other_end > cand_start

        if other.is_sick_reported:
            same_day = resolve_shift_local_date(other, tz) == cand_date
            if (overlaps or same_day) and not seen_sick_conflict:
                seen_sick_conflict = True
                warnings.append(
                    ComplianceWarningData(
                        rule_code=RULE_SHIFT_CONFLICT,
                        severity="BLOCKING",
                        employee_id=emp_id,
                        local_date=cand_date,
                        message_da=(
                            f"Konflikt med registreret sygemelding for {emp_name} "
                            f"d. {cand_date_str}."
                        ),
                        can_override=True,
                    )
                )
        elif overlaps:
            other_start_str = _format_da_time(other.starts_at, tz)
            other_end_str = _format_da_time(other.ends_at, tz)
            warnings.append(
                ComplianceWarningData(
                    rule_code=RULE_SHIFT_CONFLICT,
                    severity="BLOCKING",
                    employee_id=emp_id,
                    local_date=cand_date,
                    message_da=(
                        f"Dobbeltbooking for {emp_name} d. {cand_date_str} – vagten overlapper "
                        f"en eksisterende vagt ({other_start_str}–{other_end_str}). "
                        f"Dobbeltbooking kan ikke tilsidesættes."
                    ),
                    can_override=False,
                )
            )

    # 2. Unavailability & vacation records
    for rec in unavailability:
        if rec.employee_id != emp_id:
            continue
        rec_start = _to_utc(rec.starts_at, tz)
        rec_end = _to_utc(rec.ends_at, tz)
        if not (rec_start < cand_end and rec_end > cand_start):
            continue

        if rec.record_type == "UTILGAENGELIGHED" and rec.status in ("REGISTRERET", "GODKENDT"):
            rec_s = _format_da_time(rec.starts_at, tz)
            rec_e = _format_da_time(rec.ends_at, tz)
            status_label = "godkendt" if rec.status == "GODKENDT" else "registreret"
            warnings.append(
                ComplianceWarningData(
                    rule_code=RULE_SHIFT_CONFLICT,
                    severity="BLOCKING",
                    employee_id=emp_id,
                    local_date=cand_date,
                    message_da=(
                        f"Konflikt med {status_label} utilgængelighed for {emp_name} "
                        f"d. {cand_date_str} ({rec_s}–{rec_e})."
                    ),
                    can_override=True,
                )
            )
        elif rec.record_type == "UTILGAENGELIGHED" and rec.status == "AFVENTER":
            rec_s = _format_da_time(rec.starts_at, tz)
            rec_e = _format_da_time(rec.ends_at, tz)
            warnings.append(
                ComplianceWarningData(
                    rule_code=RULE_SHIFT_CONFLICT,
                    severity="WARNING",
                    employee_id=emp_id,
                    local_date=cand_date,
                    message_da=(
                        f"Bemærk: {emp_name} har en afventende utilgængelighed "
                        f"({rec_s}–{rec_e}), der overlapper vagten d. {cand_date_str}."
                    ),
                    can_override=True,
                )
            )
        elif rec.record_type == "FERIEOENSKE" and rec.status == "GODKENDT":
            warnings.append(
                ComplianceWarningData(
                    rule_code=RULE_SHIFT_CONFLICT,
                    severity="BLOCKING",
                    employee_id=emp_id,
                    local_date=cand_date,
                    message_da=(
                        f"Konflikt med godkendt ferie for {emp_name} d. {cand_date_str}."
                    ),
                    can_override=True,
                )
            )
        elif rec.record_type == "FERIEOENSKE" and rec.status == "AFVENTER":
            warnings.append(
                ComplianceWarningData(
                    rule_code=RULE_SHIFT_CONFLICT,
                    severity="WARNING",
                    employee_id=emp_id,
                    local_date=cand_date,
                    message_da=(
                        f"Bemærk: {emp_name} har et afventende ferieønske, der overlapper "
                        f"vagten d. {cand_date_str}."
                    ),
                    can_override=True,
                )
            )

    return warnings
