"""Deterministic Danish public-holiday calculator & effective store hours (T040).

Layer 2 (business) ONLY: pure Python, zero framework or DB imports.
Implements FR-010 and FR-031:
- All 10 statutory Danish public holidays (explicitly excluding abolished Store Bededag)
- Grundlovsdag (5 Jun) and Juleaftensdag (24 Dec) treated as closed retail holidays
- Nytårsaftensdag (31 Dec) treated as a 10:00-14:00 reduced-hours retail day eligible for
  holiday supplement (+58 kr./t)
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, time, timedelta
from functools import lru_cache

from bodyshift.business.models import StoreOpeningHour

NEW_YEARS_EVE_OPENS_AT = time(10, 0)
NEW_YEARS_EVE_CLOSES_AT = time(14, 0)


def easter_sunday(year: int) -> date:
    """Compute Gregorian Easter Sunday using the Meeus/Jones/Butcher algorithm."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    el = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * el) // 451
    month = (h + el - 7 * m + 114) // 31
    day = ((h + el - 7 * m + 114) % 31) + 1
    return date(year, month, day)


@lru_cache(maxsize=64)
def get_closed_danish_holidays(year: int) -> dict[date, str]:
    """Return the Danish closed retail holidays for `year` (Store Bededag excluded).

    Combines holiday names when movable Easter-anchored holidays coincide with fixed dates
    (e.g., 2. Pinsedag and Grundlovsdag both fall on 2028-06-05).
    """
    easter = easter_sunday(year)
    entries = [
        (date(year, 1, 1), "Nytårsdag"),
        (easter - timedelta(days=3), "Skærtorsdag"),
        (easter - timedelta(days=2), "Langfredag"),
        (easter, "Påskedag"),
        (easter + timedelta(days=1), "2. Påskedag"),
        (easter + timedelta(days=39), "Kristi Himmelfartsdag"),
        (easter + timedelta(days=49), "Pinsedag"),
        (easter + timedelta(days=50), "2. Pinsedag"),
        (date(year, 6, 5), "Grundlovsdag"),
        (date(year, 12, 24), "Juleaftensdag"),
        (date(year, 12, 25), "1. Juledag"),
        (date(year, 12, 26), "2. Juledag"),
    ]
    holidays: dict[date, str] = {}
    for holiday_date, name_da in entries:
        if holiday_date in holidays:
            holidays[holiday_date] = f"{holidays[holiday_date]} / {name_da}"
        else:
            holidays[holiday_date] = name_da
    return holidays


@lru_cache(maxsize=64)
def get_danish_holidays(year: int) -> dict[date, str]:
    """Return all 13 recognised Danish retail holidays (12 closed + Nytårsaftensdag 31 Dec)."""
    holidays = dict(get_closed_danish_holidays(year))
    holidays[date(year, 12, 31)] = "Nytårsaftensdag"
    return holidays


def is_closed_danish_holiday(day: date) -> bool:
    """Return True if `day` is one of the 12 closed Danish holidays (FR-010)."""
    return day in get_closed_danish_holidays(day.year)


def is_new_years_eve(day: date) -> bool:
    """Return True on Nytårsaftensdag (31 December)."""
    return day.month == 12 and day.day == 31


def is_supplement_holiday(day: date) -> bool:
    """Return True if `day` qualifies for the Danish holiday supplement (+58 kr./t, FR-031)."""
    return day in get_danish_holidays(day.year)


def get_holiday_name_da(day: date) -> str | None:
    """Return the Danish name of the holiday on `day`, or None if regular business day."""
    return get_danish_holidays(day.year).get(day)


def get_effective_store_hours(
    day: date,
    opening_hours_by_weekday: Mapping[int, StoreOpeningHour],
) -> tuple[time, time] | None:
    """Return `(opens_at, closes_at)` for `day` in store local time, or None when closed.

    Rules (FR-010):
    - Closed weekdays (`is_open = False`) -> None.
    - Closed Danish holidays (12 holidays) -> None when `closed_on_public_holidays = True`;
      otherwise normal weekday opening hours apply.
    - Nytårsaftensdag (31 Dec) -> reduced hours `10:00–14:00` when the weekday is open.
    """
    cfg = opening_hours_by_weekday.get(day.weekday())
    if cfg is None or not cfg.is_open:
        return None
    if is_closed_danish_holiday(day) and cfg.closed_on_public_holidays:
        return None
    if is_new_years_eve(day):
        return (NEW_YEARS_EVE_OPENS_AT, NEW_YEARS_EVE_CLOSES_AT)
    return (cfg.opens_at, cfg.closes_at)
