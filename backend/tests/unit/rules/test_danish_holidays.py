"""Unit tests for Danish public-holiday calculation & coverage-gap detection (T045, FR-010)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from bodyshift.business.models import StoreOpeningHour
from bodyshift.business.rules.danish_holidays import (
    easter_sunday,
    get_closed_danish_holidays,
    get_danish_holidays,
    get_effective_store_hours,
    is_closed_danish_holiday,
    is_new_years_eve,
    is_supplement_holiday,
)
from bodyshift.business.rules.engine import ShiftCoverageInput, evaluate_coverage_gaps

CPH = ZoneInfo("Europe/Copenhagen")


def _default_opening_hours(
    *,
    closed_on_holidays: bool = True,
    sunday_open: bool = True,
) -> list[StoreOpeningHour]:
    hours: list[StoreOpeningHour] = []
    for weekday in range(7):
        is_weekend = weekday >= 5
        hours.append(
            StoreOpeningHour(
                weekday=weekday,
                is_open=(sunday_open if weekday == 6 else True),
                opens_at=time(10, 0),
                closes_at=time(16, 30) if is_weekend else time(19, 0),
                closed_on_public_holidays=closed_on_holidays,
            )
        )
    return hours


def _dt(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=CPH).astimezone(UTC)


@pytest.mark.parametrize(
    ("year", "expected_easter"),
    [
        (2025, date(2025, 4, 20)),
        (2026, date(2026, 4, 5)),
        (2027, date(2027, 3, 28)),
        (2028, date(2028, 4, 16)),
    ],
)
def test_easter_and_danish_holidays_exclude_store_bededag(
    year: int,
    expected_easter: date,
) -> None:
    """All 12 closed holidays + 31 Dec are recognised across years; Store Bededag is excluded."""
    assert easter_sunday(year) == expected_easter

    closed = get_closed_danish_holidays(year)
    expected_dates = {
        date(year, 1, 1),
        expected_easter - timedelta(days=3),  # Skærtorsdag
        expected_easter - timedelta(days=2),  # Langfredag
        expected_easter,  # Påskedag
        expected_easter + timedelta(days=1),  # 2. Påskedag
        expected_easter + timedelta(days=39),  # Kristi Himmelfartsdag
        expected_easter + timedelta(days=49),  # Pinsedag
        expected_easter + timedelta(days=50),  # 2. Pinsedag
        date(year, 6, 5),  # Grundlovsdag (coincides with 2. Pinsedag in 2028)
        date(year, 12, 24),  # Juleaftensdag
        date(year, 12, 25),  # 1. Juledag
        date(year, 12, 26),  # 2. Juledag
    }
    assert set(closed.keys()) == expected_dates
    if year == 2028:
        assert "2. Pinsedag" in closed[date(2028, 6, 5)]
        assert "Grundlovsdag" in closed[date(2028, 6, 5)]

    # Abolished Store Bededag (4th Friday after Easter = +26 days) MUST be excluded
    store_bededag = expected_easter + timedelta(days=26)
    assert store_bededag not in closed
    assert store_bededag not in get_danish_holidays(year)
    assert not is_closed_danish_holiday(store_bededag)
    assert not is_supplement_holiday(store_bededag)

    # Nytårsaftensdag (31 Dec): NOT closed, IS a supplement holiday (reduced hours 10:00-14:00)
    nye = date(year, 12, 31)
    assert is_new_years_eve(nye)
    assert not is_closed_danish_holiday(nye)
    assert is_supplement_holiday(nye)


def test_effective_store_hours_handles_holidays_closed_days_and_new_years_eve() -> None:
    hours_closed_hol = {h.weekday: h for h in _default_opening_hours(closed_on_holidays=True)}
    hours_open_hol = {h.weekday: h for h in _default_opening_hours(closed_on_holidays=False)}

    # Good Friday 2026 (Langfredag = 2026-04-03, Friday)
    langfredag = date(2026, 4, 3)
    assert get_effective_store_hours(langfredag, hours_closed_hol) is None
    assert get_effective_store_hours(langfredag, hours_open_hol) == (time(10, 0), time(19, 0))

    # Grundlovsdag & Juleaftensdag closed by default
    assert get_effective_store_hours(date(2026, 6, 5), hours_closed_hol) is None
    assert get_effective_store_hours(date(2026, 12, 24), hours_closed_hol) is None

    # Nytårsaftensdag (31 Dec) -> reduced hours 10:00-14:00
    assert get_effective_store_hours(date(2026, 12, 31), hours_closed_hol) == (
        time(10, 0),
        time(14, 0),
    )

    # Closed weekday (Sunday disabled) -> None
    hours_no_sunday = {h.weekday: h for h in _default_opening_hours(sunday_open=False)}
    assert get_effective_store_hours(date(2026, 4, 12), hours_no_sunday) is None


def test_coverage_gaps_closed_days_and_zero_coverage_intervals() -> None:
    """Closed holidays/weekdays emit zero gaps; partial coverage flags exact uncovered intervals."""
    keyholder_id = uuid4()
    hours = _default_opening_hours(closed_on_holidays=True, sunday_open=False)

    # 2026-04-03 (Langfredag, closed holiday) & 2026-04-05 (Sunday, closed) -> zero gaps
    closed_gaps = evaluate_coverage_gaps(
        start_date=date(2026, 4, 3),
        end_date=date(2026, 4, 3),
        shifts=[],
        employee_competencies={},
        opening_hours=hours,
    )
    assert closed_gaps == []

    # Open Monday 2026-04-13 (10:00-19:00) with one keyholder shift 10:00-14:00
    monday = date(2026, 4, 13)
    gaps = evaluate_coverage_gaps(
        start_date=monday,
        end_date=monday,
        shifts=[
            ShiftCoverageInput(
                local_date=monday,
                starts_at=_dt(monday, 10, 0),
                ends_at=_dt(monday, 14, 0),
                employee_id=keyholder_id,
            )
        ],
        employee_competencies={keyholder_id: ("AABNE_LUKKEANSVARLIG", "ERFAREN")},
        opening_hours=hours,
    )
    assert len(gaps) == 1
    assert gaps[0].gap_type == "ZERO_COVERAGE"
    assert gaps[0].gap_start == "14:00"
    assert gaps[0].gap_end == "19:00"


def test_coverage_gaps_missing_keyholder_separate_keyholders_and_sick_uncovered() -> None:
    """Differentiates ZERO_COVERAGE, MISSING_KEYHOLDER, and SICK_UNCOVERED accurately."""
    opener_kh = uuid4()
    closer_kh = uuid4()
    regular_emp = uuid4()
    hours = _default_opening_hours()
    tuesday = date(2026, 4, 14)

    # 1. Full day covered by non-keyholder -> ZERO_COVERAGE absent, MISSING_KEYHOLDER at open+close
    no_kh_gaps = evaluate_coverage_gaps(
        start_date=tuesday,
        end_date=tuesday,
        shifts=[
            ShiftCoverageInput(
                local_date=tuesday,
                starts_at=_dt(tuesday, 10, 0),
                ends_at=_dt(tuesday, 19, 0),
                employee_id=regular_emp,
            )
        ],
        employee_competencies={regular_emp: ("ERFAREN",)},
        opening_hours=hours,
    )
    assert [g.gap_type for g in no_kh_gaps] == ["MISSING_KEYHOLDER", "MISSING_KEYHOLDER"]
    assert (no_kh_gaps[0].gap_start, no_kh_gaps[0].gap_end) == ("10:00", "10:30")
    assert (no_kh_gaps[1].gap_start, no_kh_gaps[1].gap_end) == ("18:30", "19:00")

    # 2. Separate opening & closing keyholders + mid shift -> zero gaps!
    clean_gaps = evaluate_coverage_gaps(
        start_date=tuesday,
        end_date=tuesday,
        shifts=[
            ShiftCoverageInput(
                local_date=tuesday,
                starts_at=_dt(tuesday, 10, 0),
                ends_at=_dt(tuesday, 14, 30),
                employee_id=opener_kh,
            ),
            ShiftCoverageInput(
                local_date=tuesday,
                starts_at=_dt(tuesday, 14, 30),
                ends_at=_dt(tuesday, 19, 0),
                employee_id=closer_kh,
            ),
        ],
        employee_competencies={
            opener_kh: ("AABNE_LUKKEANSVARLIG",),
            closer_kh: ("AABNE_LUKKEANSVARLIG",),
        },
        opening_hours=hours,
    )
    assert clean_gaps == []

    # 3. Sick-reported shift emits SICK_UNCOVERED and does not count as active coverage
    sick_gaps = evaluate_coverage_gaps(
        start_date=tuesday,
        end_date=tuesday,
        shifts=[
            ShiftCoverageInput(
                local_date=tuesday,
                starts_at=_dt(tuesday, 10, 0),
                ends_at=_dt(tuesday, 15, 0),
                employee_id=opener_kh,
                is_sick_reported=True,
                open_status="LEDIG_GRUNDET_SYGDOM",
            ),
            ShiftCoverageInput(
                local_date=tuesday,
                starts_at=_dt(tuesday, 15, 0),
                ends_at=_dt(tuesday, 19, 0),
                employee_id=closer_kh,
            ),
        ],
        employee_competencies={
            opener_kh: ("AABNE_LUKKEANSVARLIG",),
            closer_kh: ("AABNE_LUKKEANSVARLIG",),
        },
        opening_hours=hours,
    )
    gap_types = {g.gap_type for g in sick_gaps}
    assert "SICK_UNCOVERED" in gap_types
    assert "ZERO_COVERAGE" in gap_types

    # 4. Nytårsaftensdag (31 Dec): 10:00-14:00 covered by keyholder -> zero gaps
    nye = date(2026, 12, 31)
    nye_gaps = evaluate_coverage_gaps(
        start_date=nye,
        end_date=nye,
        shifts=[
            ShiftCoverageInput(
                local_date=nye,
                starts_at=_dt(nye, 10, 0),
                ends_at=_dt(nye, 14, 0),
                employee_id=opener_kh,
            )
        ],
        employee_competencies={opener_kh: ("AABNE_LUKKEANSVARLIG",)},
        opening_hours=hours,
    )
    assert nye_gaps == []
