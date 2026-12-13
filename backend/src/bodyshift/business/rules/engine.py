"""Authoritative store coverage-gap & 9-rule Danish compliance engine (T040, T049).

Layer 2 (business) ONLY: pure Python, zero FastAPI, Pydantic, or psycopg imports.

Provides:
- `evaluate_coverage_gaps`: FR-010 opening-hour coverage gaps (`ZERO_COVERAGE`,
  `MISSING_KEYHOLDER`, `SICK_UNCOVERED`).
- `evaluate_shift_assignment`: unified 9-rule real-time validation for single-shift
  creation/editing (`KLADDE_SHIFT_SAVE` vs. `PUBLISHED_SHIFT_EDIT` vs. `SWAP_APPROVAL`),
  returning day-level `KEYHOLDER_COVERAGE` as non-blocking `WARNING` during incremental
  `KLADDE` shift saves and `BLOCKING` on published-shift edits and swaps/claims.
- `evaluate_schedule_compliance`: full-schedule 9-rule compliance & coverage-gap audit
  for `POST /schedules/{id}/validate` and `POST /schedules/{id}/publish`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from bodyshift.business.models import ComplianceWarningData, CoverageGap, StoreOpeningHour
from bodyshift.business.rules.competencies import (
    KEYHOLDER_COMPETENCY,
    KEYHOLDER_WINDOW_MINUTES,
    RULE_KEYHOLDER_COVERAGE,
    RULE_MIN_STAFFING_2,
    RULE_NYANSAT_SUPERVISION,
    RULE_SHIFT_TYPE_HOURS,
    check_day_keyholder_coverage,
    check_min_staffing_2_for_date,
    check_nyansat_supervision_for_date,
    check_shift_type_hours,
    check_vareopfyldning_keyholder,
)
from bodyshift.business.rules.danish_holidays import get_effective_store_hours
from bodyshift.business.rules.labour_law import (
    DEFAULT_STORE_TIMEZONE,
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
    resolve_shift_local_date,
)

CONTEXT_KLADDE_SHIFT_SAVE = "KLADDE_SHIFT_SAVE"
CONTEXT_PUBLISHED_SHIFT_EDIT = "PUBLISHED_SHIFT_EDIT"
CONTEXT_SCHEDULE_PUBLISH = "SCHEDULE_PUBLISH"
CONTEXT_SWAP_APPROVAL = "SWAP_APPROVAL"

VALID_EVALUATION_CONTEXTS = frozenset(
    {
        CONTEXT_KLADDE_SHIFT_SAVE,
        CONTEXT_PUBLISHED_SHIFT_EDIT,
        CONTEXT_SCHEDULE_PUBLISH,
        CONTEXT_SWAP_APPROVAL,
    }
)

__all__ = [
    "CONTEXT_KLADDE_SHIFT_SAVE",
    "CONTEXT_PUBLISHED_SHIFT_EDIT",
    "CONTEXT_SCHEDULE_PUBLISH",
    "CONTEXT_SWAP_APPROVAL",
    "DEFAULT_STORE_TIMEZONE",
    "KEYHOLDER_COMPETENCY",
    "KEYHOLDER_WINDOW_MINUTES",
    "RULE_KEYHOLDER_COVERAGE",
    "RULE_MANDATORY_BREAK_6H",
    "RULE_MAX_48H_AVG",
    "RULE_MIN_STAFFING_2",
    "RULE_NYANSAT_SUPERVISION",
    "RULE_REST_11H",
    "RULE_SHIFT_CONFLICT",
    "RULE_SHIFT_TYPE_HOURS",
    "RULE_WEEKLY_DAY_OFF",
    "RuleEmployeeInput",
    "RuleShiftInput",
    "RuleTimeEntryInput",
    "RuleUnavailabilityInput",
    "ShiftCoverageInput",
    "evaluate_coverage_gaps",
    "evaluate_schedule_compliance",
    "evaluate_shift_assignment",
]


@dataclass(frozen=True, slots=True)
class ShiftCoverageInput:
    """Minimal shift data required to evaluate store coverage gaps."""

    local_date: date
    starts_at: datetime
    ends_at: datetime
    employee_id: UUID | None
    is_sick_reported: bool = False
    open_status: str = "NONE"


def _merge_intervals(
    intervals: Sequence[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    if not intervals:
        return []
    ordered = sorted(intervals, key=lambda pair: (pair[0], pair[1]))
    merged: list[tuple[datetime, datetime]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def _subtract_intervals(
    window_start: datetime,
    window_end: datetime,
    covered: Sequence[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    """Return uncovered sub-intervals of `[window_start, window_end)`."""
    if window_end <= window_start:
        return []
    clamped = [
        (max(window_start, s), min(window_end, e))
        for s, e in covered
        if e > window_start and s < window_end
    ]
    merged = _merge_intervals(clamped)
    gaps: list[tuple[datetime, datetime]] = []
    cursor = window_start
    for s, e in merged:
        if s > cursor:
            gaps.append((cursor, s))
        cursor = max(cursor, e)
    if cursor < window_end:
        gaps.append((cursor, window_end))
    return gaps


def _intersect_interval_lists(
    first: Sequence[tuple[datetime, datetime]],
    second: Sequence[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    intersections: list[tuple[datetime, datetime]] = []
    for s1, e1 in first:
        for s2, e2 in second:
            start = max(s1, s2)
            end = min(e1, e2)
            if end > start:
                intersections.append((start, end))
    return _merge_intervals(intersections)


def _fmt_hhmm(dt: datetime, tz: ZoneInfo) -> str:
    return dt.astimezone(tz).strftime("%H:%M")


def evaluate_coverage_gaps(
    *,
    start_date: date,
    end_date: date,
    shifts: Sequence[ShiftCoverageInput],
    employee_competencies: Mapping[UUID, Sequence[str]],
    opening_hours: Sequence[StoreOpeningHour],
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> list[CoverageGap]:
    """Evaluate all three FR-010 staffing-gap categories for every day in `[start_date, end_date]`.

    - Closed weekdays and closed Danish public holidays (when `closed_on_public_holidays=True`)
      emit zero opening-hour gaps.
    - Nytårsaftensdag (31 Dec) uses reduced `10:00-14:00` opening and keyholder windows.
    - Unassigned (`employee_id=None`) and sick-reported (`is_sick_reported=True`) shifts
      do NOT count as active floor coverage.
    """
    tz = ZoneInfo(store_timezone)
    hours_by_weekday = {item.weekday: item for item in opening_hours}
    gaps: list[CoverageGap] = []

    cursor_day = start_date
    while cursor_day <= end_date:
        # 1. Sick-reported uncovered shifts (`SICK_UNCOVERED`)
        for shift in shifts:
            if shift.local_date == cursor_day and (
                shift.is_sick_reported or shift.open_status == "LEDIG_GRUNDET_SYGDOM"
            ):
                s_str = _fmt_hhmm(shift.starts_at, tz)
                e_str = _fmt_hhmm(shift.ends_at, tz)
                gaps.append(
                    CoverageGap(
                        local_date=cursor_day,
                        gap_start=s_str,
                        gap_end=e_str,
                        gap_type="SICK_UNCOVERED",
                        reason_da=f"Sygemeldt – ikke dækket ({s_str}–{e_str})",
                    )
                )

        # 2. Effective store opening hours on `cursor_day`
        effective = get_effective_store_hours(cursor_day, hours_by_weekday)
        if effective is None:
            cursor_day += timedelta(days=1)
            continue

        opens_at, closes_at = effective
        open_dt = datetime.combine(cursor_day, opens_at, tzinfo=tz)
        close_dt = datetime.combine(cursor_day, closes_at, tzinfo=tz)

        active_intervals: list[tuple[datetime, datetime]] = []
        keyholder_intervals: list[tuple[datetime, datetime]] = []

        for shift in shifts:
            if shift.employee_id is None or shift.is_sick_reported:
                continue
            s_local = shift.starts_at.astimezone(tz)
            e_local = shift.ends_at.astimezone(tz)
            if e_local <= open_dt or s_local >= close_dt:
                continue
            clamped = (max(open_dt, s_local), min(close_dt, e_local))
            active_intervals.append(clamped)
            comps = employee_competencies.get(shift.employee_id, ())
            if KEYHOLDER_COMPETENCY in comps:
                keyholder_intervals.append(clamped)

        merged_active = _merge_intervals(active_intervals)
        merged_keyholder = _merge_intervals(keyholder_intervals)

        # 3. Zero-coverage intervals within store opening hours (`ZERO_COVERAGE`)
        for g_start, g_end in _subtract_intervals(open_dt, close_dt, merged_active):
            s_str = _fmt_hhmm(g_start, tz)
            e_str = _fmt_hhmm(g_end, tz)
            gaps.append(
                CoverageGap(
                    local_date=cursor_day,
                    gap_start=s_str,
                    gap_end=e_str,
                    gap_type="ZERO_COVERAGE",
                    reason_da=f"Ikke dækket ({s_str}–{e_str})",
                )
            )

        # 4. Missing keyholder intervals during first/last 30m (`MISSING_KEYHOLDER`)
        # Reported where floor staff is present without an Åbne-/lukkeansvarlig.
        opening_window_end = min(open_dt + timedelta(minutes=KEYHOLDER_WINDOW_MINUTES), close_dt)
        closing_window_start = max(
            close_dt - timedelta(minutes=KEYHOLDER_WINDOW_MINUTES), open_dt
        )

        open_missing = _intersect_interval_lists(
            _subtract_intervals(open_dt, opening_window_end, merged_keyholder),
            merged_active,
        )
        for g_start, g_end in open_missing:
            s_str = _fmt_hhmm(g_start, tz)
            e_str = _fmt_hhmm(g_end, tz)
            gaps.append(
                CoverageGap(
                    local_date=cursor_day,
                    gap_start=s_str,
                    gap_end=e_str,
                    gap_type="MISSING_KEYHOLDER",
                    reason_da=f"Mangler nøglebærer ved åbning ({s_str}–{e_str})",
                )
            )

        close_missing = _intersect_interval_lists(
            _subtract_intervals(closing_window_start, close_dt, merged_keyholder),
            merged_active,
        )
        for g_start, g_end in close_missing:
            s_str = _fmt_hhmm(g_start, tz)
            e_str = _fmt_hhmm(g_end, tz)
            gaps.append(
                CoverageGap(
                    local_date=cursor_day,
                    gap_start=s_str,
                    gap_end=e_str,
                    gap_type="MISSING_KEYHOLDER",
                    reason_da=f"Mangler nøglebærer ved lukning ({s_str}–{e_str})",
                )
            )

        cursor_day += timedelta(days=1)

    return gaps


def _dedupe_and_sort_warnings(
    warnings: Sequence[ComplianceWarningData],
) -> list[ComplianceWarningData]:
    seen: set[tuple[str, str, UUID | None, date | None, str, bool]] = set()
    unique: list[ComplianceWarningData] = []
    for item in warnings:
        key = (
            item.rule_code,
            item.severity,
            item.employee_id,
            item.local_date,
            item.message_da,
            item.can_override,
        )
        if key not in seen:
            seen.add(key)
            unique.append(item)

    unique.sort(
        key=lambda w: (
            0 if w.severity == "BLOCKING" else 1,
            0 if not w.can_override else 1,
            w.local_date or date.min,
            w.rule_code,
            str(w.employee_id) if w.employee_id is not None else "",
            w.message_da,
        )
    )
    return unique


def _merge_shift_sets(
    primary: Sequence[RuleShiftInput],
    secondary: Sequence[RuleShiftInput],
) -> list[RuleShiftInput]:
    """Combine shifts deduplicating by `shift.id` (primary takes precedence)."""
    result: list[RuleShiftInput] = list(primary)
    seen_ids = {s.id for s in primary if s.id is not None}
    for item in secondary:
        if item.id is not None and item.id in seen_ids:
            continue
        if item.id is not None:
            seen_ids.add(item.id)
        result.append(item)
    return result


def evaluate_shift_assignment(
    *,
    candidate: RuleShiftInput,
    existing_shifts: Sequence[RuleShiftInput],
    employees: Mapping[UUID, RuleEmployeeInput],
    opening_hours: Sequence[StoreOpeningHour],
    unavailability: Sequence[RuleUnavailabilityInput] = (),
    closed_time_entries: Sequence[RuleTimeEntryInput] = (),
    context: str = CONTEXT_KLADDE_SHIFT_SAVE,
    previous_local_date: date | None = None,
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> list[ComplianceWarningData]:
    """Evaluate all 9 Danish labour-law, competency, and store rules for a single shift assignment.

    - If `candidate.id` matches a shift in `existing_shifts`, that prior shift is replaced
      by `candidate` before evaluation.
    - When `context == "KLADDE_SHIFT_SAVE"`, day-level opening/closing `KEYHOLDER_COVERAGE`
      is returned as a non-blocking `WARNING` (preventing bootstrap save deadlocks), while
      shift-level `VAREOPFYLDNING` keyholder checks and all other rules remain `BLOCKING`.
    - When `context` is `"PUBLISHED_SHIFT_EDIT"`, `"SCHEDULE_PUBLISH"`, or `"SWAP_APPROVAL"`,
      day-level `KEYHOLDER_COVERAGE` is `BLOCKING`.
    """
    if context not in VALID_EVALUATION_CONTEXTS:
        raise ValueError(f"Unsupported compliance evaluation context: {context!r}")

    tz = ZoneInfo(store_timezone)
    cand_date = resolve_shift_local_date(candidate, tz)

    other_shifts = [
        s for s in existing_shifts if candidate.id is None or s.id != candidate.id
    ]
    effective_shifts = [*other_shifts, candidate]

    warnings: list[ComplianceWarningData] = []

    # 1. MANDATORY_BREAK_6H & SHIFT_TYPE_HOURS (apply even to unassigned shifts)
    warnings.extend(
        check_mandatory_break_6h(candidate, store_timezone=store_timezone)
    )
    warnings.extend(
        check_shift_type_hours(
            shift=candidate,
            opening_hours=opening_hours,
            store_timezone=store_timezone,
        )
    )

    # 2–5 & 6a: Employee-specific labour-law rules + VAREOPFYLDNING keyholder rule
    if candidate.employee_id is not None:
        warnings.extend(
            check_shift_conflicts_for_shift(
                candidate=candidate,
                other_shifts=other_shifts,
                unavailability=unavailability,
                employees=employees,
                store_timezone=store_timezone,
            )
        )
        warnings.extend(
            check_rest_11h_for_shift(
                candidate=candidate,
                other_shifts=other_shifts,
                employees=employees,
                store_timezone=store_timezone,
            )
        )
        warnings.extend(
            check_weekly_day_off_for_shift(
                candidate=candidate,
                all_employee_shifts=effective_shifts,
                employees=employees,
                store_timezone=store_timezone,
            )
        )
        warnings.extend(
            check_max_48h_avg_for_shift(
                candidate=candidate,
                all_employee_shifts=effective_shifts,
                employees=employees,
                closed_time_entries=closed_time_entries,
                unavailability=unavailability,
                store_timezone=store_timezone,
            )
        )
        warnings.extend(
            check_vareopfyldning_keyholder(
                shift=candidate,
                employees=employees,
                store_timezone=store_timezone,
            )
        )

    # 6b & 7: Day-level competency checks on candidate's date (and vacated date if moved)
    affected_dates = [cand_date]
    if previous_local_date is not None and previous_local_date != cand_date:
        affected_dates.append(previous_local_date)

    day_keyholder_severity = (
        "WARNING" if context == CONTEXT_KLADDE_SHIFT_SAVE else "BLOCKING"
    )
    for target_date in affected_dates:
        warnings.extend(
            check_day_keyholder_coverage(
                local_date=target_date,
                shifts=effective_shifts,
                employees=employees,
                opening_hours=opening_hours,
                day_severity=day_keyholder_severity,
                store_timezone=store_timezone,
            )
        )
        warnings.extend(
            check_min_staffing_2_for_date(
                local_date=target_date,
                shifts=effective_shifts,
                opening_hours=opening_hours,
                day_severity=day_keyholder_severity,
                store_timezone=store_timezone,
            )
        )
        warnings.extend(
            check_nyansat_supervision_for_date(
                local_date=target_date,
                shifts=effective_shifts,
                employees=employees,
                store_timezone=store_timezone,
            )
        )

    return _dedupe_and_sort_warnings(warnings)


def evaluate_schedule_compliance(
    *,
    start_date: date,
    end_date: date,
    schedule_shifts: Sequence[RuleShiftInput],
    surrounding_shifts: Sequence[RuleShiftInput] = (),
    employees: Mapping[UUID, RuleEmployeeInput],
    opening_hours: Sequence[StoreOpeningHour],
    unavailability: Sequence[RuleUnavailabilityInput] = (),
    closed_time_entries: Sequence[RuleTimeEntryInput] = (),
    context: str = CONTEXT_SCHEDULE_PUBLISH,
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> tuple[list[ComplianceWarningData], list[CoverageGap]]:
    """Evaluate all 9 compliance rules and FR-010 coverage gaps across a schedule."""
    if context not in VALID_EVALUATION_CONTEXTS:
        raise ValueError(f"Unsupported compliance evaluation context: {context!r}")

    tz = ZoneInfo(store_timezone)
    all_shifts = _merge_shift_sets(schedule_shifts, surrounding_shifts)
    warnings: list[ComplianceWarningData] = []

    # 1. Per-shift checks: MANDATORY_BREAK_6H, SHIFT_CONFLICT, VAREOPFYLDNING
    schedule_id_set = {s.id for s in schedule_shifts if s.id is not None}
    schedule_obj_set = {id(s) for s in schedule_shifts}
    external_shifts = [
        s
        for s in all_shifts
        if (s.id is None or s.id not in schedule_id_set) and id(s) not in schedule_obj_set
    ]
    sick_schedule_shifts = [s for s in schedule_shifts if s.is_sick_reported]

    for idx, shift in enumerate(schedule_shifts):
        if not shift.is_sick_reported:
            warnings.extend(
                check_mandatory_break_6h(shift, store_timezone=store_timezone)
            )
            warnings.extend(
                check_shift_type_hours(
                    shift=shift,
                    opening_hours=opening_hours,
                    store_timezone=store_timezone,
                )
            )
            warnings.extend(
                check_vareopfyldning_keyholder(
                    shift=shift,
                    employees=employees,
                    store_timezone=store_timezone,
                )
            )
            # Only compare against later non-sick schedule shifts so each double-booking pair
            # is reported once, while always including all sick shifts and external shifts.
            later_non_sick = [
                s for s in schedule_shifts[idx + 1 :] if not s.is_sick_reported
            ]
            conflict_pool = [*later_non_sick, *sick_schedule_shifts, *external_shifts]
            warnings.extend(
                check_shift_conflicts_for_shift(
                    candidate=shift,
                    other_shifts=conflict_pool,
                    unavailability=unavailability,
                    employees=employees,
                    store_timezone=store_timezone,
                )
            )

    # 2. Employee-level rolling checks across the schedule + surrounding window
    warnings.extend(
        check_rest_11h_for_schedule(
            schedule_shifts=schedule_shifts,
            all_shifts=all_shifts,
            employees=employees,
            store_timezone=store_timezone,
        )
    )
    warnings.extend(
        check_weekly_day_off_for_schedule(
            start_date=start_date,
            end_date=end_date,
            schedule_shifts=schedule_shifts,
            all_shifts=all_shifts,
            employees=employees,
            store_timezone=store_timezone,
        )
    )
    warnings.extend(
        check_max_48h_avg_for_schedule(
            start_date=start_date,
            end_date=end_date,
            schedule_shifts=schedule_shifts,
            all_shifts=all_shifts,
            employees=employees,
            closed_time_entries=closed_time_entries,
            unavailability=unavailability,
            store_timezone=store_timezone,
        )
    )

    # 3. Day-level store competency checks across every date in [start_date, end_date]
    day_keyholder_severity = (
        "WARNING" if context == CONTEXT_KLADDE_SHIFT_SAVE else "BLOCKING"
    )
    cursor = start_date
    while cursor <= end_date:
        warnings.extend(
            check_day_keyholder_coverage(
                local_date=cursor,
                shifts=schedule_shifts,
                employees=employees,
                opening_hours=opening_hours,
                day_severity=day_keyholder_severity,
                store_timezone=store_timezone,
            )
        )
        warnings.extend(
            check_min_staffing_2_for_date(
                local_date=cursor,
                shifts=schedule_shifts,
                opening_hours=opening_hours,
                day_severity=day_keyholder_severity,
                store_timezone=store_timezone,
            )
        )
        warnings.extend(
            check_nyansat_supervision_for_date(
                local_date=cursor,
                shifts=schedule_shifts,
                employees=employees,
                store_timezone=store_timezone,
            )
        )
        cursor += timedelta(days=1)

    # 4. FR-010 coverage gaps
    coverage_gaps = evaluate_coverage_gaps(
        start_date=start_date,
        end_date=end_date,
        shifts=[
            ShiftCoverageInput(
                local_date=resolve_shift_local_date(s, tz),
                starts_at=s.starts_at,
                ends_at=s.ends_at,
                employee_id=s.employee_id,
                is_sick_reported=s.is_sick_reported,
                open_status=s.open_status,
            )
            for s in schedule_shifts
        ],
        employee_competencies={
            emp_id: emp.competencies for emp_id, emp in employees.items()
        },
        opening_hours=opening_hours,
        store_timezone=store_timezone,
    )

    return _dedupe_and_sort_warnings(warnings), coverage_gaps
