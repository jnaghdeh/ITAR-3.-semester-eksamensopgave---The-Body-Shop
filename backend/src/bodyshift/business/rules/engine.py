"""Authoritative store coverage-gap & compliance engine (T040; extended in T049).

Layer 2 (business) ONLY: pure Python, zero FastAPI, Pydantic, or psycopg imports.
Implements FR-010 opening-hour coverage-gap evaluation across all three distinct categories:
- `ZERO_COVERAGE` ("Ikke dækket")
- `MISSING_KEYHOLDER` ("Mangler nøglebærer")
- `SICK_UNCOVERED` ("Sygemeldt – ikke dækket")
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from bodyshift.business.models import CoverageGap, StoreOpeningHour
from bodyshift.business.rules.danish_holidays import get_effective_store_hours

KEYHOLDER_COMPETENCY = "AABNE_LUKKEANSVARLIG"
KEYHOLDER_WINDOW_MINUTES = 30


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
    store_timezone: str = "Europe/Copenhagen",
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
