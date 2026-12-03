"""Store competency compliance rules (T048, US-05, FR-011.6–FR-011.7).

Layer 2 (business) ONLY: pure Python, zero FastAPI, Pydantic, or psycopg imports.
Implements the 2 store competency rules:
1. `KEYHOLDER_COVERAGE`:
   - Unbroken continuous coverage by >= 1 assigned, non-sick `AABNE_LUKKEANSVARLIG` across
     `[opens_at, opens_at + 30m]` and `[closes_at - 30m, closes_at]` on every open day
     (respecting Danish public holidays & Nytårsaftensdag 10:00-14:00 via `danish_holidays.py`;
     separate opening/closing keyholders and seamless handoffs within a window are valid).
   - Any assigned shift with `shift_type_code == "VAREOPFYLDNING"` MUST be assigned to an
     employee holding `AABNE_LUKKEANSVARLIG` (even on closed days).
2. `NYANSAT_SUPERVISION`:
   - Every minute of a shift assigned to an employee holding `NYANSAT` ONLY (neither `ERFAREN`
     nor `AABNE_LUKKEANSVARLIG`, which supersede `NYANSAT`) must be overlapped by >= 1 assigned,
     non-sick colleague holding `ERFAREN` or `AABNE_LUKKEANSVARLIG`, evaluated against the
     supervising colleague's full shift interval `[starts_at, ends_at]`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from bodyshift.business.models import ComplianceWarningData, StoreOpeningHour
from bodyshift.business.rules.danish_holidays import get_effective_store_hours
from bodyshift.business.rules.labour_law import (
    DEFAULT_STORE_TIMEZONE,
    RuleEmployeeInput,
    RuleShiftInput,
    resolve_shift_local_date,
)

RULE_KEYHOLDER_COVERAGE = "KEYHOLDER_COVERAGE"
RULE_NYANSAT_SUPERVISION = "NYANSAT_SUPERVISION"
RULE_MIN_STAFFING_2 = "MIN_STAFFING_2"
RULE_SHIFT_TYPE_HOURS = "SHIFT_TYPE_HOURS"

KEYHOLDER_COMPETENCY = "AABNE_LUKKEANSVARLIG"
EXPERIENCED_COMPETENCY = "ERFAREN"
NEW_HIRE_COMPETENCY = "NYANSAT"
SUPERVISOR_COMPETENCIES = frozenset({EXPERIENCED_COMPETENCY, KEYHOLDER_COMPETENCY})
RESTOCKING_SHIFT_TYPE_CODE = "VAREOPFYLDNING"
KEYHOLDER_WINDOW_MINUTES = 30
MIN_STAFFING_COUNT = 2
SHIFT_TYPE_WINDOW_MINUTES = 30


def _to_utc(dt: datetime, tz: ZoneInfo) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz).astimezone(UTC)
    return dt.astimezone(UTC)


def _fmt_hhmm(dt: datetime, tz: ZoneInfo) -> str:
    return dt.astimezone(tz).strftime("%H:%M")


def _fmt_date_da(day: date) -> str:
    return day.strftime("%d/%m/%Y")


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


def _format_gap_ranges(
    gaps: Sequence[tuple[datetime, datetime]],
    tz: ZoneInfo,
) -> str:
    return ", ".join(f"{_fmt_hhmm(s, tz)}–{_fmt_hhmm(e, tz)}" for s, e in gaps)


def is_keyholder(competencies: Sequence[str]) -> bool:
    """Return True if the employee holds `AABNE_LUKKEANSVARLIG`."""
    return KEYHOLDER_COMPETENCY in competencies


def is_supervisor(competencies: Sequence[str]) -> bool:
    """Return True if the employee can supervise a `NYANSAT` colleague."""
    return bool(SUPERVISOR_COMPETENCIES.intersection(competencies))


def requires_nyansat_supervision(competencies: Sequence[str]) -> bool:
    """Return True when employee holds `NYANSAT` without `ERFAREN`/`AABNE_LUKKEANSVARLIG`."""
    return NEW_HIRE_COMPETENCY in competencies and not is_supervisor(competencies)


# ---------------------------------------------------------------------------
# Rule 6: KEYHOLDER_COVERAGE (FR-011.6)
# ---------------------------------------------------------------------------


def check_vareopfyldning_keyholder(
    *,
    shift: RuleShiftInput,
    employees: Mapping[UUID, RuleEmployeeInput],
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> list[ComplianceWarningData]:
    """Require `AABNE_LUKKEANSVARLIG` on any assigned `VAREOPFYLDNING` shift."""
    if (
        shift.shift_type_code != RESTOCKING_SHIFT_TYPE_CODE
        or shift.employee_id is None
        or shift.is_sick_reported
    ):
        return []

    emp = employees.get(shift.employee_id)
    comps = emp.competencies if emp is not None else ()
    if is_keyholder(comps):
        return []

    tz = ZoneInfo(store_timezone)
    local_day = resolve_shift_local_date(shift, tz)
    emp_name = emp.full_name if emp is not None else "Medarbejder"
    return [
        ComplianceWarningData(
            rule_code=RULE_KEYHOLDER_COVERAGE,
            severity="BLOCKING",
            employee_id=shift.employee_id,
            local_date=local_day,
            message_da=(
                f"Vareopfyldningsvagten d. {_fmt_date_da(local_day)} kræver kompetencen "
                f"Åbne-/lukkeansvarlig ({emp_name} mangler denne kompetence)."
            ),
            can_override=True,
        )
    ]


def check_day_keyholder_coverage(
    *,
    local_date: date,
    shifts: Sequence[RuleShiftInput],
    employees: Mapping[UUID, RuleEmployeeInput],
    opening_hours: Sequence[StoreOpeningHour],
    day_severity: str = "BLOCKING",
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> list[ComplianceWarningData]:
    """Verify unbroken 30-minute opening and closing keyholder coverage on `local_date`."""
    hours_by_weekday = {item.weekday: item for item in opening_hours}
    effective = get_effective_store_hours(local_date, hours_by_weekday)
    if effective is None:
        return []

    tz = ZoneInfo(store_timezone)
    opens_at, closes_at = effective
    open_dt = datetime.combine(local_date, opens_at, tzinfo=tz)
    close_dt = datetime.combine(local_date, closes_at, tzinfo=tz)
    if close_dt <= open_dt:
        return []

    open_utc = open_dt.astimezone(UTC)
    close_utc = close_dt.astimezone(UTC)
    open_win_end_utc = min(
        (open_dt + timedelta(minutes=KEYHOLDER_WINDOW_MINUTES)).astimezone(UTC),
        close_utc,
    )
    close_win_start_utc = max(
        (close_dt - timedelta(minutes=KEYHOLDER_WINDOW_MINUTES)).astimezone(UTC),
        open_utc,
    )

    keyholder_intervals: list[tuple[datetime, datetime]] = []
    for shift in shifts:
        if shift.employee_id is None or shift.is_sick_reported:
            continue
        emp = employees.get(shift.employee_id)
        if emp is None or not is_keyholder(emp.competencies):
            continue
        s_utc = _to_utc(shift.starts_at, tz)
        e_utc = _to_utc(shift.ends_at, tz)
        if e_utc > open_utc and s_utc < close_utc:
            keyholder_intervals.append((s_utc, e_utc))

    merged_keyholders = _merge_intervals(keyholder_intervals)
    warnings: list[ComplianceWarningData] = []
    date_str = _fmt_date_da(local_date)

    open_gaps = _subtract_intervals(open_utc, open_win_end_utc, merged_keyholders)
    if open_gaps:
        warnings.append(
            ComplianceWarningData(
                rule_code=RULE_KEYHOLDER_COVERAGE,
                severity=day_severity,
                employee_id=None,
                local_date=local_date,
                message_da=(
                    f"Mangler Åbne-/lukkeansvarlig ved åbning d. {date_str} "
                    f"({_format_gap_ranges(open_gaps, tz)})."
                ),
                can_override=True,
            )
        )

    close_gaps = _subtract_intervals(close_win_start_utc, close_utc, merged_keyholders)
    if close_gaps:
        warnings.append(
            ComplianceWarningData(
                rule_code=RULE_KEYHOLDER_COVERAGE,
                severity=day_severity,
                employee_id=None,
                local_date=local_date,
                message_da=(
                    f"Mangler Åbne-/lukkeansvarlig ved lukning d. {date_str} "
                    f"({_format_gap_ranges(close_gaps, tz)})."
                ),
                can_override=True,
            )
        )

    return warnings


# ---------------------------------------------------------------------------
# Rule 7: NYANSAT_SUPERVISION (FR-011.7)
# ---------------------------------------------------------------------------


def check_nyansat_supervision_for_date(
    *,
    local_date: date,
    shifts: Sequence[RuleShiftInput],
    employees: Mapping[UUID, RuleEmployeeInput],
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> list[ComplianceWarningData]:
    """Verify every `NYANSAT`-only shift on `local_date` has 100% supervisor overlap."""
    tz = ZoneInfo(store_timezone)
    warnings: list[ComplianceWarningData] = []
    date_str = _fmt_date_da(local_date)

    nyansat_shifts: list[tuple[RuleShiftInput, RuleEmployeeInput]] = []
    for shift in shifts:
        if shift.employee_id is None or shift.is_sick_reported:
            continue
        if resolve_shift_local_date(shift, tz) != local_date:
            continue
        emp = employees.get(shift.employee_id)
        if emp is not None and requires_nyansat_supervision(emp.competencies):
            nyansat_shifts.append((shift, emp))

    for ny_shift, ny_emp in nyansat_shifts:
        ny_start = _to_utc(ny_shift.starts_at, tz)
        ny_end = _to_utc(ny_shift.ends_at, tz)
        supervisor_intervals: list[tuple[datetime, datetime]] = []

        for other in shifts:
            if (
                other.employee_id is None
                or other.is_sick_reported
                or other.employee_id == ny_shift.employee_id
            ):
                continue
            other_emp = employees.get(other.employee_id)
            if other_emp is None or not is_supervisor(other_emp.competencies):
                continue
            o_start = _to_utc(other.starts_at, tz)
            o_end = _to_utc(other.ends_at, tz)
            if o_end > ny_start and o_start < ny_end:
                supervisor_intervals.append((o_start, o_end))

        uncovered = _subtract_intervals(ny_start, ny_end, supervisor_intervals)
        if uncovered:
            warnings.append(
                ComplianceWarningData(
                    rule_code=RULE_NYANSAT_SUPERVISION,
                    severity="BLOCKING",
                    employee_id=ny_shift.employee_id,
                    local_date=local_date,
                    message_da=(
                        f"Nyansat ({ny_emp.full_name}) må ikke arbejde alene d. {date_str} – "
                        f"mangler overlap med Erfaren eller Åbne-/lukkeansvarlig "
                        f"({_format_gap_ranges(uncovered, tz)})."
                    ),
                    can_override=True,
                )
            )

    return warnings


# ---------------------------------------------------------------------------
# Rule 8: MIN_STAFFING_2 (FR-011.8)
# ---------------------------------------------------------------------------


def check_min_staffing_2_for_date(
    *,
    local_date: date,
    shifts: Sequence[RuleShiftInput],
    opening_hours: Sequence[StoreOpeningHour],
    day_severity: str = "BLOCKING",
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> list[ComplianceWarningData]:
    """Verify at least 2 distinct assigned non-sick employees are on duty across open hours."""
    hours_by_weekday = {h.weekday: h for h in opening_hours}
    effective = get_effective_store_hours(local_date, hours_by_weekday)
    if effective is None:
        return []

    opens_at, closes_at = effective
    tz = ZoneInfo(store_timezone)
    open_start = datetime.combine(local_date, opens_at, tzinfo=tz).astimezone(UTC)
    open_end = datetime.combine(local_date, closes_at, tzinfo=tz).astimezone(UTC)
    if open_end <= open_start:
        return []

    active_spans: list[tuple[datetime, datetime, UUID]] = []
    points: set[datetime] = {open_start, open_end}
    for shift in shifts:
        if shift.employee_id is None or shift.is_sick_reported:
            continue
        s_start = max(open_start, _to_utc(shift.starts_at, tz))
        s_end = min(open_end, _to_utc(shift.ends_at, tz))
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

    if not understaffed:
        return []

    date_str = _fmt_date_da(local_date)
    return [
        ComplianceWarningData(
            rule_code=RULE_MIN_STAFFING_2,
            severity=day_severity,
            employee_id=None,
            local_date=local_date,
            message_da=(
                f"Underbemanding d. {date_str} – der skal altid være mindst "
                f"{MIN_STAFFING_COUNT} medarbejdere på arbejde samtidig i åbningstiden "
                f"(underbemandet: {_format_gap_ranges(understaffed, tz)})."
            ),
            can_override=True,
        )
    ]


# ---------------------------------------------------------------------------
# Rule 9: SHIFT_TYPE_HOURS (FR-011.9)
# ---------------------------------------------------------------------------


def check_shift_type_hours(
    *,
    shift: RuleShiftInput,
    opening_hours: Sequence[StoreOpeningHour],
    store_timezone: str = DEFAULT_STORE_TIMEZONE,
) -> list[ComplianceWarningData]:
    """Ensure Åbnevagt covers store opening window and Lukkevagt covers closing window."""
    if shift.is_sick_reported:
        return []

    code = (shift.shift_type_code or "").upper()
    if code not in ("AABNEVAGT", "LUKKEVAGT"):
        return []

    tz = ZoneInfo(store_timezone)
    local_day = resolve_shift_local_date(shift, tz)
    hours_by_weekday = {h.weekday: h for h in opening_hours}
    effective = get_effective_store_hours(local_day, hours_by_weekday)
    if effective is None:
        return []

    opens_at, closes_at = effective
    open_start = datetime.combine(local_day, opens_at, tzinfo=tz).astimezone(UTC)
    open_end = datetime.combine(local_day, closes_at, tzinfo=tz).astimezone(UTC)
    if open_end <= open_start:
        return []

    s_start = _to_utc(shift.starts_at, tz)
    s_end = _to_utc(shift.ends_at, tz)
    window_delta = timedelta(minutes=SHIFT_TYPE_WINDOW_MINUTES)
    date_str = _fmt_date_da(local_day)

    if code == "AABNEVAGT":
        latest_start = open_start + window_delta
        if s_start > latest_start or s_end <= open_start:
            return [
                ComplianceWarningData(
                    rule_code=RULE_SHIFT_TYPE_HOURS,
                    severity="BLOCKING",
                    employee_id=shift.employee_id,
                    local_date=local_day,
                    message_da=(
                        f"Åbnevagt d. {date_str} ({_fmt_hhmm(s_start, tz)}–{_fmt_hhmm(s_end, tz)}) "
                        f"passer ikke til butikkens åbningstid kl. {_fmt_hhmm(open_start, tz)} – "
                        f"en åbnevagt skal starte senest kl. {_fmt_hhmm(latest_start, tz)} og "
                        f"dække åbningen."
                    ),
                    can_override=True,
                )
            ]
    elif code == "LUKKEVAGT":
        earliest_end = open_end - window_delta
        if s_end < earliest_end or s_start >= open_end:
            return [
                ComplianceWarningData(
                    rule_code=RULE_SHIFT_TYPE_HOURS,
                    severity="BLOCKING",
                    employee_id=shift.employee_id,
                    local_date=local_day,
                    message_da=(
                        f"Lukkevagt d. {date_str} "
                        f"({_fmt_hhmm(s_start, tz)}–{_fmt_hhmm(s_end, tz)}) "
                        f"passer ikke til butikkens lukketid kl. {_fmt_hhmm(open_end, tz)} – "
                        f"en lukkevagt skal slutte tidligst kl. {_fmt_hhmm(earliest_end, tz)} og "
                        f"dække lukningen."
                    ),
                    can_override=True,
                )
            ]

    return []
