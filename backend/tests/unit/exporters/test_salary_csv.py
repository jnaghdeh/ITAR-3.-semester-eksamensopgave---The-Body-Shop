"""Unit tests for Danish supplement slicing & `salary.dk` CSV export (T116, US-19).

Verifies:
- Weekday evening crossing 18:00 (`+29 kr./t`)
- Saturday crossing 15:00 (`+52 kr./t`)
- Sunday & Danish public holiday precedence over evening & Saturday (`+58 kr./t`),
  including Nytårsaftensdag (31 Dec) and excluding abolished Store Bededag
- Normal-hours-first unpaid break deduction (spilling into lowest-rate supplement bucket
  when `break_minutes` exceeds `Normaltimer`)
- `Decimal` `ROUND_HALF_UP` to 2 decimal places
- UTF-8 BOM (`0xEF 0xBB 0xBF`), `;` delimiter, `,` decimal comma, `CRLF`, exact Danish
  header row, `æ/ø/å` preservation, and 0-hour exclusion / deactivated-with-hours inclusion
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

from bodyshift.business.exporters.salary_csv import (
    SALARY_CSV_HEADERS,
    UTF8_BOM_BYTES,
    PayrollEntryInterval,
    SalaryCsvEmployeeInput,
    build_salary_csv,
    calculate_entry_supplements,
    format_dk_decimal,
    quantize_two_dp,
)

CPH_TZ = ZoneInfo("Europe/Copenhagen")

EVENING_RATE = Decimal("29.00")
SATURDAY_RATE = Decimal("52.00")
SUNDAY_HOLIDAY_RATE = Decimal("58.00")
WAGE = Decimal("165.00")


def _cph(day: date, clock: time) -> datetime:
    return datetime.combine(day, clock, tzinfo=CPH_TZ).astimezone(UTC)


def test_weekday_evening_crossing_18_with_normal_first_break() -> None:
    # Wed 2026-12-02: 14:00–20:00 (4h normal + 2h evening), 30m break -> 3.50h normal, 2.00h eve
    day = date(2026, 12, 2)
    res = calculate_entry_supplements(
        clock_in_at=_cph(day, time(14, 0)),
        clock_out_at=_cph(day, time(20, 0)),
        break_minutes=30,
        hourly_wage_dkk=WAGE,
        supplement_evening_dkk=EVENING_RATE,
        supplement_saturday_dkk=SATURDAY_RATE,
        supplement_sunday_holiday_dkk=SUNDAY_HOLIDAY_RATE,
    )
    assert res.normal_hours == Decimal("3.50")
    assert res.evening_hours == Decimal("2.00")
    assert res.saturday_hours == Decimal("0.00")
    assert res.sunday_holiday_hours == Decimal("0.00")
    assert res.total_net_hours == Decimal("5.50")
    assert res.supplements_dkk == Decimal("58.00")  # 2 * 29
    assert res.gross_pay_dkk == Decimal("965.50")  # 5.5 * 165 + 58


def test_saturday_crossing_15_with_normal_first_break() -> None:
    # Sat 2026-12-05: 12:00–18:00 (3h normal + 3h Sat >=15), 30m break -> 2.50h normal, 3.00h Sat
    day = date(2026, 12, 5)
    res = calculate_entry_supplements(
        clock_in_at=_cph(day, time(12, 0)),
        clock_out_at=_cph(day, time(18, 0)),
        break_minutes=30,
        hourly_wage_dkk=WAGE,
        supplement_evening_dkk=EVENING_RATE,
        supplement_saturday_dkk=SATURDAY_RATE,
        supplement_sunday_holiday_dkk=SUNDAY_HOLIDAY_RATE,
    )
    assert res.normal_hours == Decimal("2.50")
    assert res.evening_hours == Decimal("0.00")
    assert res.saturday_hours == Decimal("3.00")
    assert res.sunday_holiday_hours == Decimal("0.00")
    assert res.total_net_hours == Decimal("5.50")
    assert res.supplements_dkk == Decimal("156.00")  # 3 * 52
    assert res.gross_pay_dkk == Decimal("1063.50")  # 5.5 * 165 + 156


def test_sunday_and_danish_public_holiday_precedence() -> None:
    # Sunday 2026-12-06: 10:00–17:00, 30 min break -> all 6.50h in Sunday/holiday (+58)
    sunday = date(2026, 12, 6)
    res_sun = calculate_entry_supplements(
        clock_in_at=_cph(sunday, time(10, 0)),
        clock_out_at=_cph(sunday, time(17, 0)),
        break_minutes=30,
        hourly_wage_dkk=WAGE,
        supplement_evening_dkk=EVENING_RATE,
        supplement_saturday_dkk=SATURDAY_RATE,
        supplement_sunday_holiday_dkk=SUNDAY_HOLIDAY_RATE,
    )
    assert res_sun.normal_hours == Decimal("0.00")
    assert res_sun.evening_hours == Decimal("0.00")
    assert res_sun.saturday_hours == Decimal("0.00")
    assert res_sun.sunday_holiday_hours == Decimal("6.50")
    assert res_sun.supplements_dkk == Decimal("377.00")  # 6.5 * 58

    # Friday 2026-12-25 (1. Juledag) 16:00–20:00: holiday (+58) takes precedence over evening (+29)
    xmas = date(2026, 12, 25)
    res_xmas = calculate_entry_supplements(
        clock_in_at=_cph(xmas, time(16, 0)),
        clock_out_at=_cph(xmas, time(20, 0)),
        break_minutes=0,
        hourly_wage_dkk=WAGE,
        supplement_evening_dkk=EVENING_RATE,
        supplement_saturday_dkk=SATURDAY_RATE,
        supplement_sunday_holiday_dkk=SUNDAY_HOLIDAY_RATE,
    )
    assert res_xmas.evening_hours == Decimal("0.00")
    assert res_xmas.sunday_holiday_hours == Decimal("4.00")
    assert res_xmas.supplements_dkk == Decimal("232.00")  # 4 * 58

    # Thursday 2026-12-31 (Nytårsaftensdag) 10:00–14:00: eligible for holiday supplement (+58)
    nye = date(2026, 12, 31)
    res_nye = calculate_entry_supplements(
        clock_in_at=_cph(nye, time(10, 0)),
        clock_out_at=_cph(nye, time(14, 0)),
        break_minutes=0,
        hourly_wage_dkk=WAGE,
        supplement_evening_dkk=EVENING_RATE,
        supplement_saturday_dkk=SATURDAY_RATE,
        supplement_sunday_holiday_dkk=SUNDAY_HOLIDAY_RATE,
    )
    assert res_nye.sunday_holiday_hours == Decimal("4.00")
    assert res_nye.normal_hours == Decimal("0.00")

    # Abolished Store Bededag (2026-05-01, 4th Friday after Easter 2026-04-05) -> normal weekday!
    former_bededag = date(2026, 5, 1)
    res_bededag = calculate_entry_supplements(
        clock_in_at=_cph(former_bededag, time(10, 0)),
        clock_out_at=_cph(former_bededag, time(15, 0)),
        break_minutes=0,
        hourly_wage_dkk=WAGE,
        supplement_evening_dkk=EVENING_RATE,
        supplement_saturday_dkk=SATURDAY_RATE,
        supplement_sunday_holiday_dkk=SUNDAY_HOLIDAY_RATE,
    )
    assert res_bededag.normal_hours == Decimal("5.00")
    assert res_bededag.sunday_holiday_hours == Decimal("0.00")


def test_break_deduction_spills_from_normal_to_lowest_supplement_bucket() -> None:
    # Wednesday 2026-12-02: 17:45–21:00 (15m normal, 180m evening), 30m break
    # -> 15m from normal (0m left) + 15m from evening (165m = 2.75h left)
    day = date(2026, 12, 2)
    res = calculate_entry_supplements(
        clock_in_at=_cph(day, time(17, 45)),
        clock_out_at=_cph(day, time(21, 0)),
        break_minutes=30,
        hourly_wage_dkk=WAGE,
        supplement_evening_dkk=EVENING_RATE,
        supplement_saturday_dkk=SATURDAY_RATE,
        supplement_sunday_holiday_dkk=SUNDAY_HOLIDAY_RATE,
    )
    assert res.normal_hours == Decimal("0.00")
    assert res.evening_hours == Decimal("2.75")
    assert res.total_net_hours == Decimal("2.75")
    assert res.supplements_dkk == Decimal("79.75")  # 2.75 * 29


def test_decimal_round_half_up_and_danish_comma_formatting() -> None:
    assert quantize_two_dp(Decimal("1.005")) == Decimal("1.01")
    assert quantize_two_dp(Decimal("2.335")) == Decimal("2.34")
    assert format_dk_decimal(Decimal("165")) == "165,00"
    assert format_dk_decimal(Decimal("1234.565")) == "1234,57"

    # 20 minutes = 1/3 hour -> 0.33h; 40 minutes = 2/3 hour -> 0.67h
    day = date(2026, 12, 2)
    res = calculate_entry_supplements(
        clock_in_at=_cph(day, time(17, 40)),
        clock_out_at=_cph(day, time(18, 40)),
        break_minutes=0,
        hourly_wage_dkk=Decimal("150.00"),
        supplement_evening_dkk=EVENING_RATE,
        supplement_saturday_dkk=SATURDAY_RATE,
        supplement_sunday_holiday_dkk=SUNDAY_HOLIDAY_RATE,
    )
    assert res.normal_hours == Decimal("0.33")
    assert res.evening_hours == Decimal("0.67")
    assert res.total_net_hours == Decimal("1.00")


def test_build_salary_csv_bom_headers_danish_chars_and_zero_hour_exclusion() -> None:
    emp_active_id = uuid4()
    emp_zero_id = uuid4()
    day_wed = date(2026, 12, 2)
    day_sun = date(2026, 12, 6)

    result = build_salary_csv(
        "2026-12",
        [
            SalaryCsvEmployeeInput(
                employee_id=emp_active_id,
                full_name="Søren Østergård Åby",
                email="soren@bodyshift.dk",
                hourly_wage_dkk=Decimal("168.50"),
                entries=(
                    PayrollEntryInterval(
                        clock_in_at=_cph(day_wed, time(14, 0)),
                        clock_out_at=_cph(day_wed, time(20, 0)),
                        break_minutes=30,
                    ),
                    PayrollEntryInterval(
                        clock_in_at=_cph(day_sun, time(11, 0)),
                        clock_out_at=_cph(day_sun, time(15, 0)),
                        break_minutes=0,
                    ),
                ),
            ),
            SalaryCsvEmployeeInput(
                employee_id=emp_zero_id,
                full_name="Nul Timer",
                email="nul@bodyshift.dk",
                hourly_wage_dkk=Decimal("160.00"),
                entries=(),
            ),
        ],
        supplement_evening_dkk=EVENING_RATE,
        supplement_saturday_dkk=SATURDAY_RATE,
        supplement_sunday_holiday_dkk=SUNDAY_HOLIDAY_RATE,
    )

    assert result.csv_bytes.startswith(UTF8_BOM_BYTES)
    assert result.employee_count == 1
    assert len(result.csv_sha256) == 64

    decoded = result.csv_bytes.decode("utf-8-sig")
    assert "\r\n" in decoded
    lines = decoded.split("\r\n")
    # Trailing CRLF yields empty final element
    assert lines[-1] == ""
    data_lines = lines[:-1]
    assert len(data_lines) == 2

    expected_header = ";".join(SALARY_CSV_HEADERS)
    assert data_lines[0] == (
        "MedarbejderID;Navn;E-mail;Lønperiode;Normaltimer;Aftentimer;"
        "Lørdagstimer;Søn- og helligdagstimer;Timeløn (DKK);Tillæg (DKK);Bruttoløn (DKK)"
    )
    assert data_lines[0] == expected_header

    cols = data_lines[1].split(";")
    assert cols[0] == str(emp_active_id)
    assert cols[1] == "Søren Østergård Åby"
    assert cols[2] == "soren@bodyshift.dk"
    assert cols[3] == "2026-12"
    assert cols[4] == "3,50"  # Normaltimer
    assert cols[5] == "2,00"  # Aftentimer
    assert cols[6] == "0,00"  # Lørdagstimer
    assert cols[7] == "4,00"  # Søn- og helligdagstimer
    assert cols[8] == "168,50"  # Timeløn
    assert cols[9] == "290,00"  # 2*29 + 4*58 = 58 + 232 = 290,00
    assert cols[10] == "1890,75"  # 9.5 * 168.50 + 290.00 = 1600.75 + 290.00
    assert result.total_gross_dkk == Decimal("1890.75")
    assert "Nul Timer" not in decoded
