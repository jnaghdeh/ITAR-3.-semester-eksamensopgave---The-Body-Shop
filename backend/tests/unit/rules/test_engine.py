"""Unit tests for the unified 7-rule compliance engine (T054, US-05, FR-011).

Verifies:
- `evaluate_shift_assignment`:
  - `KLADDE_SHIFT_SAVE` emits day-level `KEYHOLDER_COVERAGE` as non-blocking `WARNING` while
    keeping `VAREOPFYLDNING` keyholder, break, rest, conflict, and `NYANSAT` rules `BLOCKING`
  - `PUBLISHED_SHIFT_EDIT` and `SWAP_APPROVAL` escalate day-level `KEYHOLDER_COVERAGE` to `BLOCKING`
  - Multi-rule aggregation & deterministic sorting (BLOCKING non-overridable first)
  - Cross-day move checks both destination date and `previous_local_date`
- `evaluate_schedule_compliance`:
  - Clean schedule produces zero warnings and zero coverage gaps
  - Multi-rule full-schedule validation reports warnings + FR-010 coverage gaps together and
    deduplicates double-booking pairs.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest

from bodyshift.business.models import StoreOpeningHour
from bodyshift.business.rules.engine import (
    CONTEXT_KLADDE_SHIFT_SAVE,
    CONTEXT_PUBLISHED_SHIFT_EDIT,
    CONTEXT_SCHEDULE_PUBLISH,
    CONTEXT_SWAP_APPROVAL,
    RULE_KEYHOLDER_COVERAGE,
    RULE_MANDATORY_BREAK_6H,
    RULE_NYANSAT_SUPERVISION,
    RULE_REST_11H,
    RULE_SHIFT_CONFLICT,
    RuleEmployeeInput,
    RuleShiftInput,
    evaluate_schedule_compliance,
    evaluate_shift_assignment,
)

CPH = ZoneInfo("Europe/Copenhagen")


def _default_opening_hours() -> list[StoreOpeningHour]:
    return [
        StoreOpeningHour(
            weekday=wd,
            is_open=True,
            opens_at=time(10, 0),
            closes_at=time(16, 30) if wd >= 5 else time(19, 0),
            closed_on_public_holidays=True,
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
    shift_id: UUID | None = None,
) -> RuleShiftInput:
    return RuleShiftInput(
        id=shift_id if shift_id is not None else uuid4(),
        employee_id=emp_id,
        starts_at=_dt(day, start_hm[0], start_hm[1]),
        ends_at=_dt(day, end_hm[0], end_hm[1]),
        break_minutes=break_minutes,
        shift_type_code=shift_type_code,
        local_date=day,
    )


def test_kladde_vs_published_context_keyholder_severity_and_vareopfyldning_blocking() -> None:
    erf = _emp("Freja Holm", ("ERFAREN",))
    employees = {erf.id: erf}
    hours = _default_opening_hours()
    mon = date(2026, 6, 15)  # open 10:00-19:00

    candidate = _shift(erf.id, mon, (10, 0), (19, 0), break_minutes=30)

    # Incremental KLADDE save -> day-level KEYHOLDER_COVERAGE & MIN_STAFFING_2 are WARNINGs
    kladde_warnings = evaluate_shift_assignment(
        candidate=candidate,
        existing_shifts=[],
        employees=employees,
        opening_hours=hours,
        context=CONTEXT_KLADDE_SHIFT_SAVE,
    )
    kh_kladde = [w for w in kladde_warnings if w.rule_code == RULE_KEYHOLDER_COVERAGE]
    min2_kladde = [w for w in kladde_warnings if w.rule_code == "MIN_STAFFING_2"]
    assert len(kh_kladde) == 2
    assert len(min2_kladde) == 1
    assert all(w.severity == "WARNING" for w in kladde_warnings)

    # Published edit & swap approval -> day-level KEYHOLDER_COVERAGE & MIN_STAFFING_2 are BLOCKING
    for strict_ctx in (CONTEXT_PUBLISHED_SHIFT_EDIT, CONTEXT_SWAP_APPROVAL):
        strict_warnings = evaluate_shift_assignment(
            candidate=candidate,
            existing_shifts=[],
            employees=employees,
            opening_hours=hours,
            context=strict_ctx,
        )
        assert len([w for w in strict_warnings if w.rule_code == RULE_KEYHOLDER_COVERAGE]) == 2
        assert len([w for w in strict_warnings if w.rule_code == "MIN_STAFFING_2"]) == 1
        assert all(w.severity == "BLOCKING" for w in strict_warnings)

    # VAREOPFYLDNING by non-keyholder is ALWAYS BLOCKING, even in KLADDE!
    vare_candidate = _shift(
        erf.id, mon, (10, 0), (13, 0), shift_type_code="VAREOPFYLDNING", break_minutes=0
    )
    vare_warnings = evaluate_shift_assignment(
        candidate=vare_candidate,
        existing_shifts=[],
        employees=employees,
        opening_hours=hours,
        context=CONTEXT_KLADDE_SHIFT_SAVE,
    )
    blocking = [w for w in vare_warnings if w.severity == "BLOCKING"]
    assert len(blocking) == 1
    assert blocking[0].rule_code == RULE_KEYHOLDER_COVERAGE
    assert "Vareopfyldningsvagten" in blocking[0].message_da


def test_multi_rule_aggregation_and_sorting_order() -> None:
    """A single bad shift returns ALL violated rules with non-overridable BLOCKING sorted first."""
    ny = _emp("Sofie Lind", ("NYANSAT",))
    employees = {ny.id: ny}
    hours = _default_opening_hours()
    sun = date(2026, 6, 14)
    mon = date(2026, 6, 15)

    # Existing shifts for Sofie:
    # 1. Late Sunday shift ending 22:00 -> violates REST_11H vs Monday 08:00
    # 2. Overlapping Monday shift 11:00-14:00 -> violates non-overridable SHIFT_CONFLICT
    existing = [
        _shift(ny.id, sun, (16, 0), (22, 0), break_minutes=30),
        _shift(ny.id, mon, (11, 0), (14, 0), break_minutes=0),
    ]
    # Candidate: Monday 08:00-15:00 (7h gross) with 0m break -> also breaks MANDATORY_BREAK_6H,
    # NYANSAT_SUPERVISION, and day-level KEYHOLDER_COVERAGE (WARNING in KLADDE).
    bad_candidate = _shift(ny.id, mon, (8, 0), (15, 0), break_minutes=0)

    warnings = evaluate_shift_assignment(
        candidate=bad_candidate,
        existing_shifts=existing,
        employees=employees,
        opening_hours=hours,
        context=CONTEXT_KLADDE_SHIFT_SAVE,
    )
    codes = {w.rule_code for w in warnings}
    assert {
        RULE_SHIFT_CONFLICT,
        RULE_REST_11H,
        RULE_MANDATORY_BREAK_6H,
        RULE_NYANSAT_SUPERVISION,
        RULE_KEYHOLDER_COVERAGE,
    }.issubset(codes)

    # First warning MUST be the non-overridable BLOCKING double-booking
    assert warnings[0].rule_code == RULE_SHIFT_CONFLICT
    assert warnings[0].severity == "BLOCKING"
    assert warnings[0].can_override is False

    # All BLOCKING warnings appear before WARNING warnings
    severities = [w.severity for w in warnings]
    first_warn_idx = severities.index("WARNING")
    assert all(s == "BLOCKING" for s in severities[:first_warn_idx])
    assert all(s == "WARNING" for s in severities[first_warn_idx:])


def test_moving_keyholder_off_published_day_flags_previous_local_date() -> None:
    kh = _emp("Anna Jacobsen", ("AABNE_LUKKEANSVARLIG", "ERFAREN"))
    employees = {kh.id: kh}
    hours = _default_opening_hours()
    mon = date(2026, 6, 15)
    tue = date(2026, 6, 16)

    existing_mon = _shift(kh.id, mon, (10, 0), (19, 0), break_minutes=30)
    # Move Anna's shift from Monday to Tuesday -> Monday loses keyholder coverage!
    moved_to_tue = _shift(kh.id, tue, (10, 0), (19, 0), break_minutes=30, shift_id=existing_mon.id)

    warnings = evaluate_shift_assignment(
        candidate=moved_to_tue,
        existing_shifts=[existing_mon],
        employees=employees,
        opening_hours=hours,
        context=CONTEXT_PUBLISHED_SHIFT_EDIT,
        previous_local_date=mon,
    )
    mon_kh_blocks = [
        w
        for w in warnings
        if w.rule_code == RULE_KEYHOLDER_COVERAGE
        and w.severity == "BLOCKING"
        and w.local_date == mon
    ]
    assert len(mon_kh_blocks) == 2


def test_evaluate_schedule_compliance_clean_vs_violations_and_invalid_context() -> None:
    kh = _emp("Anna Jacobsen", ("AABNE_LUKKEANSVARLIG", "ERFAREN"))
    ny = _emp("Sofie Lind", ("NYANSAT",))
    employees = {kh.id: kh, ny.id: ny}
    hours = _default_opening_hours()
    mon = date(2026, 6, 15)

    # 1. Clean 1-day schedule: Anna (10-19, 30m break) + Sofie supervised (10-19, 30m break)
    clean_shifts = [
        _shift(kh.id, mon, (10, 0), (19, 0), break_minutes=30),
        _shift(ny.id, mon, (10, 0), (19, 0), break_minutes=30),
    ]
    warnings, gaps = evaluate_schedule_compliance(
        start_date=mon,
        end_date=mon,
        schedule_shifts=clean_shifts,
        employees=employees,
        opening_hours=hours,
        context=CONTEXT_SCHEDULE_PUBLISH,
    )
    assert warnings == []
    assert gaps == []

    # 2. Schedule with double-booking (reported once per pair) & missing closing keyholder
    tue = date(2026, 6, 16)
    broken_shifts = [
        _shift(kh.id, mon, (10, 0), (15, 0), break_minutes=0),
        _shift(kh.id, mon, (14, 0), (18, 0), break_minutes=0),  # overlaps 14-15, ends before 19:00
    ]
    bad_warnings, bad_gaps = evaluate_schedule_compliance(
        start_date=mon,
        end_date=tue,
        schedule_shifts=broken_shifts,
        employees=employees,
        opening_hours=hours,
        context=CONTEXT_SCHEDULE_PUBLISH,
    )
    double_bookings = [
        w for w in bad_warnings if w.rule_code == RULE_SHIFT_CONFLICT and not w.can_override
    ]
    assert len(double_bookings) == 1
    assert any(w.rule_code == RULE_KEYHOLDER_COVERAGE and w.local_date == mon for w in bad_warnings)
    assert any(g.gap_type == "ZERO_COVERAGE" and g.local_date == tue for g in bad_gaps)

    # 3. Unsupported evaluation context raises ValueError
    with pytest.raises(ValueError, match="Unsupported compliance evaluation context"):
        evaluate_shift_assignment(
            candidate=clean_shifts[0],
            existing_shifts=[],
            employees=employees,
            opening_hours=hours,
            context="INVALID_CONTEXT",
        )
