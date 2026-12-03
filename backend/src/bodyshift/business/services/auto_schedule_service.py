"""Deterministic draft auto-scheduler service (T146, FR-033, US-04/US-05/US-08).

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Enforces:
- `BUTIKSCHEF`-only access (`403 FORBIDDEN_ROLE` for employees)
- Strict `KLADDE` schedule guard (`409 SCHEDULE_NOT_DRAFT` on `UDGIVET` schedules)
- Zero employee notifications emitted while filling draft schedules (FR-009)
- Effective opening hours & Danish public holidays via `danish_holidays.get_effective_store_hours`
- Minimum 2 simultaneous staff (`MIN_STAFFING_2`), opening/closing keyholder coverage
  (`KEYHOLDER_COVERAGE`), *Nyansat* supervision (`NYANSAT_SUPERVISION`), `>= 30 min` breaks
  on `>= 6h` shifts (`MANDATORY_BREAK_6H`), valid `AABNEVAGT`/`LUKKEVAGT` time windows
  (`SHIFT_TYPE_HOURS`), 11h daily rest (`REST_11H`), weekly day off (`WEEKLY_DAY_OFF`),
  rolling 17-week 48h average (`MAX_48H_AVG`), and zero overlap with approved/pending
  unavailability, vacation wishes, or sickness (`SHIFT_CONFLICT`)
- Fair distribution toward `contract_weekly_hours` with full-time (`>= 35h`) staff prioritised
  on weekdays and at most approximately every 3rd weekend
- Authoritative final verification through `evaluate_schedule_compliance`.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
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
    ScheduleAutoFillResultData,
    StoreOpeningHour,
)
from bodyshift.business.rules.competencies import (
    KEYHOLDER_WINDOW_MINUTES,
    MIN_STAFFING_COUNT,
    check_day_keyholder_coverage,
    check_min_staffing_2_for_date,
    check_nyansat_supervision_for_date,
    check_shift_type_hours,
    check_vareopfyldning_keyholder,
    is_keyholder,
    is_supervisor,
    requires_nyansat_supervision,
)
from bodyshift.business.rules.danish_holidays import get_effective_store_hours
from bodyshift.business.rules.engine import (
    RuleEmployeeInput,
    RuleShiftInput,
    RuleTimeEntryInput,
    RuleUnavailabilityInput,
)
from bodyshift.business.rules.labour_law import (
    MANDATORY_BREAK_THRESHOLD_MINUTES,
    MIN_MANDATORY_BREAK_MINUTES,
    check_max_48h_avg_for_shift,
    check_rest_11h_for_shift,
    check_shift_conflicts_for_shift,
    check_weekly_day_off_for_shift,
    elapsed_seconds,
    net_hours_fraction,
    resolve_shift_local_date,
)
from bodyshift.business.services.schedule_service import (
    ROLLING_COMPLIANCE_WINDOW_DAYS,
    ScheduleService,
    _to_opening_hour,
    _to_rule_employee,
    _to_rule_shift,
    _to_rule_time_entries,
    _to_rule_unavailability,
)
from bodyshift.data.db import (
    CheckViolationError,
    DataError,
    DataUnavailableError,
    ForeignKeyViolationError,
)
from bodyshift.data.records import EmployeeRecord, ShiftRecord, ShiftTypeRecord
from bodyshift.data.uow import UnitOfWorkFactory

MANAGER_ROLE = "BUTIKSCHEF"
STAFF_ROLE = "BUTIKSMEDARBEJDER"
STRATEGY_FILL_GAPS = "FILL_GAPS"
STRATEGY_REPLACE_DRAFT = "REPLACE_DRAFT"
VALID_STRATEGIES = frozenset({STRATEGY_FILL_GAPS, STRATEGY_REPLACE_DRAFT})

FULL_TIME_WEEKLY_HOURS_THRESHOLD = Decimal("35.0")
LONG_DAY_OPEN_MINUTES_THRESHOLD = 420  # > 7h open (e.g. Mon-Fri 10:00-19:00)
SHIFT_PREP_BUFFER_MINUTES = 15
MAX_PARTIAL_DAY_ADDED_SHIFTS = 6


@dataclass(frozen=True, slots=True)
class _SlotSpec:
    """Planned shift time-slot specification on a single local calendar date."""

    local_date: date
    shift_type_code: str
    starts_at: datetime
    ends_at: datetime
    break_minutes: int
    requires_keyholder: bool = False
    requires_supervisor: bool = False
    prefer_full_time: bool = False
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class _PlannedAssignment:
    """In-memory shift candidate produced before persisting to PostgreSQL."""

    slot: _SlotSpec
    employee_id: UUID
    rule_shift: RuleShiftInput


def _iso_week_key(day: date) -> tuple[int, int]:
    iso = day.isocalendar()
    return (iso.year, iso.week)


def _weekend_saturday(day: date) -> date | None:
    """Return the Saturday date anchoring `day`'s weekend, or None for Mon–Fri."""
    if day.weekday() == 5:
        return day
    if day.weekday() == 6:
        return day - timedelta(days=1)
    return None


def _default_break_minutes(starts_at: datetime, ends_at: datetime, tz: ZoneInfo) -> int:
    """Return 30 min break whenever elapsed shift duration is >= 6 hours, else 0."""
    gross_sec = elapsed_seconds(starts_at, ends_at, tz)
    if gross_sec >= MANDATORY_BREAK_THRESHOLD_MINUTES * 60:
        return MIN_MANDATORY_BREAK_MINUTES
    return 0


def _consecutive_run_length_with_day(work_dates: set[date], candidate_day: date) -> int:
    """Return contiguous working-day run length containing `candidate_day`."""
    length = 1
    prev = candidate_day - timedelta(days=1)
    while prev in work_dates:
        length += 1
        prev -= timedelta(days=1)
    nxt = candidate_day + timedelta(days=1)
    while nxt in work_dates:
        length += 1
        nxt += timedelta(days=1)
    return length


def _fmt_date_da(day: date) -> str:
    return day.strftime("%d/%m/%Y")


def _build_two_shift_plan(
    *,
    day: date,
    opens_at: time,
    closes_at: time,
    tz: ZoneInfo,
) -> list[_SlotSpec]:
    """Build a compliant 2-shift full-day plan (used on weekends, short days, or fallback)."""
    open_dt = datetime.combine(day, opens_at, tzinfo=tz)
    close_dt = datetime.combine(day, closes_at, tzinfo=tz)
    day_min = datetime.combine(day, time(0, 0), tzinfo=tz)
    day_max = datetime.combine(day, time(23, 55), tzinfo=tz)

    s_open = max(day_min, open_dt - timedelta(minutes=SHIFT_PREP_BUFFER_MINUTES))
    e_close = min(day_max, close_dt + timedelta(minutes=SHIFT_PREP_BUFFER_MINUTES))
    s_open_utc = s_open.astimezone(UTC)
    e_close_utc = e_close.astimezone(UTC)
    brk = _default_break_minutes(s_open_utc, e_close_utc, tz)

    return [
        _SlotSpec(
            local_date=day,
            shift_type_code="AABNEVAGT",
            starts_at=s_open_utc,
            ends_at=e_close_utc,
            break_minutes=brk,
            requires_keyholder=True,
            requires_supervisor=True,
            prefer_full_time=False,
        ),
        _SlotSpec(
            local_date=day,
            shift_type_code="LUKKEVAGT",
            starts_at=s_open_utc,
            ends_at=e_close_utc,
            break_minutes=brk,
            requires_keyholder=False,
            requires_supervisor=False,
            prefer_full_time=False,
        ),
    ]


def _build_four_shift_plan(
    *,
    day: date,
    opens_at: time,
    closes_at: time,
    tz: ZoneInfo,
) -> list[_SlotSpec]:
    """Build a realistic 4-shift weekday plan covering opening/closing keyholders & >=2 staff.

    For standard Mon–Fri `10:00–19:00` store hours this yields:
    - Slot 1 (`AABNEVAGT`, keyholder, full-time priority): `09:45–17:45` (7.5h net, 30m break)
    - Slot 2 (`LUKKEVAGT`, keyholder, full-time priority): `11:30–19:15` (7.25h net, 30m break)
    - Slot 3 (`AABNEVAGT`, support, part-time priority):   `09:45–15:15` (5.5h net, 0m break)
    - Slot 4 (`LUKKEVAGT`, support, part-time priority):   `15:00–19:15` (4.25h net, 0m break)

    Every minute of `[opens_at, closes_at]` has >= 2 staff, opening & closing 30m windows have
    keyholders, and both support slots sit completely inside a supervisor's shift so *Nyansat*
    staff are 100% supervised whenever assigned.
    """
    open_dt = datetime.combine(day, opens_at, tzinfo=tz)
    close_dt = datetime.combine(day, closes_at, tzinfo=tz)
    day_min = datetime.combine(day, time(0, 0), tzinfo=tz)
    day_max = datetime.combine(day, time(23, 55), tzinfo=tz)

    s_open = max(day_min, open_dt - timedelta(minutes=SHIFT_PREP_BUFFER_MINUTES))
    e_close = min(day_max, close_dt + timedelta(minutes=SHIFT_PREP_BUFFER_MINUTES))
    span_minutes = int((e_close - s_open).total_seconds() // 60)

    mid_quarters = (span_minutes // 2) // 15
    mid_dt = s_open + timedelta(minutes=mid_quarters * 15)

    slot1_end = min(e_close, s_open + timedelta(hours=8))
    slot2_start = max(s_open, e_close - timedelta(minutes=465))
    if slot1_end < slot2_start + timedelta(minutes=30):
        slot1_end = min(e_close, max(slot1_end, mid_dt + timedelta(minutes=30)))
        slot2_start = max(s_open, min(slot2_start, mid_dt - timedelta(minutes=30)))

    slot3_end = min(slot1_end, max(slot2_start, mid_dt + timedelta(minutes=45)))
    slot4_start = max(
        slot2_start,
        min(slot3_end - timedelta(minutes=15), mid_dt + timedelta(minutes=30)),
    )
    if slot3_end <= open_dt:
        slot3_end = min(slot1_end, open_dt + timedelta(hours=2))
    if slot4_start >= close_dt:
        slot4_start = max(slot2_start, close_dt - timedelta(hours=2))
    if slot4_start > slot3_end:
        slot4_start = slot3_end

    def _make_slot(
        code: str,
        start_local: datetime,
        end_local: datetime,
        *,
        req_kh: bool,
        prefer_ft: bool,
    ) -> _SlotSpec:
        s_utc = start_local.astimezone(UTC)
        e_utc = end_local.astimezone(UTC)
        return _SlotSpec(
            local_date=day,
            shift_type_code=code,
            starts_at=s_utc,
            ends_at=e_utc,
            break_minutes=_default_break_minutes(s_utc, e_utc, tz),
            requires_keyholder=req_kh,
            requires_supervisor=req_kh,
            prefer_full_time=prefer_ft,
        )

    return [
        _make_slot("AABNEVAGT", s_open, slot1_end, req_kh=True, prefer_ft=True),
        _make_slot("LUKKEVAGT", slot2_start, e_close, req_kh=True, prefer_ft=True),
        _make_slot("AABNEVAGT", s_open, slot3_end, req_kh=False, prefer_ft=False),
        _make_slot("LUKKEVAGT", slot4_start, e_close, req_kh=False, prefer_ft=False),
    ]


def _understaffed_segments_for_date(
    *,
    day: date,
    opens_at: time,
    closes_at: time,
    shifts: Sequence[RuleShiftInput],
    tz: ZoneInfo,
) -> list[tuple[datetime, datetime]]:
    """Return local-time sub-intervals of `[opens_at, closes_at)` with < 2 active staff."""
    open_start = datetime.combine(day, opens_at, tzinfo=tz).astimezone(UTC)
    open_end = datetime.combine(day, closes_at, tzinfo=tz).astimezone(UTC)
    if open_end <= open_start:
        return []

    active_spans: list[tuple[datetime, datetime, UUID]] = []
    points: set[datetime] = {open_start, open_end}
    for shift in shifts:
        if shift.employee_id is None or shift.is_sick_reported:
            continue
        s_start = max(open_start, shift.starts_at.astimezone(UTC))
        s_end = min(open_end, shift.ends_at.astimezone(UTC))
        if s_end > s_start:
            active_spans.append((s_start, s_end, shift.employee_id))
            points.add(s_start)
            points.add(s_end)

    sorted_points = sorted(points)
    understaffed: list[tuple[datetime, datetime]] = []
    for seg_start, seg_end in zip(sorted_points, sorted_points[1:], strict=False):
        if seg_end <= seg_start:
            continue
        staff_on_duty = {
            emp_id
            for s_start, s_end, emp_id in active_spans
            if s_start <= seg_start and s_end >= seg_end
        }
        if len(staff_on_duty) < MIN_STAFFING_COUNT:
            if understaffed and understaffed[-1][1] == seg_start:
                understaffed[-1] = (understaffed[-1][0], seg_end)
            else:
                understaffed.append((seg_start, seg_end))

    return [(s.astimezone(tz), e.astimezone(tz)) for s, e in understaffed]


def _order_dates_weekends_first_per_week(start_date: date, end_date: date) -> list[date]:
    """Group `[start_date, end_date]` by ISO week, ordering Sat/Sun before Mon–Fri per week.

    Scheduling weekends first inside each week guarantees that whenever a full-time 37h
    employee works a weekend day, their weekly hour counter already reflects that shift before
    Mon–Fri are assigned — naturally giving them a weekday off and keeping them on contract norm.
    """
    weeks: dict[tuple[int, int], list[date]] = defaultdict(list)
    week_order: list[tuple[int, int]] = []
    cursor = start_date
    while cursor <= end_date:
        wk = _iso_week_key(cursor)
        if wk not in weeks:
            week_order.append(wk)
        weeks[wk].append(cursor)
        cursor += timedelta(days=1)

    ordered: list[date] = []
    for wk in week_order:
        days = weeks[wk]
        weekends = [d for d in days if d.weekday() >= 5]
        weekdays = [d for d in days if d.weekday() < 5]
        ordered.extend(weekends)
        ordered.extend(weekdays)
    return ordered


class _SolverState:
    """Mutable deterministic tracking state for candidate scoring and hard rule checks."""

    def __init__(
        self,
        *,
        active_employees: Sequence[EmployeeRecord],
        rule_employees: Mapping[UUID, RuleEmployeeInput],
        opening_hours: Sequence[StoreOpeningHour],
        unavailability: Sequence[RuleUnavailabilityInput],
        closed_time_entries: Sequence[RuleTimeEntryInput],
        existing_schedule_shifts: Sequence[RuleShiftInput],
        existing_all_shifts: Sequence[RuleShiftInput],
        schedule_start: date,
        schedule_end: date,
        store_timezone: str,
    ) -> None:
        self.active_employees: list[EmployeeRecord] = sorted(
            active_employees,
            key=lambda e: (e.full_name.casefold(), str(e.id)),
        )
        self.rule_employees = rule_employees
        self.opening_hours = opening_hours
        self.unavailability = unavailability
        self.closed_time_entries = closed_time_entries
        self.store_timezone = store_timezone
        self.tz = ZoneInfo(store_timezone)
        self.schedule_start = schedule_start
        self.schedule_end = schedule_end
        total_days = max(1, (schedule_end - schedule_start).days + 1)
        self.schedule_weeks = max(1.0, total_days / 7.0)

        self.all_shifts: list[RuleShiftInput] = list(existing_all_shifts)
        self.shifts_by_employee: dict[UUID, list[RuleShiftInput]] = defaultdict(list)
        self.schedule_shifts_by_date: dict[date, list[RuleShiftInput]] = defaultdict(list)
        self.work_dates: dict[UUID, set[date]] = defaultdict(set)
        self.weekly_net_hours: dict[tuple[UUID, tuple[int, int]], float] = defaultdict(float)
        self.schedule_net_hours: dict[UUID, float] = defaultdict(float)
        self.worked_weekends: dict[UUID, set[date]] = defaultdict(set)

        for shift in existing_schedule_shifts:
            local_day = resolve_shift_local_date(shift, self.tz)
            self.schedule_shifts_by_date[local_day].append(shift)

        for shift in existing_all_shifts:
            local_day = resolve_shift_local_date(shift, self.tz)
            if shift.employee_id is None:
                continue
            self.shifts_by_employee[shift.employee_id].append(shift)
            if not shift.is_sick_reported:
                self._index_active_shift(shift, local_day)

    def _index_active_shift(self, shift: RuleShiftInput, local_day: date) -> None:
        assert shift.employee_id is not None
        emp_id = shift.employee_id
        self.work_dates[emp_id].add(local_day)
        hours = float(
            net_hours_fraction(shift.starts_at, shift.ends_at, shift.break_minutes, self.tz)
        )
        self.weekly_net_hours[(emp_id, _iso_week_key(local_day))] += hours
        if self.schedule_start <= local_day <= self.schedule_end:
            self.schedule_net_hours[emp_id] += hours
        sat = _weekend_saturday(local_day)
        if sat is not None:
            self.worked_weekends[emp_id].add(sat)

    def add_shift(self, shift: RuleShiftInput) -> None:
        """Record an assigned (or newly created) shift into solver state."""
        local_day = resolve_shift_local_date(shift, self.tz)
        self.all_shifts.append(shift)
        self.schedule_shifts_by_date[local_day].append(shift)
        if shift.employee_id is not None:
            self.shifts_by_employee[shift.employee_id].append(shift)
            if not shift.is_sick_reported:
                self._index_active_shift(shift, local_day)

    def replace_unassigned_shift(
        self,
        old_shift: RuleShiftInput,
        new_shift: RuleShiftInput,
    ) -> None:
        """Replace an unassigned shift placeholder with its assigned counterpart."""
        local_day = resolve_shift_local_date(old_shift, self.tz)
        self.all_shifts = [s for s in self.all_shifts if s.id != old_shift.id]
        self.schedule_shifts_by_date[local_day] = [
            s for s in self.schedule_shifts_by_date[local_day] if s.id != old_shift.id
        ]
        self.add_shift(new_shift)

    def is_candidate_compliant(
        self,
        emp: EmployeeRecord,
        slot: _SlotSpec,
        *,
        extra_day_shifts: Sequence[RuleShiftInput] = (),
        shift_id: UUID | None = None,
    ) -> RuleShiftInput | None:
        """Verify all hard Danish labour-law & competency rules for `(emp, slot)`.

        Returns the valid `RuleShiftInput` when 100% compliant, or `None` if any rule blocks.
        """
        if not emp.is_active or emp.role == MANAGER_ROLE:
            return None
        if slot.requires_keyholder and not is_keyholder(emp.competencies):
            return None
        if slot.requires_supervisor and not is_supervisor(emp.competencies):
            return None

        # Enforce at most 1 active shift per employee per local calendar day.
        if slot.local_date in self.work_dates.get(emp.id, set()):
            return None
        for extra in extra_day_shifts:
            if extra.employee_id == emp.id and not extra.is_sick_reported:
                return None

        candidate = RuleShiftInput(
            id=shift_id,
            employee_id=emp.id,
            starts_at=slot.starts_at,
            ends_at=slot.ends_at,
            break_minutes=slot.break_minutes,
            shift_type_code=slot.shift_type_code,
            local_date=slot.local_date,
            is_sick_reported=False,
            open_status="NONE",
        )

        # Shift-type hours & Vareopfyldning keyholder checks
        if check_shift_type_hours(
            shift=candidate,
            opening_hours=self.opening_hours,
            store_timezone=self.store_timezone,
        ):
            return None
        if check_vareopfyldning_keyholder(
            shift=candidate,
            employees=self.rule_employees,
            store_timezone=self.store_timezone,
        ):
            return None

        emp_existing = self.shifts_by_employee.get(emp.id, [])
        emp_all = [*emp_existing, candidate]

        # Conflict check: rejects overlapping shifts, sick leave, and BOTH approved & pending
        # unavailability/vacation wishes (`REGISTRERET`, `GODKENDT`, `AFVENTER`).
        if check_shift_conflicts_for_shift(
            candidate=candidate,
            other_shifts=emp_existing,
            unavailability=self.unavailability,
            employees=self.rule_employees,
            store_timezone=self.store_timezone,
        ):
            return None

        # 11-hour daily rest check
        if check_rest_11h_for_shift(
            candidate=candidate,
            other_shifts=emp_existing,
            employees=self.rule_employees,
            store_timezone=self.store_timezone,
        ):
            return None

        # Weekly day-off check (max 6 consecutive working days)
        if check_weekly_day_off_for_shift(
            candidate=candidate,
            all_employee_shifts=emp_all,
            employees=self.rule_employees,
            store_timezone=self.store_timezone,
        ):
            return None

        # Rolling 17-week 48-hour average check
        if check_max_48h_avg_for_shift(
            candidate=candidate,
            all_employee_shifts=emp_all,
            employees=self.rule_employees,
            closed_time_entries=self.closed_time_entries,
            unavailability=self.unavailability,
            store_timezone=self.store_timezone,
        ):
            return None

        # Nyansat supervision check (if employee is NYANSAT-only, must be 100% overlapped)
        if requires_nyansat_supervision(emp.competencies):
            day_pool = [
                *self.schedule_shifts_by_date.get(slot.local_date, ()),
                *extra_day_shifts,
                candidate,
            ]
            if check_nyansat_supervision_for_date(
                local_date=slot.local_date,
                shifts=day_pool,
                employees=self.rule_employees,
                store_timezone=self.store_timezone,
            ):
                return None

        return candidate

    def score_candidate(
        self,
        emp: EmployeeRecord,
        slot: _SlotSpec,
    ) -> tuple[int, int, int, float, str, str]:
        """Return deterministic priority tuple (lower is better) for `emp` on `slot`."""
        role_tier = 0 if emp.role == STAFF_ROLE else 1

        is_full_time = emp.contract_weekly_hours >= FULL_TIME_WEEKLY_HOURS_THRESHOLD
        is_weekend = slot.local_date.weekday() >= 5
        sat = _weekend_saturday(slot.local_date)
        emp_weekends = self.worked_weekends.get(emp.id, set())

        # Keep full-time 37h staff on at most approx. every 3rd weekend (never consecutive
        # or every 2nd weekend unless literally no other legal employee is available).
        weekend_guard_tier = 0
        if is_weekend and is_full_time and sat is not None:
            has_nearby_other_weekend = any(
                w != sat and abs((w - sat).days) <= 14 for w in emp_weekends
            )
            if has_nearby_other_weekend:
                weekend_guard_tier = 2

        run_len = _consecutive_run_length_with_day(
            self.work_dates.get(emp.id, set()), slot.local_date
        )
        consecutive_tier = 0 if run_len <= 5 else 1

        shift_net_hours = float(
            net_hours_fraction(slot.starts_at, slot.ends_at, slot.break_minutes, self.tz)
        )
        contract = max(float(emp.contract_weekly_hours), 1.0)
        wk = _iso_week_key(slot.local_date)
        current_week_hours = self.weekly_net_hours.get((emp.id, wk), 0.0)
        week_hours_after = current_week_hours + shift_net_hours
        week_ratio = week_hours_after / contract
        overtime_penalty = max(0.0, week_hours_after - contract) * 8.0

        total_hours_after = self.schedule_net_hours.get(emp.id, 0.0) + shift_net_hours
        total_ratio = total_hours_after / (contract * self.schedule_weeks)

        shift_fit_penalty = 0.0
        if not is_weekend:
            if slot.prefer_full_time:
                shift_fit_penalty += 0.0 if is_full_time else 1.5
            else:
                shift_fit_penalty += 2.0 if is_full_time else 0.0
            if not slot.requires_keyholder and is_keyholder(emp.competencies):
                shift_fit_penalty += 0.8
        else:
            if is_full_time:
                shift_fit_penalty += 1.8 + 0.6 * len(emp_weekends)
            else:
                if sat is not None:
                    prev_1 = sat - timedelta(days=7)
                    prev_2 = sat - timedelta(days=14)
                    if prev_1 in emp_weekends and prev_2 in emp_weekends:
                        shift_fit_penalty += 2.2
                    if sat in emp_weekends:
                        shift_fit_penalty += 1.2
            if not slot.requires_keyholder and is_keyholder(emp.competencies):
                shift_fit_penalty += 0.8

        composite = round(
            week_ratio * 2.5 + total_ratio * 1.5 + overtime_penalty + shift_fit_penalty,
            6,
        )
        return (
            role_tier,
            weekend_guard_tier,
            consecutive_tier,
            composite,
            emp.full_name.casefold(),
            str(emp.id),
        )

    def choose_best_employee(
        self,
        slot: _SlotSpec,
        *,
        extra_day_shifts: Sequence[RuleShiftInput] = (),
        shift_id: UUID | None = None,
    ) -> tuple[EmployeeRecord, RuleShiftInput] | None:
        """Select the highest-priority legally compliant employee for `slot`, or None."""
        scored: list[
            tuple[tuple[int, int, int, float, str, str], EmployeeRecord, RuleShiftInput]
        ] = []
        for emp in self.active_employees:
            cand = self.is_candidate_compliant(
                emp,
                slot,
                extra_day_shifts=extra_day_shifts,
                shift_id=shift_id,
            )
            if cand is not None:
                scored.append((self.score_candidate(emp, slot), emp, cand))

        if not scored:
            return None
        scored.sort(key=lambda item: item[0])
        _, chosen_emp, chosen_shift = scored[0]
        return chosen_emp, chosen_shift


class AutoScheduleService:
    """Deterministic draft auto-scheduler (`FR-033`, `POST /schedules/{id}/auto-fill`)."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        schedule_service: ScheduleService,
        store_timezone: str = "Europe/Copenhagen",
    ) -> None:
        self._uow_factory = uow_factory
        self._schedule_service = schedule_service
        self._store_timezone = store_timezone
        self._tz = ZoneInfo(store_timezone)

    def _require_manager(self, caller: AuthenticatedUser) -> None:
        if caller.role != MANAGER_ROLE:
            raise ForbiddenError()

    def _plan_slots_in_memory(
        self,
        state: _SolverState,
        slots: Sequence[_SlotSpec],
    ) -> list[_PlannedAssignment]:
        """Attempt to assign every slot in `slots` sequentially without mutating `state`."""
        planned: list[_PlannedAssignment] = []
        extra_shifts: list[RuleShiftInput] = []
        for slot in slots:
            choice = state.choose_best_employee(slot, extra_day_shifts=extra_shifts)
            if choice is None:
                break
            emp, rule_shift = choice
            planned.append(
                _PlannedAssignment(slot=slot, employee_id=emp.id, rule_shift=rule_shift)
            )
            extra_shifts.append(rule_shift)
        return planned

    def _plan_empty_open_day(
        self,
        state: _SolverState,
        *,
        day: date,
        opens_at: time,
        closes_at: time,
    ) -> tuple[list[_PlannedAssignment], list[str]]:
        """Plan all shifts for an uncovered open day (4-shift preferred on long days)."""
        open_dt = datetime.combine(day, opens_at, tzinfo=self._tz)
        close_dt = datetime.combine(day, closes_at, tzinfo=self._tz)
        open_minutes = int((close_dt - open_dt).total_seconds() // 60)

        two_plan = _build_two_shift_plan(
            day=day,
            opens_at=opens_at,
            closes_at=closes_at,
            tz=self._tz,
        )

        if open_minutes > LONG_DAY_OPEN_MINUTES_THRESHOLD:
            four_plan = _build_four_shift_plan(
                day=day,
                opens_at=opens_at,
                closes_at=closes_at,
                tz=self._tz,
            )
            four_assigned = self._plan_slots_in_memory(state, four_plan)
            if len(four_assigned) == len(four_plan):
                return four_assigned, []

            two_assigned = self._plan_slots_in_memory(state, two_plan)
            if len(two_assigned) == len(two_plan):
                return two_assigned, []

            best_partial = (
                four_assigned if len(four_assigned) > len(two_assigned) else two_assigned
            )
            return best_partial, [
                f"Kunne ikke fulddække d. {_fmt_date_da(day)} ({opens_at.strftime('%H:%M')}–"
                f"{closes_at.strftime('%H:%M')}) med mindst 2 lovlige medarbejdere og nøglebærer."
            ]

        two_assigned = self._plan_slots_in_memory(state, two_plan)
        if len(two_assigned) == len(two_plan):
            return two_assigned, []

        return two_assigned, [
            f"Kunne ikke fulddække d. {_fmt_date_da(day)} ({opens_at.strftime('%H:%M')}–"
            f"{closes_at.strftime('%H:%M')}) med mindst 2 lovlige medarbejdere og nøglebærer."
        ]

    def _plan_partial_open_day(
        self,
        state: _SolverState,
        *,
        day: date,
        opens_at: time,
        closes_at: time,
    ) -> tuple[list[_PlannedAssignment], list[str]]:
        """Fill remaining keyholder, supervision, and min-2 staffing gaps on a partial day."""
        open_dt = datetime.combine(day, opens_at, tzinfo=self._tz)
        close_dt = datetime.combine(day, closes_at, tzinfo=self._tz)
        day_min = datetime.combine(day, time(0, 0), tzinfo=self._tz)
        day_max = datetime.combine(day, time(23, 55), tzinfo=self._tz)
        s_open = max(day_min, open_dt - timedelta(minutes=SHIFT_PREP_BUFFER_MINUTES))
        e_close = min(day_max, close_dt + timedelta(minutes=SHIFT_PREP_BUFFER_MINUTES))
        open_minutes = int((close_dt - open_dt).total_seconds() // 60)

        planned: list[_PlannedAssignment] = []
        issues: list[str] = []

        def _current_day_shifts() -> list[RuleShiftInput]:
            return [*state.schedule_shifts_by_date.get(day, ()), *(p.rule_shift for p in planned)]

        def _try_add(slot: _SlotSpec) -> bool:
            choice = state.choose_best_employee(
                slot,
                extra_day_shifts=[p.rule_shift for p in planned],
            )
            if choice is None:
                return False
            emp, rule_shift = choice
            planned.append(
                _PlannedAssignment(slot=slot, employee_id=emp.id, rule_shift=rule_shift)
            )
            return True

        # 1. Cover missing opening / closing keyholder windows
        kh_warnings = check_day_keyholder_coverage(
            local_date=day,
            shifts=_current_day_shifts(),
            employees=state.rule_employees,
            opening_hours=state.opening_hours,
            day_severity="BLOCKING",
            store_timezone=self._store_timezone,
        )
        missing_open_kh = any("ved åbning" in w.message_da for w in kh_warnings)
        missing_close_kh = any("ved lukning" in w.message_da for w in kh_warnings)

        if missing_open_kh and missing_close_kh and open_minutes <= LONG_DAY_OPEN_MINUTES_THRESHOLD:
            s_utc, e_utc = s_open.astimezone(UTC), e_close.astimezone(UTC)
            slot = _SlotSpec(
                local_date=day,
                shift_type_code="AABNEVAGT",
                starts_at=s_utc,
                ends_at=e_utc,
                break_minutes=_default_break_minutes(s_utc, e_utc, self._tz),
                requires_keyholder=True,
                requires_supervisor=True,
                prefer_full_time=False,
            )
            if not _try_add(slot):
                issues.append(
                    f"Ingen tilgængelig Åbne-/lukkeansvarlig til åbning og lukning "
                    f"d. {_fmt_date_da(day)}."
                )
        else:
            if missing_open_kh:
                end_local = (
                    min(e_close, s_open + timedelta(hours=8))
                    if open_minutes > LONG_DAY_OPEN_MINUTES_THRESHOLD
                    else e_close
                )
                s_utc, e_utc = s_open.astimezone(UTC), end_local.astimezone(UTC)
                slot = _SlotSpec(
                    local_date=day,
                    shift_type_code="AABNEVAGT",
                    starts_at=s_utc,
                    ends_at=e_utc,
                    break_minutes=_default_break_minutes(s_utc, e_utc, self._tz),
                    requires_keyholder=True,
                    requires_supervisor=True,
                    prefer_full_time=open_minutes > LONG_DAY_OPEN_MINUTES_THRESHOLD,
                )
                if not _try_add(slot):
                    issues.append(
                        f"Ingen tilgængelig Åbne-/lukkeansvarlig til åbning d. {_fmt_date_da(day)}."
                    )

            if missing_close_kh:
                start_local = (
                    max(s_open, e_close - timedelta(minutes=465))
                    if open_minutes > LONG_DAY_OPEN_MINUTES_THRESHOLD
                    else s_open
                )
                s_utc, e_utc = start_local.astimezone(UTC), e_close.astimezone(UTC)
                slot = _SlotSpec(
                    local_date=day,
                    shift_type_code="LUKKEVAGT",
                    starts_at=s_utc,
                    ends_at=e_utc,
                    break_minutes=_default_break_minutes(s_utc, e_utc, self._tz),
                    requires_keyholder=True,
                    requires_supervisor=True,
                    prefer_full_time=open_minutes > LONG_DAY_OPEN_MINUTES_THRESHOLD,
                )
                if not _try_add(slot):
                    issues.append(
                        f"Ingen tilgængelig Åbne-/lukkeansvarlig til lukning "
                        f"d. {_fmt_date_da(day)}."
                    )

        # 2. Cover any remaining Nyansat supervision gap on existing shifts
        ny_warnings = check_nyansat_supervision_for_date(
            local_date=day,
            shifts=_current_day_shifts(),
            employees=state.rule_employees,
            store_timezone=self._store_timezone,
        )
        if ny_warnings:
            ny_shifts = [
                s
                for s in _current_day_shifts()
                if s.employee_id is not None
                and not s.is_sick_reported
                and (emp := state.rule_employees.get(s.employee_id)) is not None
                and requires_nyansat_supervision(emp.competencies)
            ]
            if ny_shifts:
                cov_start = min(s.starts_at for s in ny_shifts).astimezone(self._tz)
                cov_end = max(s.ends_at for s in ny_shifts).astimezone(self._tz)
                code = (
                    "AABNEVAGT"
                    if cov_start <= open_dt
                    else ("LUKKEVAGT" if cov_end >= close_dt else "MELLEMVAGT")
                )
                s_utc, e_utc = cov_start.astimezone(UTC), cov_end.astimezone(UTC)
                slot = _SlotSpec(
                    local_date=day,
                    shift_type_code=code,
                    starts_at=s_utc,
                    ends_at=e_utc,
                    break_minutes=_default_break_minutes(s_utc, e_utc, self._tz),
                    requires_keyholder=False,
                    requires_supervisor=True,
                    prefer_full_time=False,
                )
                if not _try_add(slot):
                    issues.append(
                        f"Ingen tilgængelig Erfaren eller Åbne-/lukkeansvarlig til at dække "
                        f"Nyansat d. {_fmt_date_da(day)}."
                    )

        # 3. Fill any remaining MIN_STAFFING_2 understaffed intervals
        for _ in range(MAX_PARTIAL_DAY_ADDED_SHIFTS):
            understaffed = _understaffed_segments_for_date(
                day=day,
                opens_at=opens_at,
                closes_at=closes_at,
                shifts=_current_day_shifts(),
                tz=self._tz,
            )
            if not understaffed:
                break

            seg_start, seg_end = understaffed[0]
            # If the full day (or most of it) is understaffed and <= 7h, cover full day cleanly;
            # on long days expand short boundary gaps into natural retail shifts.
            if seg_start <= open_dt and seg_end >= close_dt:
                shift_start, shift_end = s_open, e_close
                code = "LUKKEVAGT" if not missing_open_kh else "AABNEVAGT"
            elif seg_start <= open_dt:
                shift_start = s_open
                min_end = min(e_close, max(seg_end, open_dt + timedelta(hours=5)))
                shift_end = min(e_close, min_end)
                code = "AABNEVAGT"
            elif seg_end >= close_dt:
                shift_end = e_close
                max_start = max(s_open, min(seg_start, close_dt - timedelta(hours=4)))
                shift_start = max(s_open, max_start)
                code = "LUKKEVAGT"
            else:
                shift_start = seg_start
                shift_end = min(e_close, max(seg_end, seg_start + timedelta(hours=4)))
                code = "MELLEMVAGT"

            # Make sure shift satisfies AABNEVAGT / LUKKEVAGT boundaries cleanly
            if code == "AABNEVAGT" and shift_start > open_dt:
                shift_start = s_open
            if code == "LUKKEVAGT" and shift_end < close_dt:
                shift_end = e_close

            s_utc, e_utc = shift_start.astimezone(UTC), shift_end.astimezone(UTC)
            slot = _SlotSpec(
                local_date=day,
                shift_type_code=code,
                starts_at=s_utc,
                ends_at=e_utc,
                break_minutes=_default_break_minutes(s_utc, e_utc, self._tz),
                requires_keyholder=False,
                requires_supervisor=False,
                prefer_full_time=False,
            )
            if not _try_add(slot):
                issues.append(
                    f"Kunne ikke finde en 2. lovlig medarbejder d. {_fmt_date_da(day)} "
                    f"({seg_start.strftime('%H:%M')}–{seg_end.strftime('%H:%M')})."
                )
                break

        return planned, issues

    def _build_summary_da(
        self,
        *,
        created_count: int,
        reassigned_count: int,
        unresolved_issues_da: Sequence[str],
    ) -> str:
        def _fmt_counts() -> str:
            parts: list[str] = []
            if created_count > 0:
                vagt_word = "ny vagt" if created_count == 1 else "nye vagter"
                parts.append(f"{created_count} {vagt_word} oprettet")
            if reassigned_count > 0:
                utildelt_word = "utildelt vagt" if reassigned_count == 1 else "utildelte vagter"
                parts.append(f"{reassigned_count} {utildelt_word} besat")
            if not parts:
                return "ingen nye vagter oprettet"
            return " og ".join(parts)

        if not unresolved_issues_da:
            if created_count == 0 and reassigned_count == 0:
                return (
                    "Vagtplankladden var allerede fuldt dækket og overholdt alle regler – "
                    "ingen nye vagter blev oprettet."
                )
            return (
                f"Auto-udfyldning fuldført: {_fmt_counts()}. "
                "Alle bemandings-, kompetence- og arbejdstidsregler er overholdt."
            )

        issue_count = len(unresolved_issues_da)
        punkt_word = "uafklaret punkt" if issue_count == 1 else "uafklarede punkter"
        return (
            f"Auto-udfyldning fuldført med {issue_count} {punkt_word}: "
            f"{_fmt_counts()}. Gennemgå punkterne nedenfor før udgivelse."
        )

    def auto_fill_draft(
        self,
        caller: AuthenticatedUser,
        schedule_id: UUID,
        *,
        strategy: str = STRATEGY_FILL_GAPS,
    ) -> ScheduleAutoFillResultData:
        """Deterministically generate or fill compliant shifts on a `KLADDE` schedule."""
        self._require_manager(caller)

        cleaned_strategy = strategy.strip().upper()
        if cleaned_strategy not in VALID_STRATEGIES:
            raise ValidationError(
                "Strategi skal være enten 'FILL_GAPS' eller 'REPLACE_DRAFT'."
            )

        created_count = 0
        reassigned_count = 0
        unresolved_issues: list[str] = []

        try:
            with self._uow_factory() as uow:
                schedule = uow.schedules.get_schedule(schedule_id)
                if schedule is None:
                    raise NotFoundError("Vagtplanen blev ikke fundet.")
                if schedule.status != "KLADDE":
                    raise ConflictError(
                        "Auto-udfyldning kan kun køres på en vagtplan i kladde (KLADDE).",
                        code="SCHEDULE_NOT_DRAFT",
                    )

                if cleaned_strategy == STRATEGY_REPLACE_DRAFT:
                    uow.schedules.delete_shifts_in_date_range(
                        schedule.id,
                        start_date=schedule.start_date,
                        end_date=schedule.end_date,
                    )

                employees_list = uow.employees.list_all_with_competencies()
                employees_by_id = {emp.id: emp for emp in employees_list}
                active_employees = [
                    emp
                    for emp in employees_list
                    if emp.is_active and emp.role != MANAGER_ROLE
                ]

                shift_types_list = uow.store_settings.list_shift_types()
                shift_types_by_id = {st.id: st for st in shift_types_list}
                shift_types_by_code: dict[str, ShiftTypeRecord] = {
                    st.code.upper(): st for st in shift_types_list
                }
                if not shift_types_by_code:
                    raise ValidationError("Ingen vagttyper er konfigureret i butikken.")

                opening_hours = [
                    _to_opening_hour(item) for item in uow.store_settings.get_opening_hours()
                ]
                opening_hours_by_weekday = {item.weekday: item for item in opening_hours}

                win_start = datetime.combine(
                    schedule.start_date - timedelta(days=ROLLING_COMPLIANCE_WINDOW_DAYS),
                    time.min,
                    tzinfo=self._tz,
                ).astimezone(UTC)
                win_end = datetime.combine(
                    schedule.end_date + timedelta(days=ROLLING_COMPLIANCE_WINDOW_DAYS + 1),
                    time.min,
                    tzinfo=self._tz,
                ).astimezone(UTC)

                current_schedule_shifts = uow.schedules.list_shifts_for_schedule(schedule.id)
                surrounding_records = uow.schedules.list_shifts_in_window(win_start, win_end)
                closed_te_records = uow.schedules.list_closed_time_entries_in_window(
                    win_start, win_end
                )
                unavail_records = uow.planning.list_unavailability()

                rule_employees = {
                    emp_id: _to_rule_employee(emp) for emp_id, emp in employees_by_id.items()
                }
                rule_unavail = [_to_rule_unavailability(u) for u in unavail_records]
                rule_time_entries = _to_rule_time_entries(closed_te_records)

                # Merge current schedule shifts with surrounding shifts deduplicated by id
                existing_schedule_rule_shifts = [
                    _to_rule_shift(s, shift_types_by_id) for s in current_schedule_shifts
                ]
                merged_records_by_id: dict[UUID, ShiftRecord] = {
                    s.id: s for s in surrounding_records
                }
                for s in current_schedule_shifts:
                    merged_records_by_id[s.id] = s
                existing_rule_shifts = [
                    _to_rule_shift(s, shift_types_by_id)
                    for s in sorted(
                        merged_records_by_id.values(),
                        key=lambda rec: (rec.starts_at, str(rec.id)),
                    )
                ]

                state = _SolverState(
                    active_employees=active_employees,
                    rule_employees=rule_employees,
                    opening_hours=opening_hours,
                    unavailability=rule_unavail,
                    closed_time_entries=rule_time_entries,
                    existing_schedule_shifts=existing_schedule_rule_shifts,
                    existing_all_shifts=existing_rule_shifts,
                    schedule_start=schedule.start_date,
                    schedule_end=schedule.end_date,
                    store_timezone=self._store_timezone,
                )

                # Step 1 (FILL_GAPS): Assign any existing unassigned non-sick draft shifts
                if cleaned_strategy == STRATEGY_FILL_GAPS:
                    unassigned_shifts = sorted(
                        (
                            s
                            for s in current_schedule_shifts
                            if s.employee_id is None and not s.is_sick_reported
                        ),
                        key=lambda s: (s.local_date, s.starts_at, str(s.id)),
                    )
                    for shift in unassigned_shifts:
                        st = shift_types_by_id.get(shift.shift_type_id)
                        st_code = st.code.upper() if st is not None else "AABNEVAGT"
                        effective = get_effective_store_hours(
                            shift.local_date, opening_hours_by_weekday
                        )
                        req_kh = st_code == "VAREOPFYLDNING"
                        if not req_kh and effective is not None:
                            opens_at, closes_at = effective
                            open_dt = datetime.combine(
                                shift.local_date, opens_at, tzinfo=self._tz
                            ).astimezone(UTC)
                            close_dt = datetime.combine(
                                shift.local_date, closes_at, tzinfo=self._tz
                            ).astimezone(UTC)
                            open_win_end = min(
                                open_dt + timedelta(minutes=KEYHOLDER_WINDOW_MINUTES), close_dt
                            )
                            close_win_start = max(
                                close_dt - timedelta(minutes=KEYHOLDER_WINDOW_MINUTES), open_dt
                            )
                            kh_warns = check_day_keyholder_coverage(
                                local_date=shift.local_date,
                                shifts=state.schedule_shifts_by_date.get(shift.local_date, ()),
                                employees=rule_employees,
                                opening_hours=opening_hours,
                                day_severity="BLOCKING",
                                store_timezone=self._store_timezone,
                            )
                            needs_open = any("ved åbning" in w.message_da for w in kh_warns)
                            needs_close = any("ved lukning" in w.message_da for w in kh_warns)
                            overlaps_open = (
                                shift.starts_at < open_win_end and shift.ends_at > open_dt
                            )
                            overlaps_close = (
                                shift.starts_at < close_dt and shift.ends_at > close_win_start
                            )
                            if (needs_open and overlaps_open) or (needs_close and overlaps_close):
                                req_kh = True

                        slot = _SlotSpec(
                            local_date=shift.local_date,
                            shift_type_code=st_code,
                            starts_at=shift.starts_at,
                            ends_at=shift.ends_at,
                            break_minutes=shift.break_minutes,
                            requires_keyholder=req_kh,
                            requires_supervisor=req_kh,
                            prefer_full_time=elapsed_seconds(
                                shift.starts_at, shift.ends_at, self._tz
                            )
                            >= 7 * 3600,
                        )
                        choice = state.choose_best_employee(slot, shift_id=shift.id)
                        if choice is None:
                            s_str = shift.starts_at.astimezone(self._tz).strftime("%H:%M")
                            e_str = shift.ends_at.astimezone(self._tz).strftime("%H:%M")
                            unresolved_issues.append(
                                f"Kunne ikke besætte den utildelte vagt d. "
                                f"{_fmt_date_da(shift.local_date)} ({s_str}–{e_str}) "
                                "uden regelbrud."
                            )
                            continue

                        chosen_emp, assigned_rule_shift = choice
                        uow.schedules.update_shift(
                            shift.id,
                            employee_id=chosen_emp.id,
                            increment_version=True,
                        )
                        state.replace_unassigned_shift(
                            _to_rule_shift(shift, shift_types_by_id),
                            assigned_rule_shift,
                        )
                        reassigned_count += 1

                # Step 2: Generate/fill shifts across every open day in [start_date, end_date]
                ordered_days = _order_dates_weekends_first_per_week(
                    schedule.start_date, schedule.end_date
                )
                fallback_shift_type = (
                    shift_types_by_code.get("MELLEMVAGT")
                    or shift_types_by_code.get("AABNEVAGT")
                    or next(iter(shift_types_by_code.values()))
                )

                for day in ordered_days:
                    effective = get_effective_store_hours(day, opening_hours_by_weekday)
                    if effective is None:
                        continue
                    opens_at, closes_at = effective
                    if closes_at <= opens_at:
                        continue

                    day_existing = [
                        s
                        for s in state.schedule_shifts_by_date.get(day, ())
                        if s.employee_id is not None and not s.is_sick_reported
                    ]

                    if not day_existing:
                        planned_day, day_issues = self._plan_empty_open_day(
                            state,
                            day=day,
                            opens_at=opens_at,
                            closes_at=closes_at,
                        )
                    else:
                        # Check if day is already completely covered & compliant
                        day_kh = check_day_keyholder_coverage(
                            local_date=day,
                            shifts=day_existing,
                            employees=rule_employees,
                            opening_hours=opening_hours,
                            day_severity="BLOCKING",
                            store_timezone=self._store_timezone,
                        )
                        day_min2 = check_min_staffing_2_for_date(
                            local_date=day,
                            shifts=day_existing,
                            opening_hours=opening_hours,
                            day_severity="BLOCKING",
                            store_timezone=self._store_timezone,
                        )
                        day_ny = check_nyansat_supervision_for_date(
                            local_date=day,
                            shifts=day_existing,
                            employees=rule_employees,
                            store_timezone=self._store_timezone,
                        )
                        if not day_kh and not day_min2 and not day_ny:
                            continue

                        planned_day, day_issues = self._plan_partial_open_day(
                            state,
                            day=day,
                            opens_at=opens_at,
                            closes_at=closes_at,
                        )

                    for assignment in planned_day:
                        st_rec = shift_types_by_code.get(
                            assignment.slot.shift_type_code, fallback_shift_type
                        )
                        created_rec = uow.schedules.create_shift(
                            schedule_id=schedule.id,
                            shift_type_id=st_rec.id,
                            employee_id=assignment.employee_id,
                            local_date=assignment.slot.local_date,
                            starts_at=assignment.slot.starts_at,
                            ends_at=assignment.slot.ends_at,
                            break_minutes=assignment.slot.break_minutes,
                            open_status="NONE",
                            is_sick_reported=False,
                            notes=assignment.slot.notes,
                        )
                        state.add_shift(_to_rule_shift(created_rec, shift_types_by_id))
                        created_count += 1

                    unresolved_issues.extend(day_issues)

                # Step 3: Authoritative final compliance verification via compliance engine
                final_shifts = uow.schedules.list_shifts_for_schedule(schedule.id)
                warnings, coverage_gaps = self._schedule_service.evaluate_draft_in_uow(
                    uow,
                    schedule=schedule,
                    shifts=final_shifts,
                    shift_types=shift_types_by_id,
                    employees=employees_by_id,
                )

                for warn in warnings:
                    if warn.severity == "BLOCKING":
                        unresolved_issues.append(warn.message_da)
                for gap in coverage_gaps:
                    unresolved_issues.append(
                        f"D. {_fmt_date_da(gap.local_date)}: {gap.reason_da}"
                    )
        except BodyShiftError:
            raise
        except ForeignKeyViolationError as exc:
            raise ConflictError(
                "Kan ikke rydde vagter i kladden, fordi en eller flere vagter er knyttet til "
                "tidsregistreringer eller sygemeldinger.",
                code="SHIFT_IN_USE",
            ) from exc
        except (CheckViolationError, ValueError) as exc:
            raise ValidationError("Ugyldige parametre til auto-udfyldning af vagtplan.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        # Deduplicate unresolved issues preserving insertion order
        deduped_issues: list[str] = []
        seen_issues: set[str] = set()
        for msg in unresolved_issues:
            cleaned_msg = msg.strip()
            if cleaned_msg and cleaned_msg not in seen_issues:
                seen_issues.add(cleaned_msg)
                deduped_issues.append(cleaned_msg)

        schedule_detail = self._schedule_service.get_schedule_detail(caller, schedule_id)
        summary_da = self._build_summary_da(
            created_count=created_count,
            reassigned_count=reassigned_count,
            unresolved_issues_da=deduped_issues,
        )
        return ScheduleAutoFillResultData(
            schedule=schedule_detail,
            created_shifts_count=created_count,
            reassigned_shifts_count=reassigned_count,
            unresolved_issues_da=tuple(deduped_issues),
            summary_da=summary_da,
        )
