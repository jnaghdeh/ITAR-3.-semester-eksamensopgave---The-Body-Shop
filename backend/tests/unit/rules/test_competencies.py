"""Unit tests for store competency rules (T054, US-05, FR-011.6–FR-011.7).

Verifies:
- `KEYHOLDER_COVERAGE`:
  - Missing keyholder or partial gap in opening (`open..+30m`) / closing (`-30m..close`)
  - Separate opening and closing keyholders & seamless handoffs pass
  - Sick-reported keyholders do not satisfy coverage
  - Closed weekdays and closed Danish public holidays skip day-level keyholder checks
  - Nytårsaftensdag (`10:00–14:00`) enforces reduced opening/closing keyholder windows
  - Non-keyholder assigned to `VAREOPFYLDNING` fails (`BLOCKING`), even on closed holidays
- `NYANSAT_SUPERVISION`:
  - Solo *Nyansat* and partial uncovered tail fail (`BLOCKING`)
  - Full overlap by single or relayed *Erfaren* / *Åbne-/lukkeansvarlig* passes
  - Multi-tag employee holding `NYANSAT` + `ERFAREN`/`AABNE_LUKKEANSVARLIG` needs no supervision
  - Sick-reported supervisor does not count.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from bodyshift.business.models import StoreOpeningHour
from bodyshift.business.rules.competencies import (
    RULE_KEYHOLDER_COVERAGE,
    RULE_NYANSAT_SUPERVISION,
    RULE_SHIFT_TYPE_HOURS,
    check_day_keyholder_coverage,
    check_nyansat_supervision_for_date,
    check_shift_type_hours,
    check_vareopfyldning_keyholder,
)
from bodyshift.business.rules.labour_law import RuleEmployeeInput, RuleShiftInput

CPH = ZoneInfo("Europe/Copenhagen")


def _default_opening_hours(
    *,
    closed_on_holidays: bool = True,
    sunday_open: bool = True,
) -> list[StoreOpeningHour]:
    return [
        StoreOpeningHour(
            weekday=wd,
            is_open=(sunday_open if wd == 6 else True),
            opens_at=time(10, 0),
            closes_at=time(16, 30) if wd >= 5 else time(19, 0),
            closed_on_public_holidays=closed_on_holidays,
        )
        for wd in range(7)
    ]


def _dt(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=CPH).astimezone(UTC)


def _emp(name: str, competencies: tuple[str, ...]) -> RuleEmployeeInput:
    return RuleEmployeeInput(id=uuid4(), full_name=name, competencies=competencies)


def _shift(
    emp_id: UUID | None,
    day: date,
    start_hm: tuple[int, int],
    end_hm: tuple[int, int],
    *,
    shift_type_code: str = "AABNEVAGT",
    break_minutes: int = 30,
    is_sick_reported: bool = False,
) -> RuleShiftInput:
    return RuleShiftInput(
        id=uuid4(),
        employee_id=emp_id,
        starts_at=_dt(day, start_hm[0], start_hm[1]),
        ends_at=_dt(day, end_hm[0], end_hm[1]),
        break_minutes=break_minutes,
        shift_type_code=shift_type_code,
        local_date=day,
        is_sick_reported=is_sick_reported,
    )


# =============================================================================
# Rule 6: KEYHOLDER_COVERAGE
# =============================================================================


def test_keyholder_missing_and_partial_gap_in_first_or_last_30_minutes() -> None:
    kh = _emp("Anna Jacobsen", ("AABNE_LUKKEANSVARLIG", "ERFAREN"))
    reg = _emp("Freja Holm", ("ERFAREN",))
    employees = {kh.id: kh, reg.id: reg}
    hours = _default_opening_hours()
    tuesday = date(2026, 6, 9)  # open 10:00-19:00

    # 1. No keyholder at all -> both opening and closing fail
    no_kh = check_day_keyholder_coverage(
        local_date=tuesday,
        shifts=[_shift(reg.id, tuesday, (10, 0), (19, 0))],
        employees=employees,
        opening_hours=hours,
    )
    assert len(no_kh) == 2
    assert all(w.rule_code == RULE_KEYHOLDER_COVERAGE for w in no_kh)
    assert all(w.severity == "BLOCKING" for w in no_kh)
    assert "10:00–10:30" in no_kh[0].message_da
    assert "18:30–19:00" in no_kh[1].message_da

    # 2. Partial gap in opening (starts 10:15) and closing (ends 18:45) -> fails exact gap ranges
    partial = check_day_keyholder_coverage(
        local_date=tuesday,
        shifts=[_shift(kh.id, tuesday, (10, 15), (18, 45))],
        employees=employees,
        opening_hours=hours,
    )
    assert len(partial) == 2
    assert "10:00–10:15" in partial[0].message_da
    assert "18:45–19:00" in partial[1].message_da


def test_keyholder_separate_open_close_seamless_handoff_and_sick_exclusion() -> None:
    kh1 = _emp("Anna Jacobsen", ("AABNE_LUKKEANSVARLIG",))
    kh2 = _emp("Jasmina K.", ("AABNE_LUKKEANSVARLIG",))
    employees = {kh1.id: kh1, kh2.id: kh2}
    hours = _default_opening_hours()
    wednesday = date(2026, 6, 10)  # open 10:00-19:00

    # Separate opening and closing keyholders -> PASS
    assert (
        check_day_keyholder_coverage(
            local_date=wednesday,
            shifts=[
                _shift(kh1.id, wednesday, (10, 0), (14, 30)),
                _shift(kh2.id, wednesday, (14, 30), (19, 0)),
            ],
            employees=employees,
            opening_hours=hours,
        )
        == []
    )

    # Seamless handoff inside the opening 30-min window (10:00-10:15 + 10:15-19:00) -> PASS
    assert (
        check_day_keyholder_coverage(
            local_date=wednesday,
            shifts=[
                _shift(kh1.id, wednesday, (10, 0), (10, 15), break_minutes=0),
                _shift(kh2.id, wednesday, (10, 15), (19, 0)),
            ],
            employees=employees,
            opening_hours=hours,
        )
        == []
    )

    # Sick-reported opening keyholder does not count -> opening FAILS
    sick_warn = check_day_keyholder_coverage(
        local_date=wednesday,
        shifts=[
            _shift(kh1.id, wednesday, (10, 0), (14, 30), is_sick_reported=True),
            _shift(kh2.id, wednesday, (14, 30), (19, 0)),
        ],
        employees=employees,
        opening_hours=hours,
    )
    assert len(sick_warn) == 1
    assert "åbning" in sick_warn[0].message_da.lower()


def test_keyholder_skips_closed_holidays_and_enforces_nye_and_vareopfyldning() -> None:
    kh = _emp("Anna Jacobsen", ("AABNE_LUKKEANSVARLIG",))
    reg = _emp("Freja Holm", ("ERFAREN",))
    employees = {kh.id: kh, reg.id: reg}
    hours = _default_opening_hours(closed_on_holidays=True, sunday_open=False)

    # Closed Danish public holiday (Langfredag 2026-04-03) -> 0 day-level warnings
    langfredag = date(2026, 4, 3)
    assert (
        check_day_keyholder_coverage(
            local_date=langfredag,
            shifts=[],
            employees=employees,
            opening_hours=hours,
        )
        == []
    )

    # Closed weekday (Sunday) -> 0 day-level warnings
    assert (
        check_day_keyholder_coverage(
            local_date=date(2026, 4, 12),
            shifts=[],
            employees=employees,
            opening_hours=hours,
        )
        == []
    )

    # Nytårsaftensdag (31 Dec, 10:00-14:00): keyholder 10:00-14:00 PASSES, 10:00-13:45 FAILS
    nye = date(2026, 12, 31)
    assert (
        check_day_keyholder_coverage(
            local_date=nye,
            shifts=[_shift(kh.id, nye, (10, 0), (14, 0), break_minutes=0)],
            employees=employees,
            opening_hours=hours,
        )
        == []
    )
    nye_fail = check_day_keyholder_coverage(
        local_date=nye,
        shifts=[_shift(kh.id, nye, (10, 0), (13, 45), break_minutes=0)],
        employees=employees,
        opening_hours=hours,
    )
    assert len(nye_fail) == 1
    assert "13:45–14:00" in nye_fail[0].message_da

    # Non-keyholder assigned to VAREOPFYLDNING -> FAILS (even on a closed holiday!)
    vare_fail = check_vareopfyldning_keyholder(
        shift=_shift(reg.id, langfredag, (8, 0), (11, 0), shift_type_code="VAREOPFYLDNING"),
        employees=employees,
    )
    assert len(vare_fail) == 1
    assert vare_fail[0].rule_code == RULE_KEYHOLDER_COVERAGE
    assert vare_fail[0].severity == "BLOCKING"
    assert vare_fail[0].can_override is True
    assert "Vareopfyldningsvagten" in vare_fail[0].message_da

    # Keyholder assigned to VAREOPFYLDNING -> PASS
    assert (
        check_vareopfyldning_keyholder(
            shift=_shift(kh.id, langfredag, (8, 0), (11, 0), shift_type_code="VAREOPFYLDNING"),
            employees=employees,
        )
        == []
    )


# =============================================================================
# Rule 7: NYANSAT_SUPERVISION
# =============================================================================


def test_nyansat_solo_and_partial_uncovered_tail_fail() -> None:
    ny = _emp("Sofie Lind", ("NYANSAT",))
    erf = _emp("Freja Holm", ("ERFAREN",))
    employees = {ny.id: ny, erf.id: erf}
    day = date(2026, 6, 11)

    # 1. Completely solo Nyansat -> FAIL
    solo_warn = check_nyansat_supervision_for_date(
        local_date=day,
        shifts=[_shift(ny.id, day, (10, 0), (15, 0))],
        employees=employees,
    )
    assert len(solo_warn) == 1
    assert solo_warn[0].rule_code == RULE_NYANSAT_SUPERVISION
    assert solo_warn[0].severity == "BLOCKING"
    assert solo_warn[0].can_override is True
    assert "10:00–15:00" in solo_warn[0].message_da

    # 2. Partial uncovered tail (supervisor leaves at 14:30, Nyansat works until 15:00) -> FAIL
    tail_warn = check_nyansat_supervision_for_date(
        local_date=day,
        shifts=[
            _shift(ny.id, day, (10, 0), (15, 0)),
            _shift(erf.id, day, (10, 0), (14, 30)),
        ],
        employees=employees,
    )
    assert len(tail_warn) == 1
    assert "14:30–15:00" in tail_warn[0].message_da


def test_nyansat_full_overlap_relay_multitag_and_sick_supervisor() -> None:
    ny = _emp("Sofie Lind", ("NYANSAT",))
    erf = _emp("Freja Holm", ("ERFAREN",))
    kh = _emp("Anna Jacobsen", ("AABNE_LUKKEANSVARLIG",))
    ny_and_erf = _emp("Maja Dual", ("NYANSAT", "ERFAREN"))
    employees = {ny.id: ny, erf.id: erf, kh.id: kh, ny_and_erf.id: ny_and_erf}
    day = date(2026, 6, 12)

    # 1. Fully overlapped by single Erfaren (even with 30m unpaid break on supervisor) -> PASS
    assert (
        check_nyansat_supervision_for_date(
            local_date=day,
            shifts=[
                _shift(ny.id, day, (11, 0), (16, 0), break_minutes=0),
                _shift(erf.id, day, (10, 0), (17, 0), break_minutes=30),
            ],
            employees=employees,
        )
        == []
    )

    # 2. Fully overlapped by continuous relay (Erfaren 10-13 + Keyholder 13-16) -> PASS
    assert (
        check_nyansat_supervision_for_date(
            local_date=day,
            shifts=[
                _shift(ny.id, day, (10, 0), (16, 0), break_minutes=30),
                _shift(erf.id, day, (10, 0), (13, 0), break_minutes=0),
                _shift(kh.id, day, (13, 0), (16, 0), break_minutes=0),
            ],
            employees=employees,
        )
        == []
    )

    # 3. Employee holding both NYANSAT and ERFAREN does not require external supervision -> PASS
    assert (
        check_nyansat_supervision_for_date(
            local_date=day,
            shifts=[_shift(ny_and_erf.id, day, (10, 0), (15, 0), break_minutes=0)],
            employees=employees,
        )
        == []
    )

    # 4. Sick-reported supervisor does NOT satisfy supervision -> FAIL
    sick_sup_warn = check_nyansat_supervision_for_date(
        local_date=day,
        shifts=[
            _shift(ny.id, day, (10, 0), (15, 0), break_minutes=0),
            _shift(kh.id, day, (10, 0), (16, 0), is_sick_reported=True),
        ],
        employees=employees,
    )
    assert len(sick_sup_warn) == 1
    assert sick_sup_warn[0].rule_code == RULE_NYANSAT_SUPERVISION


# =============================================================================
# Rule 9: SHIFT_TYPE_HOURS (T152 strict boundaries)
# =============================================================================


def test_t152_shift_type_hours_enforces_strict_open_and_close_boundaries() -> None:
    kh = _emp("Anna Jacobsen", ("AABNE_LUKKEANSVARLIG", "ERFAREN"))
    hours = _default_opening_hours()
    tuesday = date(2026, 6, 9)  # open 10:00-19:00
    saturday = date(2026, 6, 13)  # open 10:00-16:30

    # Valid Åbnevagt: 09:45-15:45 and 10:00-16:00 -> PASS
    assert (
        check_shift_type_hours(
            shift=_shift(kh.id, tuesday, (9, 45), (15, 45), shift_type_code="AABNEVAGT"),
            opening_hours=hours,
        )
        == []
    )
    assert (
        check_shift_type_hours(
            shift=_shift(kh.id, tuesday, (10, 0), (16, 0), shift_type_code="AABNEVAGT"),
            opening_hours=hours,
        )
        == []
    )

    # Invalid Åbnevagt starting 10:01 or 10:15 (after 10:00 opening) -> FAIL
    late_open = check_shift_type_hours(
        shift=_shift(kh.id, tuesday, (10, 15), (16, 15), shift_type_code="AABNEVAGT"),
        opening_hours=hours,
    )
    assert len(late_open) == 1
    assert late_open[0].rule_code == RULE_SHIFT_TYPE_HOURS
    assert late_open[0].severity == "BLOCKING"
    assert "senest kl. 10:00" in late_open[0].message_da

    # Valid Lukkevagt: 13:15-19:15 and 13:00-19:00 (weekday), 11:00-16:30 (Saturday) -> PASS
    assert (
        check_shift_type_hours(
            shift=_shift(kh.id, tuesday, (13, 15), (19, 15), shift_type_code="LUKKEVAGT"),
            opening_hours=hours,
        )
        == []
    )
    assert (
        check_shift_type_hours(
            shift=_shift(kh.id, tuesday, (13, 0), (19, 0), shift_type_code="LUKKEVAGT"),
            opening_hours=hours,
        )
        == []
    )
    assert (
        check_shift_type_hours(
            shift=_shift(
                kh.id,
                saturday,
                (11, 0),
                (16, 30),
                shift_type_code="LUKKEVAGT",
                break_minutes=0,
            ),
            opening_hours=hours,
        )
        == []
    )

    # Invalid Lukkevagt ending 18:45 (before 19:00 closing) -> FAIL
    early_close = check_shift_type_hours(
        shift=_shift(kh.id, tuesday, (12, 45), (18, 45), shift_type_code="LUKKEVAGT"),
        opening_hours=hours,
    )
    assert len(early_close) == 1
    assert early_close[0].rule_code == RULE_SHIFT_TYPE_HOURS
    assert early_close[0].severity == "BLOCKING"
    assert "tidligst kl. 19:00" in early_close[0].message_da
