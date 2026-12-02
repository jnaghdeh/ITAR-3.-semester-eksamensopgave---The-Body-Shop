"""Supplement slicer & `salary.dk` UTF-8 BOM CSV payroll exporter (T111, US-19, FR-031/032).

Layer 2 (business) ONLY: pure Python + `Decimal`, zero FastAPI/Pydantic/psycopg imports.

Implements:
- `Europe/Copenhagen` minute-level partitioning of worked intervals:
  1. Sunday (`weekday == 6`) OR Danish public holiday via `danish_holidays.is_supplement_holiday`
     (12 closed holidays + Nytårsaftensdag 31 Dec, Store Bededag excluded) -> `+58 kr./t`
     (takes precedence over Saturday & Evening)
  2. Saturday (`weekday == 5`) 15:00–24:00 -> `+52 kr./t`
  3. Monday–Friday (`weekday < 5`) 18:00–24:00 -> `+29 kr./t`
  4. All other minutes -> `Normaltimer` (`+0 kr./t`)
- Normal-hours-first unpaid break deduction (`break_minutes` deducted from `Normaltimer` first,
  then from lowest-rate supplement bucket ascending if `break_minutes` exceeds `Normaltimer`)
- `salary.dk` CSV export:
  - UTF-8 BOM (`0xEF 0xBB 0xBF`) prefix
  - Semicolon (`;`) delimiter, Danish decimal comma (`,`), 2 decimals (`ROUND_HALF_UP`), `CRLF`
  - Exact 11-column Danish header row (`MedarbejderID` .. `Bruttoløn (DKK)`)
  - Includes deactivated employees with `> 0` approved net hours; excludes `0`-hour employees
"""

from __future__ import annotations

import csv
import hashlib
import io
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from bodyshift.business.models import TimeEntrySupplementBreakdownData
from bodyshift.business.rules.danish_holidays import is_supplement_holiday

UTF8_BOM_STR = "\ufeff"
UTF8_BOM_BYTES = b"\xef\xbb\xbf"
TWO_DP = Decimal("0.01")
SIXTY = Decimal("60")
ZERO = Decimal("0")

SALARY_CSV_HEADERS: tuple[str, ...] = (
    "MedarbejderID",
    "Navn",
    "E-mail",
    "Lønperiode",
    "Normaltimer",
    "Aftentimer",
    "Lørdagstimer",
    "Søn- og helligdagstimer",
    "Timeløn (DKK)",
    "Tillæg (DKK)",
    "Bruttoløn (DKK)",
)


@dataclass(frozen=True, slots=True)
class SupplementMinuteSlice:
    """Exact net minutes per supplement bucket after normal-hours-first break deduction."""

    normal_minutes: Decimal
    evening_minutes: Decimal
    saturday_minutes: Decimal
    sunday_holiday_minutes: Decimal

    @property
    def total_net_minutes(self) -> Decimal:
        return (
            self.normal_minutes
            + self.evening_minutes
            + self.saturday_minutes
            + self.sunday_holiday_minutes
        )


@dataclass(frozen=True, slots=True)
class PayrollEntryInterval:
    """Minimal closed work interval input for supplement slicing & CSV aggregation."""

    clock_in_at: datetime
    clock_out_at: datetime
    break_minutes: int


@dataclass(frozen=True, slots=True)
class SalaryCsvEmployeeInput:
    """Per-employee approved intervals for `salary.dk` pay-period CSV generation."""

    employee_id: UUID
    full_name: str
    email: str
    hourly_wage_dkk: Decimal
    entries: tuple[PayrollEntryInterval, ...]


@dataclass(frozen=True, slots=True)
class SalaryCsvExportResult:
    """Generated `salary.dk` CSV payload, SHA-256 digest, and summary totals."""

    pay_period: str
    csv_content: str
    csv_bytes: bytes
    csv_sha256: str
    employee_count: int
    total_gross_dkk: Decimal


def quantize_two_dp(value: Decimal) -> Decimal:
    """Round a `Decimal` to 2 decimal places using standard Danish `ROUND_HALF_UP`."""
    return value.quantize(TWO_DP, rounding=ROUND_HALF_UP)


def format_dk_decimal(value: Decimal) -> str:
    """Format a `Decimal` with 2 decimals and Danish decimal comma (no thousands separator)."""
    return f"{quantize_two_dp(value):.2f}".replace(".", ",")


def slice_interval_minutes(
    *,
    clock_in_at: datetime,
    clock_out_at: datetime,
    break_minutes: int,
    supplement_evening_dkk: Decimal = Decimal("29.00"),
    supplement_saturday_dkk: Decimal = Decimal("52.00"),
    supplement_sunday_holiday_dkk: Decimal = Decimal("58.00"),
    store_timezone: str = "Europe/Copenhagen",
) -> SupplementMinuteSlice:
    """Partition `[clock_in_at, clock_out_at)` into store-local supplement minute buckets.

    Steps monotonically in UTC so CET/CEST DST transitions never skip or double-count elapsed
    working minutes, then deducts `break_minutes` from `Normaltimer` first and lowest-rate
    supplement buckets second.
    """
    if clock_in_at.tzinfo is None or clock_out_at.tzinfo is None:
        raise ValueError("clock_in_at and clock_out_at must be timezone-aware datetimes.")
    if break_minutes < 0:
        raise ValueError(f"break_minutes must be >= 0, got {break_minutes}")

    start_utc = clock_in_at.astimezone(UTC)
    end_utc = clock_out_at.astimezone(UTC)
    if end_utc <= start_utc:
        return SupplementMinuteSlice(
            normal_minutes=ZERO,
            evening_minutes=ZERO,
            saturday_minutes=ZERO,
            sunday_holiday_minutes=ZERO,
        )

    tz = ZoneInfo(store_timezone)
    buckets: dict[str, Decimal] = {
        "normal": ZERO,
        "evening": ZERO,
        "saturday": ZERO,
        "sunday_holiday": ZERO,
    }

    one_minute = timedelta(minutes=1)
    cursor = start_utc
    while cursor < end_utc:
        next_tick = cursor + one_minute
        if next_tick > end_utc:
            next_tick = end_utc
        elapsed_seconds = Decimal(str((next_tick - cursor).total_seconds()))
        chunk_minutes = elapsed_seconds / SIXTY

        local_dt = cursor.astimezone(tz)
        local_day = local_dt.date()
        weekday = local_day.weekday()

        if weekday == 6 or is_supplement_holiday(local_day):
            buckets["sunday_holiday"] += chunk_minutes
        elif weekday == 5 and local_dt.hour >= 15:
            buckets["saturday"] += chunk_minutes
        elif weekday < 5 and local_dt.hour >= 18:
            buckets["evening"] += chunk_minutes
        else:
            buckets["normal"] += chunk_minutes

        cursor = next_tick

    # Normal-hours-first unpaid break deduction, then lowest-rate supplement bucket ascending
    remaining_break = Decimal(break_minutes)
    deduction_order = [
        "normal",
        *[
            bucket_name
            for bucket_name, _rate, _tie in sorted(
                [
                    ("evening", supplement_evening_dkk, 1),
                    ("saturday", supplement_saturday_dkk, 2),
                    ("sunday_holiday", supplement_sunday_holiday_dkk, 3),
                ],
                key=lambda item: (item[1], item[2]),
            )
        ],
    ]

    for bucket_name in deduction_order:
        if remaining_break <= ZERO:
            break
        available = buckets[bucket_name]
        if available <= ZERO:
            continue
        deduct = min(available, remaining_break)
        buckets[bucket_name] = available - deduct
        remaining_break -= deduct

    return SupplementMinuteSlice(
        normal_minutes=buckets["normal"],
        evening_minutes=buckets["evening"],
        saturday_minutes=buckets["saturday"],
        sunday_holiday_minutes=buckets["sunday_holiday"],
    )


def calculate_breakdown_from_slice(
    minute_slice: SupplementMinuteSlice,
    *,
    hourly_wage_dkk: Decimal,
    supplement_evening_dkk: Decimal,
    supplement_saturday_dkk: Decimal,
    supplement_sunday_holiday_dkk: Decimal,
) -> TimeEntrySupplementBreakdownData:
    """Compute rounded 2-decimal hours, supplements, and gross pay from net minute slices."""
    normal_exact = minute_slice.normal_minutes / SIXTY
    evening_exact = minute_slice.evening_minutes / SIXTY
    saturday_exact = minute_slice.saturday_minutes / SIXTY
    sun_hol_exact = minute_slice.sunday_holiday_minutes / SIXTY
    total_exact = minute_slice.total_net_minutes / SIXTY

    supplements_exact = (
        evening_exact * supplement_evening_dkk
        + saturday_exact * supplement_saturday_dkk
        + sun_hol_exact * supplement_sunday_holiday_dkk
    )
    gross_exact = total_exact * hourly_wage_dkk + supplements_exact

    return TimeEntrySupplementBreakdownData(
        normal_hours=quantize_two_dp(normal_exact),
        evening_hours=quantize_two_dp(evening_exact),
        saturday_hours=quantize_two_dp(saturday_exact),
        sunday_holiday_hours=quantize_two_dp(sun_hol_exact),
        total_net_hours=quantize_two_dp(total_exact),
        supplements_dkk=quantize_two_dp(supplements_exact),
        gross_pay_dkk=quantize_two_dp(gross_exact),
    )


def calculate_entry_supplements(
    *,
    clock_in_at: datetime,
    clock_out_at: datetime,
    break_minutes: int,
    hourly_wage_dkk: Decimal,
    supplement_evening_dkk: Decimal,
    supplement_saturday_dkk: Decimal,
    supplement_sunday_holiday_dkk: Decimal,
    store_timezone: str = "Europe/Copenhagen",
) -> TimeEntrySupplementBreakdownData:
    """Slice a single closed interval and compute its Danish supplement & gross-pay breakdown."""
    minute_slice = slice_interval_minutes(
        clock_in_at=clock_in_at,
        clock_out_at=clock_out_at,
        break_minutes=break_minutes,
        supplement_evening_dkk=supplement_evening_dkk,
        supplement_saturday_dkk=supplement_saturday_dkk,
        supplement_sunday_holiday_dkk=supplement_sunday_holiday_dkk,
        store_timezone=store_timezone,
    )
    return calculate_breakdown_from_slice(
        minute_slice,
        hourly_wage_dkk=hourly_wage_dkk,
        supplement_evening_dkk=supplement_evening_dkk,
        supplement_saturday_dkk=supplement_saturday_dkk,
        supplement_sunday_holiday_dkk=supplement_sunday_holiday_dkk,
    )


def build_salary_csv(
    pay_period: str,
    employees: Sequence[SalaryCsvEmployeeInput],
    *,
    supplement_evening_dkk: Decimal,
    supplement_saturday_dkk: Decimal,
    supplement_sunday_holiday_dkk: Decimal,
    store_timezone: str = "Europe/Copenhagen",
) -> SalaryCsvExportResult:
    """Generate a UTF-8 BOM `;`-delimited `salary.dk` CSV payroll file for `pay_period`."""
    buf = io.StringIO(newline="")
    writer = csv.writer(
        buf,
        delimiter=";",
        lineterminator="\r\n",
        quoting=csv.QUOTE_MINIMAL,
    )
    writer.writerow(SALARY_CSV_HEADERS)

    sorted_employees = sorted(
        employees,
        key=lambda emp: (emp.full_name.casefold(), str(emp.employee_id)),
    )

    emitted_count = 0
    total_gross_dkk = Decimal("0.00")

    for emp in sorted_employees:
        if not emp.entries:
            continue

        total_normal_min = ZERO
        total_evening_min = ZERO
        total_saturday_min = ZERO
        total_sun_hol_min = ZERO

        for entry in emp.entries:
            sliced = slice_interval_minutes(
                clock_in_at=entry.clock_in_at,
                clock_out_at=entry.clock_out_at,
                break_minutes=entry.break_minutes,
                supplement_evening_dkk=supplement_evening_dkk,
                supplement_saturday_dkk=supplement_saturday_dkk,
                supplement_sunday_holiday_dkk=supplement_sunday_holiday_dkk,
                store_timezone=store_timezone,
            )
            total_normal_min += sliced.normal_minutes
            total_evening_min += sliced.evening_minutes
            total_saturday_min += sliced.saturday_minutes
            total_sun_hol_min += sliced.sunday_holiday_minutes

        combined_slice = SupplementMinuteSlice(
            normal_minutes=total_normal_min,
            evening_minutes=total_evening_min,
            saturday_minutes=total_saturday_min,
            sunday_holiday_minutes=total_sun_hol_min,
        )
        if combined_slice.total_net_minutes <= ZERO:
            continue

        breakdown = calculate_breakdown_from_slice(
            combined_slice,
            hourly_wage_dkk=emp.hourly_wage_dkk,
            supplement_evening_dkk=supplement_evening_dkk,
            supplement_saturday_dkk=supplement_saturday_dkk,
            supplement_sunday_holiday_dkk=supplement_sunday_holiday_dkk,
        )
        if breakdown.total_net_hours <= ZERO:
            continue

        writer.writerow(
            [
                str(emp.employee_id),
                emp.full_name,
                emp.email,
                pay_period,
                format_dk_decimal(breakdown.normal_hours),
                format_dk_decimal(breakdown.evening_hours),
                format_dk_decimal(breakdown.saturday_hours),
                format_dk_decimal(breakdown.sunday_holiday_hours),
                format_dk_decimal(emp.hourly_wage_dkk),
                format_dk_decimal(breakdown.supplements_dkk),
                format_dk_decimal(breakdown.gross_pay_dkk),
            ]
        )
        emitted_count += 1
        total_gross_dkk += breakdown.gross_pay_dkk

    csv_body = buf.getvalue()
    csv_content = UTF8_BOM_STR + csv_body
    csv_bytes = UTF8_BOM_BYTES + csv_body.encode("utf-8")
    csv_sha256 = hashlib.sha256(csv_bytes).hexdigest()

    return SalaryCsvExportResult(
        pay_period=pay_period,
        csv_content=csv_content,
        csv_bytes=csv_bytes,
        csv_sha256=csv_sha256,
        employee_count=emitted_count,
        total_gross_dkk=quantize_two_dp(total_gross_dkk),
    )
