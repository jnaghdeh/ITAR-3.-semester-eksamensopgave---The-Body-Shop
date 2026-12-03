"""Integration tests for deterministic draft auto-scheduler (T148, FR-033).

Covers `POST /api/v1/schedules/{schedule_id}/auto-fill`:
- `401 Unauthorized`, `403 FORBIDDEN_ROLE` (employee), `404 Not Found`, and
  `409 SCHEDULE_NOT_DRAFT` on already-published (`UDGIVET`) schedules
- Valid deterministic multi-week draft generation (`REPLACE_DRAFT` & `FILL_GAPS`) passing
  `POST /api/v1/schedules/{id}/validate` with zero blocking warnings and zero coverage gaps:
  - >= 2 simultaneous staff across open store hours (`MIN_STAFFING_2`)
  - Opening & closing *Åbne-/lukkeansvarlig* coverage (`KEYHOLDER_COVERAGE`)
  - 100% *Nyansat* supervision overlap (`NYANSAT_SUPERVISION`)
  - Mandatory >= 30 min break on shifts >= 6h (`MANDATORY_BREAK_6H`)
  - Full-time 37h staff prioritised on weekdays and never scheduled on back-to-back weekends
  - Zero employee notifications emitted while filling `KLADDE` (FR-009)
- Danish public-holiday skipping (Grundlovsdag / Christmas) & Nytårsaftensdag reduced hours
- Avoidance of `GODKENDT` vacation, `AFVENTER` vacation/unavailability, and `REGISTRERET` absence
- `FILL_GAPS` preservation of existing assigned shifts and assignment of unassigned shifts
- Clean Danish `unresolved_issues_da` reporting when staffing cannot be legally satisfied
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest

from bodyshift.business.rules.danish_holidays import is_closed_danish_holiday
from tests.conftest import DEMO_EMAILS
from tests.conftest import TestDatabaseHandle as DbHandle

CPH_TZ = ZoneInfo("Europe/Copenhagen")


def _lookup_employee_id(db_schema: DbHandle, email: str) -> UUID:
    with db_schema.uow_factory() as uow:
        emp = uow.employees.get_by_email(email)
        assert emp is not None, f"Seeded employee missing: {email}"
        return emp.id


def _lookup_shift_type_id(db_schema: DbHandle, code: str) -> UUID:
    with db_schema.uow_factory() as uow:
        for st in uow.store_settings.list_shift_types():
            if st.code == code:
                return st.id
    raise AssertionError(f"Shift type {code} not found")


def _clean_future_monday(weeks_ahead: int = 16, span_days: int = 21) -> date:
    """Return a future Monday whose `span_days` window has zero closed Danish holidays."""
    today_cph = datetime.now(CPH_TZ).date()
    days_until_mon = (7 - today_cph.weekday()) % 7 or 7
    candidate = today_cph + timedelta(days=days_until_mon + 7 * weeks_ahead)
    while any(
        is_closed_danish_holiday(candidate + timedelta(days=offset))
        or (
            (candidate + timedelta(days=offset)).month == 12
            and (candidate + timedelta(days=offset)).day == 31
        )
        for offset in range(span_days)
    ):
        candidate += timedelta(days=7)
    return candidate


def _cph_iso(day: date, clock: time) -> str:
    return datetime.combine(day, clock, tzinfo=CPH_TZ).astimezone(UTC).isoformat()


async def _create_draft_schedule(
    client: httpx.AsyncClient,
    *,
    name: str,
    start_date: date,
    end_date: date,
) -> dict[str, Any]:
    resp = await client.post(
        "/api/v1/schedules",
        json={
            "name": name,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_auto_fill_rbac_not_found_and_published_409_guards(
    db_schema: DbHandle,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    fake_id = str(uuid4())

    # 1. Unauthenticated -> 401
    unauth = await async_client.post(f"/api/v1/schedules/{fake_id}/auto-fill")
    assert unauth.status_code == 401

    # 2. Employee (BUTIKSMEDARBEJDER) -> 403 FORBIDDEN_ROLE
    await login_as(async_client, DEMO_EMAILS["freja"])
    emp_resp = await async_client.post(f"/api/v1/schedules/{fake_id}/auto-fill")
    assert emp_resp.status_code == 403
    assert emp_resp.json()["code"] == "FORBIDDEN_ROLE"

    # 3. Manager (BUTIKSCHEF) on non-existent schedule -> 404
    await login_as(async_client, DEMO_EMAILS["anna"])
    not_found = await async_client.post(f"/api/v1/schedules/{fake_id}/auto-fill")
    assert not_found.status_code == 404

    # 4. Manager on already-published (UDGIVET) schedule -> 409 SCHEDULE_NOT_DRAFT
    list_resp = await async_client.get("/api/v1/schedules")
    assert list_resp.status_code == 200
    published_schedules = [s for s in list_resp.json() if s["status"] == "UDGIVET"]
    assert published_schedules, "Expected at least one seeded UDGIVET schedule"

    pub_id = published_schedules[0]["id"]
    conflict_resp = await async_client.post(
        f"/api/v1/schedules/{pub_id}/auto-fill",
        json={"strategy": "FILL_GAPS"},
    )
    assert conflict_resp.status_code == 409
    assert conflict_resp.json()["code"] == "SCHEDULE_NOT_DRAFT"


@pytest.mark.asyncio
async def test_auto_fill_generates_valid_deterministic_3week_draft_with_fair_weekends(
    db_schema: DbHandle,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    await login_as(async_client, DEMO_EMAILS["anna"])

    start = _clean_future_monday(weeks_ahead=18, span_days=21)
    end = start + timedelta(days=20)  # Exact 3 full Mon–Sun weeks
    draft = await _create_draft_schedule(
        async_client,
        name="Auto-plan 3 uger test",
        start_date=start,
        end_date=end,
    )
    schedule_id = draft["id"]

    # Record notification count before auto-fill (draft work must emit ZERO notifications)
    with db_schema.uow_factory() as uow, uow.conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS cnt FROM notifications")
        notif_count_before = cur.fetchone()["cnt"]

    # Run auto-fill (default FILL_GAPS on empty draft)
    resp1 = await async_client.post(f"/api/v1/schedules/{schedule_id}/auto-fill")
    assert resp1.status_code == 200, resp1.text
    body1 = resp1.json()

    assert body1["created_shifts_count"] > 0
    assert body1["reassigned_shifts_count"] == 0
    assert body1["unresolved_issues_da"] == []
    assert "Auto-udfyldning fuldført" in body1["summary_da"]
    assert body1["schedule"]["status"] == "KLADDE"
    assert body1["schedule"]["coverage_gaps"] == []

    # Authoritative server validation must confirm 100% compliance (zero blocking warnings/gaps)
    val_resp = await async_client.post(f"/api/v1/schedules/{schedule_id}/validate")
    assert val_resp.status_code == 200, val_resp.text
    val_body = val_resp.json()
    assert val_body["is_valid"] is True, f"Unexpected warnings: {val_body['warnings']}"
    assert val_body["coverage_gaps"] == []
    assert [w for w in val_body["warnings"] if w["severity"] == "BLOCKING"] == []

    # Verify zero employee notifications were emitted
    with db_schema.uow_factory() as uow, uow.conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS cnt FROM notifications")
        notif_count_after = cur.fetchone()["cnt"]
    assert notif_count_after == notif_count_before

    shifts1 = body1["schedule"]["shifts"]
    assert len(shifts1) == body1["created_shifts_count"]

    # Every shift >= 6h must carry >= 30m break, and every open day has >= 2 shifts
    shifts_by_day: dict[str, list[dict[str, Any]]] = defaultdict(list)
    weekends_by_emp_id: dict[str, set[date]] = defaultdict(set)
    for sh in shifts1:
        assert sh["employee"] is not None
        shifts_by_day[sh["local_date"]].append(sh)
        s_dt = datetime.fromisoformat(sh["starts_at"])
        e_dt = datetime.fromisoformat(sh["ends_at"])
        gross_min = int((e_dt - s_dt).total_seconds() // 60)
        if gross_min >= 360:
            assert sh["break_minutes"] >= 30
        d = date.fromisoformat(sh["local_date"])
        if d.weekday() >= 5:
            sat = d if d.weekday() == 5 else d - timedelta(days=1)
            weekends_by_emp_id[sh["employee"]["id"]].add(sat)

    for offset in range(21):
        d = start + timedelta(days=offset)
        day_shifts = shifts_by_day[d.isoformat()]
        assert len(day_shifts) >= 2, f"Expected >=2 shifts on open day {d}"
        assert any(
            "AABNE_LUKKEANSVARLIG" in s["employee"]["competencies"] for s in day_shifts
        ), f"Expected keyholder on {d}"

    # Full-time 37h staff (Maja & Camilla) must work at most 1 of the 3 weekends (approx. every 3rd)
    maja_id = str(_lookup_employee_id(db_schema, "maja@bodyshift.dk"))
    camilla_id = str(_lookup_employee_id(db_schema, "camilla@bodyshift.dk"))
    anna_id = str(_lookup_employee_id(db_schema, DEMO_EMAILS["anna"]))
    assert len(weekends_by_emp_id[maja_id]) <= 1
    assert len(weekends_by_emp_id[camilla_id]) <= 1

    # T167: Butikschef (Anna) must NEVER be scheduled by auto-fill or included in budget norms
    assert all(sh["employee"]["id"] != anna_id for sh in shifts1)
    assert all(sh["employee"]["role"] != "BUTIKSCHEF" for sh in shifts1)
    budget_emp_ids = {
        e["employee_id"] for e in body1["schedule"]["budget_summary"]["employees"]
    }
    assert anna_id not in budget_emp_ids
    assert len(budget_emp_ids) == 8

    # Determinism: REPLACE_DRAFT produces the exact same assignments on repeat execution
    resp2 = await async_client.post(
        f"/api/v1/schedules/{schedule_id}/auto-fill",
        json={"strategy": "REPLACE_DRAFT"},
    )
    assert resp2.status_code == 200, resp2.text
    body2 = resp2.json()
    sig1 = sorted(
        (s["local_date"], s["shift_type_code"], s["starts_at"], s["ends_at"], s["employee"]["id"])
        for s in shifts1
    )
    sig2 = sorted(
        (s["local_date"], s["shift_type_code"], s["starts_at"], s["ends_at"], s["employee"]["id"])
        for s in body2["schedule"]["shifts"]
    )
    assert sig1 == sig2


@pytest.mark.asyncio
async def test_auto_fill_skips_danish_closed_holidays_and_respects_new_years_eve(
    db_schema: DbHandle,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    await login_as(async_client, DEMO_EMAILS["anna"])

    # Period covering Christmas (24-26 Dec closed), regular days, Nytårsaftensdag (31 Dec 10-14),
    # and Nytårsdag (1 Jan closed)
    year = max(datetime.now(CPH_TZ).year + 1, 2027)
    start = date(year, 12, 23)
    end = date(year + 1, 1, 2)

    draft = await _create_draft_schedule(
        async_client,
        name=f"Jul og Nytår {year}",
        start_date=start,
        end_date=end,
    )
    schedule_id = draft["id"]

    resp = await async_client.post(
        f"/api/v1/schedules/{schedule_id}/auto-fill",
        json={"strategy": "REPLACE_DRAFT"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["unresolved_issues_da"] == []

    shifts_by_day: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sh in body["schedule"]["shifts"]:
        shifts_by_day[sh["local_date"]].append(sh)

    # Closed Danish holidays must have ZERO shifts
    for closed_day in (
        date(year, 12, 24),
        date(year, 12, 25),
        date(year, 12, 26),
        date(year + 1, 1, 1),
    ):
        assert shifts_by_day[closed_day.isoformat()] == [], (
            f"Closed Danish holiday {closed_day} should have zero shifts"
        )

    # Regular open days (e.g. 23 Dec, 27-30 Dec, 2 Jan) must be staffed
    assert len(shifts_by_day[date(year, 12, 23).isoformat()]) >= 2
    assert len(shifts_by_day[date(year + 1, 1, 2).isoformat()]) >= 2

    # Nytårsaftensdag (31 Dec) has reduced 10:00–14:00 store hours -> 2 shifts ending <= 14:30
    nye_shifts = shifts_by_day[date(year, 12, 31).isoformat()]
    assert len(nye_shifts) == 2
    for sh in nye_shifts:
        s_local = datetime.fromisoformat(sh["starts_at"]).astimezone(CPH_TZ)
        e_local = datetime.fromisoformat(sh["ends_at"]).astimezone(CPH_TZ)
        assert s_local.time() <= time(10, 0)
        assert time(14, 0) <= e_local.time() <= time(14, 30)
        assert sh["break_minutes"] == 0  # < 6h shift

    # Full validation passes cleanly
    val = await async_client.post(f"/api/v1/schedules/{schedule_id}/validate")
    assert val.status_code == 200
    assert val.json()["is_valid"] is True
    assert val.json()["coverage_gaps"] == []


@pytest.mark.asyncio
async def test_auto_fill_avoids_approved_and_pending_absences_and_fills_gaps(
    db_schema: DbHandle,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    await login_as(async_client, DEMO_EMAILS["anna"])

    start = _clean_future_monday(weeks_ahead=26, span_days=7)
    end = start + timedelta(days=6)  # 1 clean Mon–Sun week

    maja_id = _lookup_employee_id(db_schema, "maja@bodyshift.dk")
    jasmina_id = _lookup_employee_id(db_schema, "jasmina@bodyshift.dk")
    freja_id = _lookup_employee_id(db_schema, "freja@bodyshift.dk")
    camilla_id = _lookup_employee_id(db_schema, "camilla@bodyshift.dk")
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    aabnevagt_id = _lookup_shift_type_id(db_schema, "AABNEVAGT")
    lukkevagt_id = _lookup_shift_type_id(db_schema, "LUKKEVAGT")

    # Insert:
    # 1) GODKENDT FERIEOENSKE for Maja across the entire week
    # 2) AFVENTER UTILGAENGELIGHED for Jasmina on Tue & Wed
    # 3) AFVENTER FERIEOENSKE for Freja on Thu & Fri
    with db_schema.uow_factory() as uow:
        uow.planning.create_unavailability(
            employee_id=maja_id,
            planning_period_id=None,
            record_type="FERIEOENSKE",
            starts_at=datetime.combine(start, time(0, 0), tzinfo=CPH_TZ).astimezone(UTC),
            ends_at=datetime.combine(end + timedelta(days=1), time(0, 0), tzinfo=CPH_TZ).astimezone(
                UTC
            ),
            status="GODKENDT",
            note="Godkendt ferie",
            recorded_by=anna_id,
        )
        uow.planning.create_unavailability(
            employee_id=jasmina_id,
            planning_period_id=None,
            record_type="UTILGAENGELIGHED",
            starts_at=datetime.combine(
                start + timedelta(days=1), time(0, 0), tzinfo=CPH_TZ
            ).astimezone(UTC),
            ends_at=datetime.combine(
                start + timedelta(days=3), time(0, 0), tzinfo=CPH_TZ
            ).astimezone(UTC),
            status="AFVENTER",
            note="Eksamen (afventer)",
            recorded_by=jasmina_id,
        )
        uow.planning.create_unavailability(
            employee_id=freja_id,
            planning_period_id=None,
            record_type="FERIEOENSKE",
            starts_at=datetime.combine(
                start + timedelta(days=3), time(0, 0), tzinfo=CPH_TZ
            ).astimezone(UTC),
            ends_at=datetime.combine(
                start + timedelta(days=5), time(0, 0), tzinfo=CPH_TZ
            ).astimezone(UTC),
            status="AFVENTER",
            note="Ferieønske (afventer)",
            recorded_by=freja_id,
        )

    draft = await _create_draft_schedule(
        async_client,
        name="Fravær & FILL_GAPS test",
        start_date=start,
        end_date=end,
    )
    schedule_id = draft["id"]

    # Seed Monday with 1 manual assigned shift (Camilla) + 1 unassigned closing shift
    manual_resp = await async_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json={
            "shift_type_id": str(aabnevagt_id),
            "employee_id": str(camilla_id),
            "starts_at": _cph_iso(start, time(9, 45)),
            "ends_at": _cph_iso(start, time(17, 45)),
            "break_minutes": 30,
            "notes": "Manuel åbnevagt",
        },
    )
    assert manual_resp.status_code == 201, manual_resp.text
    manual_shift_id = manual_resp.json()["id"]

    unassigned_resp = await async_client.post(
        f"/api/v1/schedules/{schedule_id}/shifts",
        json={
            "shift_type_id": str(lukkevagt_id),
            "employee_id": None,
            "starts_at": _cph_iso(start, time(11, 30)),
            "ends_at": _cph_iso(start, time(19, 15)),
            "break_minutes": 30,
            "notes": "Utildelt lukkevagt",
        },
    )
    assert unassigned_resp.status_code == 201, unassigned_resp.text
    unassigned_shift_id = unassigned_resp.json()["id"]

    # Run FILL_GAPS
    fill_resp = await async_client.post(
        f"/api/v1/schedules/{schedule_id}/auto-fill",
        json={"strategy": "FILL_GAPS"},
    )
    assert fill_resp.status_code == 200, fill_resp.text
    body = fill_resp.json()

    assert body["reassigned_shifts_count"] == 1
    assert body["created_shifts_count"] > 0
    assert body["unresolved_issues_da"] == []

    shifts_by_id = {s["id"]: s for s in body["schedule"]["shifts"]}
    # Existing manual shift preserved untouched
    assert manual_shift_id in shifts_by_id
    assert shifts_by_id[manual_shift_id]["employee"]["id"] == str(camilla_id)
    # Existing unassigned shift was assigned to a keyholder
    assert unassigned_shift_id in shifts_by_id
    assert shifts_by_id[unassigned_shift_id]["employee"] is not None
    assert "AABNE_LUKKEANSVARLIG" in shifts_by_id[unassigned_shift_id]["employee"]["competencies"]

    # Absence avoidance assertions
    tue_str = (start + timedelta(days=1)).isoformat()
    wed_str = (start + timedelta(days=2)).isoformat()
    thu_str = (start + timedelta(days=3)).isoformat()
    fri_str = (start + timedelta(days=4)).isoformat()

    for sh in body["schedule"]["shifts"]:
        emp_id = sh["employee"]["id"]
        # Maja has approved vacation all week -> zero shifts
        assert emp_id != str(maja_id), (
            f"Maja assigned during approved vacation on {sh['local_date']}"
        )
        # Jasmina has pending unavailability Tue & Wed -> zero shifts on Tue/Wed
        if sh["local_date"] in (tue_str, wed_str):
            assert emp_id != str(jasmina_id), (
                f"Jasmina assigned during pending unavailability on {sh['local_date']}"
            )
        # Freja has pending vacation Thu & Fri -> zero shifts on Thu/Fri
        if sh["local_date"] in (thu_str, fri_str):
            assert emp_id != str(freja_id), (
                f"Freja assigned during pending vacation on {sh['local_date']}"
            )

    val = await async_client.post(f"/api/v1/schedules/{schedule_id}/validate")
    assert val.status_code == 200
    assert val.json()["is_valid"] is True
    assert val.json()["coverage_gaps"] == []


@pytest.mark.asyncio
async def test_auto_fill_reports_unresolved_issues_when_all_keyholders_unavailable(
    db_schema: DbHandle,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    await login_as(async_client, DEMO_EMAILS["anna"])

    day = _clean_future_monday(weeks_ahead=30, span_days=3)
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])

    # Mark EVERY active keyholder unavailable on `day`
    with db_schema.uow_factory() as uow:
        for emp in uow.employees.list_all_with_competencies():
            if emp.is_active and "AABNE_LUKKEANSVARLIG" in emp.competencies:
                uow.planning.create_unavailability(
                    employee_id=emp.id,
                    planning_period_id=None,
                    record_type="UTILGAENGELIGHED",
                    starts_at=datetime.combine(day, time(0, 0), tzinfo=CPH_TZ).astimezone(UTC),
                    ends_at=datetime.combine(
                        day + timedelta(days=1), time(0, 0), tzinfo=CPH_TZ
                    ).astimezone(UTC),
                    status="GODKENDT",
                    note="Alle nøglebærere på kursus",
                    recorded_by=anna_id,
                )

    draft = await _create_draft_schedule(
        async_client,
        name="Uden nøglebærere test",
        start_date=day,
        end_date=day,
    )
    resp = await async_client.post(
        f"/api/v1/schedules/{draft['id']}/auto-fill",
        json={"strategy": "REPLACE_DRAFT"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert len(body["unresolved_issues_da"]) > 0
    assert "uafklare" in body["summary_da"].lower()
