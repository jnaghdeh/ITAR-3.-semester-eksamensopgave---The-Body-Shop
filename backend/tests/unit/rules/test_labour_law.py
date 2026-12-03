"""Comprehensive boundary unit tests for statutory Danish labour-law rules (T053, US-05).

Verifies all 5 rules in `bodyshift.business.rules.labour_law` anchored to `Europe/Copenhagen`:
1. `REST_11H`: 10h59m fail vs. 11h00m pass across midnight & CET/CEST DST transitions.
2. `WEEKLY_DAY_OFF`: 6 consecutive days pass vs. 7 consecutive days fail.
3. `MAX_48H_AVG`: 48.00h pass vs. 48.01h fail over rolling 17 weeks (119 days), unpaid breaks
   excluded, closed linked `time_entries` deduplicated against planned `shifts`, unscheduled
   `time_entries` included, new hires (< 17 weeks) fixed `/17` divisor, prorated `GODKENDT`
   vacation credit, `is_sick_reported` scheduled-hours retention, and 23h/25h DST transitions.
4. `MANDATORY_BREAK_6H`: 5h59m/0m pass vs. 6h00m/29m fail vs. 6h00m/30m pass (+ DST elapsed).
5. `SHIFT_CONFLICT`: strictly non-overridable double-booking (`can_override=False`), overridable
   `BLOCKING` unavailability/approved vacation/sick leave, and non-blocking `AFVENTER` vacation.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from bodyshift.business.rules.labour_law import (
    RULE_MANDATORY_BREAK_6H,
    RULE_MAX_48H_AVG,
    RULE_REST_11H,
    RULE_SHIFT_CONFLICT,
    RULE_WEEKLY_DAY_OFF,
    RuleEmployeeInput,
    RuleShiftInput,
    RuleTimeEntryInput,
    RuleUnavailabilityInput,
    check_mandatory_break_6h,
    check_max_48h_avg_for_schedule,
    check_max_48h_avg_for_shift,
    check_rest_11h_for_schedule,
    check_rest_11h_for_shift,
    check_shift_conflicts_for_shift,
    check_weekly_day_off_for_schedule,
    check_weekly_day_off_for_shift,
)

CPH = ZoneInfo("Europe/Copenhagen")


def _dt(day: date, hour: int, minute: int = 0, *, fold: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, fold=fold, tzinfo=CPH).astimezone(
        UTC
    )


def _emp(
    emp_id: UUID | None = None,
    *,
    name: str = "Freja Holm",
    contract_weekly_hours: str = "37.0",
    competencies: tuple[str, ...] = ("ERFAREN",),
) -> RuleEmployeeInput:
    return RuleEmployeeInput(
        id=emp_id or uuid4(),
        full_name=name,
        competencies=competencies,
        contract_weekly_hours=Decimal(contract_weekly_hours),
    )


def _shift(
    emp_id: UUID | None,
    day: date,
    start_hm: tuple[int, int],
    end_hm: tuple[int, int],
    *,
    break_minutes: int = 30,
    end_day_offset: int = 0,
    shift_id: UUID | None = None,
    is_sick_reported: bool = False,
) -> RuleShiftInput:
    end_day = day + timedelta(days=end_day_offset)
    return RuleShiftInput(
        id=shift_id if shift_id is not None else uuid4(),
        employee_id=emp_id,
        starts_at=_dt(day, start_hm[0], start_hm[1]),
        ends_at=_dt(end_day, end_hm[0], end_hm[1]),
        break_minutes=break_minutes,
        local_date=day,
        is_sick_reported=is_sick_reported,
    )


# =============================================================================
# Rule 1: REST_11H (10h59m fail vs. 11h00m pass across midnight & DST)
# =============================================================================


def test_rest_11h_10h59m_fails_and_11h00m_passes_across_midnight() -> None:
    emp = _emp()
    employees = {emp.id: emp}
    friday = date(2026, 5, 15)
    saturday = date(2026, 5, 16)

    prev_shift = _shift(emp.id, friday, (14, 0), (22, 0))

    # 22:00 -> 08:59 = 10h59m (659 min) -> BLOCKING violation
    too_soon = _shift(emp.id, saturday, (8, 59), (15, 0))
    fail_warnings = check_rest_11h_for_shift(
        candidate=too_soon,
        other_shifts=[prev_shift],
        employees=employees,
    )
    assert len(fail_warnings) == 1
    assert fail_warnings[0].rule_code == RULE_REST_11H
    assert fail_warnings[0].severity == "BLOCKING"
    assert fail_warnings[0].can_override is True
    assert fail_warnings[0].employee_id == emp.id
    assert fail_warnings[0].local_date == saturday
    assert "11-timers" in fail_warnings[0].message_da

    # 22:00 -> 09:00 = 11h00m (660 min) -> exact boundary passes
    exact_ok = _shift(emp.id, saturday, (9, 0), (15, 0))
    assert (
        check_rest_11h_for_shift(
            candidate=exact_ok,
            other_shifts=[prev_shift],
            employees=employees,
        )
        == []
    )


def test_rest_11h_checks_following_shift_and_ignores_sick_reported_shifts() -> None:
    emp = _emp()
    employees = {emp.id: emp}
    mon = date(2026, 5, 18)
    tue = date(2026, 5, 19)

    next_morning = _shift(emp.id, tue, (8, 0), (14, 0))
    late_evening = _shift(emp.id, mon, (15, 0), (21, 1))  # 10h59m before 08:00
    warnings = check_rest_11h_for_shift(
        candidate=late_evening,
        other_shifts=[next_morning],
        employees=employees,
    )
    assert len(warnings) == 1
    assert warnings[0].rule_code == RULE_REST_11H
    assert warnings[0].local_date == tue

    # Sick-reported previous shift does not trigger a rest violation
    sick_prev = _shift(emp.id, mon, (15, 0), (22, 0), is_sick_reported=True)
    assert (
        check_rest_11h_for_shift(
            candidate=next_morning,
            other_shifts=[sick_prev],
            employees=employees,
        )
        == []
    )


def test_rest_11h_respects_spring_forward_dst_elapsed_hours() -> None:
    """CET->CEST spring-forward loses 1 wall-clock hour on 2026-03-29 (02:00->03:00)."""
    emp = _emp()
    employees = {emp.id: emp}
    sat = date(2026, 3, 28)
    sun = date(2026, 3, 29)

    # Ends 22:00 CET (21:00 UTC)
    prev_shift = _shift(emp.id, sat, (14, 0), (22, 0))

    # 09:59 CEST (07:59 UTC) = 10h59m physical elapsed (despite 11h59m wall-clock!) -> FAIL
    fail_dst = _shift(emp.id, sun, (9, 59), (15, 0))
    dst_warnings = check_rest_11h_for_shift(
        candidate=fail_dst,
        other_shifts=[prev_shift],
        employees=employees,
    )
    assert len(dst_warnings) == 1
    assert dst_warnings[0].rule_code == RULE_REST_11H

    # 10:00 CEST (08:00 UTC) = 11h00m physical elapsed -> PASS
    pass_dst = _shift(emp.id, sun, (10, 0), (15, 0))
    assert (
        check_rest_11h_for_shift(
            candidate=pass_dst,
            other_shifts=[prev_shift],
            employees=employees,
        )
        == []
    )


def test_rest_11h_for_schedule_detects_cross_schedule_boundary() -> None:
    emp = _emp()
    employees = {emp.id: emp}
    prev_month_last_day = date(2026, 5, 31)
    new_month_first_day = date(2026, 6, 1)

    external_shift = _shift(emp.id, prev_month_last_day, (14, 0), (22, 0))
    schedule_shift = _shift(emp.id, new_month_first_day, (8, 30), (14, 30))

    warnings = check_rest_11h_for_schedule(
        schedule_shifts=[schedule_shift],
        all_shifts=[external_shift, schedule_shift],
        employees=employees,
    )
    assert len(warnings) == 1
    assert warnings[0].rule_code == RULE_REST_11H


def test_rest_11h_allows_same_day_back_to_back_and_split_shifts_while_enforcing_cross_day() -> None:
    """T171: Same-day non-overlapping shifts share one workday; cross-day <11h still blocks."""
    laura = _emp(name="Laura Bjerre")
    employees = {laura.id: laura}
    dec3 = date(2026, 12, 3)
    dec4 = date(2026, 12, 4)
    dec5 = date(2026, 12, 5)

    # 1. Exact user scenario: Laura works 14:30-19:00 and takes 10:00-14:30 on same day (04/12)
    morning_shift = _shift(laura.id, dec4, (10, 0), (14, 30), break_minutes=0)
    afternoon_shift = _shift(laura.id, dec4, (14, 30), (19, 0), break_minutes=0)

    assert (
        check_rest_11h_for_shift(
            candidate=morning_shift,
            other_shifts=[afternoon_shift],
            employees=employees,
        )
        == []
    )
    assert (
        check_rest_11h_for_shift(
            candidate=afternoon_shift,
            other_shifts=[morning_shift],
            employees=employees,
        )
        == []
    )
    assert (
        check_rest_11h_for_schedule(
            schedule_shifts=[morning_shift, afternoon_shift],
            all_shifts=[morning_shift, afternoon_shift],
            employees=employees,
        )
        == []
    )

    # 2. Same-day split shift (09:30-12:30 and 15:00-19:00) also passes REST_11H
    early_split = _shift(laura.id, dec4, (9, 30), (12, 30), break_minutes=0)
    late_split = _shift(laura.id, dec4, (15, 0), (19, 0), break_minutes=0)
    assert (
        check_rest_11h_for_shift(
            candidate=early_split,
            other_shifts=[late_split],
            employees=employees,
        )
        == []
    )
    assert (
        check_rest_11h_for_schedule(
            schedule_shifts=[early_split, late_split],
            all_shifts=[early_split, late_split],
            employees=employees,
        )
        == []
    )

    # 3. Cross-day rest BEFORE (03/12 ending 23:30 -> 04/12 starting 10:00 = 10h30m) STILL FAILS
    late_prev_day = _shift(laura.id, dec3, (15, 0), (23, 30), break_minutes=30)
    prev_day_warn = check_rest_11h_for_shift(
        candidate=morning_shift,
        other_shifts=[late_prev_day, afternoon_shift],
        employees=employees,
    )
    assert len(prev_day_warn) == 1
    assert prev_day_warn[0].rule_code == RULE_REST_11H
    assert prev_day_warn[0].local_date == dec4

    sched_prev_warn = check_rest_11h_for_schedule(
        schedule_shifts=[morning_shift, afternoon_shift],
        all_shifts=[late_prev_day, morning_shift, afternoon_shift],
        employees=employees,
    )
    assert len(sched_prev_warn) == 1
    assert sched_prev_warn[0].rule_code == RULE_REST_11H

    # 4. Cross-day rest AFTER (04/12 ending 21:30 -> 05/12 starting 08:00 = 10h30m) STILL FAILS
    late_dec4 = _shift(laura.id, dec4, (14, 30), (21, 30), break_minutes=30)
    early_dec5 = _shift(laura.id, dec5, (8, 0), (14, 0), break_minutes=30)
    next_day_warn = check_rest_11h_for_shift(
        candidate=late_dec4,
        other_shifts=[morning_shift, early_dec5],
        employees=employees,
    )
    assert len(next_day_warn) == 1
    assert next_day_warn[0].rule_code == RULE_REST_11H
    assert next_day_warn[0].local_date == dec5

    sched_next_warn = check_rest_11h_for_schedule(
        schedule_shifts=[morning_shift, late_dec4, early_dec5],
        all_shifts=[morning_shift, late_dec4, early_dec5],
        employees=employees,
    )
    assert len(sched_next_warn) == 1
    assert sched_next_warn[0].rule_code == RULE_REST_11H

    # 5. Actual same-day overlap (10:00-15:00 vs 14:30-19:00) stays blocked by SHIFT_CONFLICT
    overlapping_morning = _shift(laura.id, dec4, (10, 0), (15, 0), break_minutes=0)
    overlap_warnings = check_shift_conflicts_for_shift(
        candidate=overlapping_morning,
        other_shifts=[afternoon_shift],
        unavailability=[],
        employees=employees,
    )
    assert len(overlap_warnings) == 1
    assert overlap_warnings[0].rule_code == RULE_SHIFT_CONFLICT
    assert overlap_warnings[0].can_override is False


# =============================================================================
# Rule 2: WEEKLY_DAY_OFF (6 consecutive days pass vs. 7 fail)
# =============================================================================


def test_weekly_day_off_6_consecutive_days_pass_and_7th_fails() -> None:
    emp = _emp()
    employees = {emp.id: emp}
    monday = date(2026, 6, 1)

    first_five = [_shift(emp.id, monday + timedelta(days=i), (10, 0), (15, 0)) for i in range(5)]
    sixth_day = _shift(emp.id, monday + timedelta(days=5), (10, 0), (15, 0))
    seventh_day = _shift(emp.id, monday + timedelta(days=6), (10, 0), (15, 0))

    # 6 consecutive working days (Mon-Sat) -> PASS
    assert (
        check_weekly_day_off_for_shift(
            candidate=sixth_day,
            all_employee_shifts=first_five,
            employees=employees,
        )
        == []
    )

    # 7 consecutive working days (Mon-Sun) -> FAIL
    fail_warnings = check_weekly_day_off_for_shift(
        candidate=seventh_day,
        all_employee_shifts=[*first_five, sixth_day],
        employees=employees,
    )
    assert len(fail_warnings) == 1
    assert fail_warnings[0].rule_code == RULE_WEEKLY_DAY_OFF
    assert fail_warnings[0].severity == "BLOCKING"
    assert fail_warnings[0].can_override is True
    assert "7 arbejdsdage i træk" in fail_warnings[0].message_da

    # Day off on day 6 breaks the streak -> 6 days before + 6 days after PASSES
    after_break = [
        _shift(emp.id, monday + timedelta(days=7 + i), (10, 0), (15, 0)) for i in range(6)
    ]
    assert (
        check_weekly_day_off_for_shift(
            candidate=after_break[-1],
            all_employee_shifts=[*first_five, sixth_day, *after_break[:-1]],
            employees=employees,
        )
        == []
    )


def test_weekly_day_off_for_schedule_handles_cross_boundary_and_ignores_sick() -> None:
    emp = _emp()
    employees = {emp.id: emp}
    start = date(2026, 6, 8)
    end = date(2026, 6, 14)

    # 5 days before schedule + 2 days inside schedule = 7 consecutive days -> FAIL
    prior = [_shift(emp.id, start - timedelta(days=5 - i), (10, 0), (14, 0)) for i in range(5)]
    inside = [
        _shift(emp.id, start, (10, 0), (14, 0)),
        _shift(emp.id, start + timedelta(days=1), (10, 0), (14, 0)),
    ]
    warnings = check_weekly_day_off_for_schedule(
        start_date=start,
        end_date=end,
        schedule_shifts=inside,
        all_shifts=[*prior, *inside],
        employees=employees,
    )
    assert len(warnings) == 1
    assert warnings[0].rule_code == RULE_WEEKLY_DAY_OFF

    # If one of those days is sick-reported, streak breaks -> PASS
    sick_inside = [
        _shift(emp.id, start, (10, 0), (14, 0), is_sick_reported=True),
        inside[1],
    ]
    assert (
        check_weekly_day_off_for_schedule(
            start_date=start,
            end_date=end,
            schedule_shifts=sick_inside,
            all_shifts=[*prior, *sick_inside],
            employees=employees,
        )
        == []
    )


# =============================================================================
# Rule 3: MAX_48H_AVG (17-week / 119-day rolling average)
# =============================================================================


def _build_17w_schedule(
    emp_id: UUID,
    start_day: date,
    *,
    weeks: int = 17,
    days_per_week: int = 6,
    gross_hours: int = 8,
    break_minutes: int = 0,
    last_shift_extra_minutes: int = 0,
) -> list[RuleShiftInput]:
    """Build deterministic multi-week shift list with controlled net hours."""
    shifts: list[RuleShiftInput] = []
    for w in range(weeks):
        for d in range(days_per_week):
            day = start_day + timedelta(days=w * 7 + d)
            extra = (
                last_shift_extra_minutes
                if (w == weeks - 1 and d == days_per_week - 1)
                else 0
            )
            end_total_min = 9 * 60 + gross_hours * 60 + extra
            end_h, end_m = divmod(end_total_min, 60)
            shifts.append(
                _shift(
                    emp_id,
                    day,
                    (9, 0),
                    (end_h, end_m),
                    break_minutes=break_minutes,
                )
            )
    return shifts


def test_max_48h_avg_48_00_passes_and_48_01_fails_with_unpaid_breaks_excluded() -> None:
    emp = _emp()
    employees = {emp.id: emp}
    start = date(2026, 1, 5)

    # 17 weeks * 6 days * (8.5h gross - 30m unpaid break = 8.0h net) = 816.00h -> 48.00h/week PASS
    # Note: gross hours = 867h (> 816h), proving unpaid breaks are deducted!
    exact_816_shifts = []
    for w in range(17):
        for d in range(6):
            day = start + timedelta(days=w * 7 + d)
            exact_816_shifts.append(_shift(emp.id, day, (9, 0), (17, 30), break_minutes=30))

    assert (
        check_max_48h_avg_for_shift(
            candidate=exact_816_shifts[-1],
            all_employee_shifts=exact_816_shifts[:-1],
            employees=employees,
        )
        == []
    )

    # Adding 10 minutes on the final shift -> 816h10m / 17 = 48.0098 -> 48,01 h/week FAIL
    over_candidate = _shift(
        emp.id,
        exact_816_shifts[-1].local_date or start,
        (9, 0),
        (17, 40),
        break_minutes=30,
    )
    fail_warnings = check_max_48h_avg_for_shift(
        candidate=over_candidate,
        all_employee_shifts=exact_816_shifts[:-1],
        employees=employees,
    )
    assert len(fail_warnings) == 1
    assert fail_warnings[0].rule_code == RULE_MAX_48H_AVG
    assert fail_warnings[0].severity == "BLOCKING"
    assert fail_warnings[0].can_override is True
    assert "48,01" in fail_warnings[0].message_da


def test_max_48h_avg_deduplicates_closed_linked_time_entries_and_includes_unscheduled() -> None:
    emp = _emp()
    employees = {emp.id: emp}
    start = date(2026, 1, 5)

    # 17 weeks * 6 days * 8h net = 816h planned; replace one 8h planned shift with a 6h linked
    # time entry -> net drops to 814h, so adding 2h extra on final shift stays at exact 816h PASS!
    shifts = _build_17w_schedule(emp.id, start, weeks=17, days_per_week=6, gross_hours=8)
    linked_shift = shifts[0]
    assert linked_shift.id is not None

    shorter_linked_te = RuleTimeEntryInput(
        id=uuid4(),
        employee_id=emp.id,
        shift_id=linked_shift.id,
        clock_in_at=_dt(start, 9, 0),
        clock_out_at=_dt(start, 15, 0),  # 6h instead of planned 8h
        break_minutes=0,
    )
    last_day = shifts[-1].local_date or start
    expanded_final = _shift(emp.id, last_day, (9, 0), (19, 0), break_minutes=0)  # 10h (+2h)

    # Without deduplication, 816 + 6 + 2 = 824h would fail; with replacement it is exact 816h PASS
    assert (
        check_max_48h_avg_for_shift(
            candidate=expanded_final,
            all_employee_shifts=shifts[:-1],
            employees=employees,
            closed_time_entries=[shorter_linked_te],
        )
        == []
    )

    # Adding a 1-hour unscheduled emergency call-in (shift_id=None) pushes total to 817h -> FAIL
    unscheduled_te = RuleTimeEntryInput(
        id=uuid4(),
        employee_id=emp.id,
        shift_id=None,
        clock_in_at=_dt(start + timedelta(days=6), 10, 0),
        clock_out_at=_dt(start + timedelta(days=6), 11, 0),
        break_minutes=0,
    )
    over_warnings = check_max_48h_avg_for_shift(
        candidate=expanded_final,
        all_employee_shifts=shifts[:-1],
        employees=employees,
        closed_time_entries=[shorter_linked_te, unscheduled_te],
    )
    assert len(over_warnings) == 1
    assert over_warnings[0].rule_code == RULE_MAX_48H_AVG


def test_max_48h_avg_new_hire_uses_fixed_17_week_divisor() -> None:
    """New hire with only 2 weeks of heavy 60h/week history: 120h / 17 = 7.06h/week -> PASS."""
    emp = _emp()
    employees = {emp.id: emp}
    start = date(2026, 5, 4)
    two_weeks_heavy = _build_17w_schedule(
        emp.id, start, weeks=2, days_per_week=6, gross_hours=10, break_minutes=0
    )  # 120h total

    assert (
        check_max_48h_avg_for_shift(
            candidate=two_weeks_heavy[-1],
            all_employee_shifts=two_weeks_heavy[:-1],
            employees=employees,
        )
        == []
    )


def test_max_48h_avg_credits_approved_vacation_and_retains_sick_shift_hours() -> None:
    """FR-011.3: GODKENDT vacation credits prorated contract hours; sick shifts keep net hours."""
    emp = _emp(contract_weekly_hours="42.0")  # 6.0h/day prorated vacation credit
    employees = {emp.id: emp}
    start = date(2026, 1, 5)

    # 16 weeks * 48h = 768h (days 0..111), plus 2 days of 10h in week 17 (days 112..113) = 788h
    shifts_16w = _build_17w_schedule(emp.id, start, weeks=16, days_per_week=6, gross_hours=8)
    week17_start = start + timedelta(days=16 * 7)
    week17_shifts = [
        # 20h across 2 days, including 10h sick-reported shift whose scheduled hours MUST stay
        _shift(emp.id, week17_start, (9, 0), (19, 0), break_minutes=0, is_sick_reported=True),
        _shift(emp.id, week17_start + timedelta(days=1), (9, 0), (19, 0), break_minutes=0),
    ]
    # Total without vacation = 788h (<= 816h)
    assert (
        check_max_48h_avg_for_shift(
            candidate=week17_shifts[-1],
            all_employee_shifts=[*shifts_16w, week17_shifts[0]],
            employees=employees,
        )
        == []
    )

    # 5 days of GODKENDT vacation in week 17 (days 114..118, 42h/7 * 5 = 30h credit)
    # -> 788 + 30 = 818h (> 816h) within exact 119-day window [day 0..118] -> FAIL!
    approved_vac = RuleUnavailabilityInput(
        id=uuid4(),
        employee_id=emp.id,
        record_type="FERIEOENSKE",
        starts_at=_dt(week17_start + timedelta(days=2), 0, 0),
        ends_at=_dt(week17_start + timedelta(days=7), 0, 0),  # exclusive midnight = 5 days
        status="GODKENDT",
    )
    vac_warnings = check_max_48h_avg_for_shift(
        candidate=week17_shifts[-1],
        all_employee_shifts=[*shifts_16w, week17_shifts[0]],
        employees=employees,
        unavailability=[approved_vac],
    )
    assert len(vac_warnings) == 1
    assert vac_warnings[0].rule_code == RULE_MAX_48H_AVG

    # Without the 10h sick shift, total would be 778 + 30 = 808h (<= 816h -> PASS),
    # proving sick-reported shifts retained their scheduled hours above.
    assert (
        check_max_48h_avg_for_shift(
            candidate=week17_shifts[-1],
            all_employee_shifts=shifts_16w,
            employees=employees,
            unavailability=[approved_vac],
        )
        == []
    )

    # Pending (AFVENTER) vacation does NOT add credit -> PASS
    pending_vac = RuleUnavailabilityInput(
        id=uuid4(),
        employee_id=emp.id,
        record_type="FERIEOENSKE",
        starts_at=_dt(week17_start + timedelta(days=2), 0, 0),
        ends_at=_dt(week17_start + timedelta(days=7), 0, 0),
        status="AFVENTER",
    )
    assert (
        check_max_48h_avg_for_shift(
            candidate=week17_shifts[-1],
            all_employee_shifts=[*shifts_16w, week17_shifts[0]],
            employees=employees,
            unavailability=[pending_vac],
        )
        == []
    )


def test_max_48h_avg_handles_23h_spring_and_25h_fall_dst_transitions() -> None:
    """Elapsed hours across 23h spring-forward and 25h fall-back nights use exact UTC deltas."""
    emp = _emp()
    employees = {emp.id: emp}

    # Spring-forward: 2026-03-29 (02:00->03:00 skipped). Shift 01:00 CET -> 09:00 CEST = 7h elapsed!
    # Put 16 weeks * 48h = 768h + 5 days * 8h = 808h + 1 DST shift (8h wall-clock = 7h elapsed)
    # = 815h (<= 816h PASS); adding a 9h wall-clock = 8h elapsed -> 816h PASS; 10h wall = 9h -> FAIL
    spring_start = date(2025, 12, 1)  # week 17 starts 2026-03-23, Sunday is 2026-03-29
    base_16w = _build_17w_schedule(emp.id, spring_start, weeks=16, days_per_week=6, gross_hours=8)
    w17_mon = spring_start + timedelta(days=16 * 7)
    w17_five = [
        _shift(emp.id, w17_mon + timedelta(days=i), (9, 0), (17, 0), break_minutes=0)
        for i in range(5)
    ]
    spring_sun = date(2026, 3, 29)
    assert w17_mon + timedelta(days=6) == spring_sun

    # 01:00 CET -> 10:00 CEST = 8h physical elapsed (wall-clock says 9h!) -> 768+40+8 = 816h PASS
    spring_8h_actual = _shift(emp.id, spring_sun, (1, 0), (10, 0), break_minutes=0)
    assert (
        check_max_48h_avg_for_shift(
            candidate=spring_8h_actual,
            all_employee_shifts=[*base_16w, *w17_five],
            employees=employees,
        )
        == []
    )

    # Fall-back: 2026-10-25 (02:00 repeated). Shift 01:00 CEST -> 09:00 CET = 9h physical elapsed!
    fall_start = date(2026, 6, 29)  # week 17 starts 2026-10-19, Sunday is 2026-10-25
    fall_16w = _build_17w_schedule(emp.id, fall_start, weeks=16, days_per_week=6, gross_hours=8)
    fall_w17_mon = fall_start + timedelta(days=16 * 7)
    fall_w17_five = [
        _shift(emp.id, fall_w17_mon + timedelta(days=i), (9, 0), (17, 0), break_minutes=0)
        for i in range(5)
    ]
    fall_sun = date(2026, 10, 25)
    assert fall_w17_mon + timedelta(days=6) == fall_sun

    # 01:00 CEST -> 09:00 CET = 9h physical elapsed (wall-clock says 8h!) -> 768+40+9 = 817h FAIL!
    fall_9h_actual = _shift(emp.id, fall_sun, (1, 0), (9, 0), break_minutes=0)
    fall_warnings = check_max_48h_avg_for_schedule(
        start_date=fall_w17_mon,
        end_date=fall_sun,
        schedule_shifts=[*fall_w17_five, fall_9h_actual],
        all_shifts=[*fall_16w, *fall_w17_five, fall_9h_actual],
        employees=employees,
    )
    assert len(fall_warnings) == 1
    assert fall_warnings[0].rule_code == RULE_MAX_48H_AVG


# =============================================================================
# Rule 4: MANDATORY_BREAK_6H (5h59m/0m pass vs. 6h00m/29m fail vs. 6h00m/30m pass)
# =============================================================================


def test_mandatory_break_6h_exact_boundaries_and_dst() -> None:
    emp_id = uuid4()
    day = date(2026, 6, 10)

    # 5h59m (359 min) with 0m break -> PASS
    assert check_mandatory_break_6h(_shift(emp_id, day, (10, 0), (15, 59), break_minutes=0)) == []

    # 6h00m (360 min) with 29m break -> FAIL
    fail_29 = check_mandatory_break_6h(_shift(emp_id, day, (10, 0), (16, 0), break_minutes=29))
    assert len(fail_29) == 1
    assert fail_29[0].rule_code == RULE_MANDATORY_BREAK_6H
    assert fail_29[0].severity == "BLOCKING"
    assert fail_29[0].can_override is True
    assert "30 minutters" in fail_29[0].message_da

    # 6h00m (360 min) with 30m break -> PASS
    assert check_mandatory_break_6h(_shift(emp_id, day, (10, 0), (16, 0), break_minutes=30)) == []

    # Fall-back DST: 01:00 CEST -> 06:00 CET = 6h00m elapsed -> 0m break MUST FAIL
    fall_sun = date(2026, 10, 25)
    dst_6h_fail = check_mandatory_break_6h(
        _shift(emp_id, fall_sun, (1, 0), (6, 0), break_minutes=0)
    )
    assert len(dst_6h_fail) == 1
    assert dst_6h_fail[0].rule_code == RULE_MANDATORY_BREAK_6H

    # Spring-forward DST: 01:00 CET -> 07:00 CEST = 5h00m elapsed -> 0m break PASSES
    spring_sun = date(2026, 3, 29)
    assert (
        check_mandatory_break_6h(_shift(emp_id, spring_sun, (1, 0), (7, 0), break_minutes=0)) == []
    )


# =============================================================================
# Rule 5: SHIFT_CONFLICT (double-booking non-overridable & absence conflicts)
# =============================================================================


def test_shift_conflict_double_booking_is_strictly_non_overridable() -> None:
    emp = _emp()
    employees = {emp.id: emp}
    day = date(2026, 6, 15)

    existing = _shift(emp.id, day, (10, 0), (15, 0))
    overlapping = _shift(emp.id, day, (14, 0), (18, 0))

    warnings = check_shift_conflicts_for_shift(
        candidate=overlapping,
        other_shifts=[existing],
        unavailability=[],
        employees=employees,
    )
    assert len(warnings) == 1
    assert warnings[0].rule_code == RULE_SHIFT_CONFLICT
    assert warnings[0].severity == "BLOCKING"
    assert warnings[0].can_override is False
    assert "dobbeltbooking" in warnings[0].message_da.lower()

    # Touching boundary (15:00 -> 19:00) is NOT an overlapping double-booking
    touching = _shift(emp.id, day, (15, 0), (19, 0))
    assert (
        check_shift_conflicts_for_shift(
            candidate=touching,
            other_shifts=[existing],
            unavailability=[],
            employees=employees,
        )
        == []
    )


def test_shift_conflict_unavailability_vacation_and_sick_leave_severities() -> None:
    emp = _emp()
    employees = {emp.id: emp}
    day = date(2026, 6, 20)
    candidate = _shift(emp.id, day, (10, 0), (16, 0))

    # 1. Registered unavailability -> BLOCKING, overridable
    unavail = RuleUnavailabilityInput(
        id=uuid4(),
        employee_id=emp.id,
        record_type="UTILGAENGELIGHED",
        starts_at=_dt(day, 8, 0),
        ends_at=_dt(day, 12, 0),
        status="REGISTRERET",
    )
    u_warn = check_shift_conflicts_for_shift(
        candidate=candidate,
        other_shifts=[],
        unavailability=[unavail],
        employees=employees,
    )
    assert len(u_warn) == 1
    assert u_warn[0].rule_code == RULE_SHIFT_CONFLICT
    assert u_warn[0].severity == "BLOCKING"
    assert u_warn[0].can_override is True

    # 2. Approved vacation -> BLOCKING, overridable
    approved_vac = RuleUnavailabilityInput(
        id=uuid4(),
        employee_id=emp.id,
        record_type="FERIEOENSKE",
        starts_at=_dt(day, 0, 0),
        ends_at=_dt(day, 23, 59),
        status="GODKENDT",
    )
    v_block = check_shift_conflicts_for_shift(
        candidate=candidate,
        other_shifts=[],
        unavailability=[approved_vac],
        employees=employees,
    )
    assert len(v_block) == 1
    assert v_block[0].severity == "BLOCKING"
    assert v_block[0].can_override is True

    # 3. Pending vacation wish -> non-blocking advisory WARNING
    pending_vac = RuleUnavailabilityInput(
        id=uuid4(),
        employee_id=emp.id,
        record_type="FERIEOENSKE",
        starts_at=_dt(day, 0, 0),
        ends_at=_dt(day, 23, 59),
        status="AFVENTER",
    )
    v_adv = check_shift_conflicts_for_shift(
        candidate=candidate,
        other_shifts=[],
        unavailability=[pending_vac],
        employees=employees,
    )
    assert len(v_adv) == 1
    assert v_adv[0].severity == "WARNING"
    assert v_adv[0].can_override is True

    # 4. Rejected vacation -> no warning
    rejected_vac = RuleUnavailabilityInput(
        id=uuid4(),
        employee_id=emp.id,
        record_type="FERIEOENSKE",
        starts_at=_dt(day, 0, 0),
        ends_at=_dt(day, 23, 59),
        status="AFVIST",
    )
    assert (
        check_shift_conflicts_for_shift(
            candidate=candidate,
            other_shifts=[],
            unavailability=[rejected_vac],
            employees=employees,
        )
        == []
    )

    # 5. Registered sick shift on same day -> BLOCKING, overridable
    sick_shift = _shift(emp.id, day, (17, 0), (19, 0), is_sick_reported=True)
    s_warn = check_shift_conflicts_for_shift(
        candidate=candidate,
        other_shifts=[sick_shift],
        unavailability=[],
        employees=employees,
    )
    assert len(s_warn) == 1
    assert s_warn[0].rule_code == RULE_SHIFT_CONFLICT
    assert s_warn[0].severity == "BLOCKING"
    assert s_warn[0].can_override is True
    assert "sygemelding" in s_warn[0].message_da.lower()
