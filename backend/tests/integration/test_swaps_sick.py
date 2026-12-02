"""Integration tests for US-10 & US-11 shift swaps, handovers & manager approval (T072, T076).

Verifies:
- US-10: Smart colleague filtering (`REST_11H`, `KEYHOLDER_COVERAGE`, `NYANSAT_SUPERVISION`,
  and 1-to-1 `counter_shift_id` dual validation), open-shift eligibility & `409` blocking,
  colleague accept/decline & requester cancel, distinct auto-expiry (`UDLOEBET`), and
  published schedule immutability prior to manager approval.
- US-11: One-click Butikschef approval atomicity (1-to-1 swap + open-shift claim),
  competing-request auto-cancellation (`ANNULLERET`) + Danish notifications, `.ics`
  `STATUS:CANCELLED` tombstone & `SEQUENCE` updates, `AFVIS` leaving shifts intact while
  notifying both employees, live re-validation blocking interim violations (`409`),
  manager emergency override audit logging (`compliance_overrides` with `SWAP_APPROVAL`),
  and `401`/`403` RBAC protection on `/manager-decision`.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
import pytest

from bodyshift.business.rules.danish_holidays import is_closed_danish_holiday, is_new_years_eve
from bodyshift.config import Settings
from tests.conftest import DEMO_EMAILS, create_direct_session_token
from tests.conftest import TestDatabaseHandle as DbHandle

CPH = ZoneInfo("Europe/Copenhagen")


def _next_open_weekday(min_days_ahead: int) -> date:
    """Return a non-holiday Mon-Fri date at least `min_days_ahead` days from today in CPH."""
    cursor = datetime.now(CPH).date() + timedelta(days=min_days_ahead)
    while cursor.weekday() >= 5 or is_closed_danish_holiday(cursor) or is_new_years_eve(cursor):
        cursor += timedelta(days=1)
    return cursor


def _cph_iso(day: date, hour: int, minute: int = 0) -> str:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=CPH).isoformat()


def _lookup_employee_id(db_schema: DbHandle, email: str) -> UUID:
    with db_schema.uow_factory() as uow:
        emp = uow.employees.get_by_email(email)
        assert emp is not None, f"Expected seeded employee {email!r}"
        return emp.id


def _make_client_for(
    started_app: object,
    db_schema: DbHandle,
    test_settings: Settings,
    email: str,
) -> httpx.AsyncClient:
    token = create_direct_session_token(db_schema.uow_factory, email)
    transport = httpx.ASGITransport(app=started_app)  # type: ignore[arg-type]
    return httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
        cookies={test_settings.session_cookie_name: token},
    )


@pytest.mark.asyncio
async def test_us10_smart_colleague_filtering_keyholder_rest11h_nyansat_and_1to1_dual_validation(
    started_app: object,
    async_client: httpx.AsyncClient,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
    test_settings: Settings,
) -> None:
    """US-10: Eligible colleagues enforces KEYHOLDER, REST_11H, NYANSAT & 1-to-1 dual checks."""
    # Unauthenticated -> 401
    assert (await async_client.get("/api/v1/shifts/open")).status_code == 401
    assert (await async_client.get("/api/v1/swap-requests")).status_code == 401

    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    maja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["maja"])
    sofie_id = _lookup_employee_id(db_schema, DEMO_EMAILS["sofie"])  # NYANSAT only

    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    # Choose two consecutive open weekdays far enough ahead to avoid seeded shifts
    day1 = _next_open_weekday(65)
    while day1.weekday() >= 4 or is_closed_danish_holiday(day1 + timedelta(days=1)):
        day1 += timedelta(days=1)
    day2 = day1 + timedelta(days=1)

    sched = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "US10 Smart Filter Test",
                "start_date": day1.isoformat(),
                "end_date": day2.isoformat(),
            },
        )
    ).json()
    sched_id = sched["id"]

    # Day 1:
    # - Anna (keyholder): 10:00-19:00 (sole opening+closing keyholder)
    # - Maja (ERFAREN): 15:00-23:00 (ends 23:00 -> violates 11h rest for Day 2 09:30 shift!)
    anna_day1 = (
        await manager_client.post(
            f"/api/v1/schedules/{sched_id}/shifts",
            json={
                "shift_type_id": shift_types["AABNEVAGT"],
                "employee_id": str(anna_id),
                "starts_at": _cph_iso(day1, 10, 0),
                "ends_at": _cph_iso(day1, 19, 0),
                "break_minutes": 30,
            },
        )
    ).json()
    assert (
        await manager_client.post(
            f"/api/v1/schedules/{sched_id}/shifts",
            json={
                "shift_type_id": shift_types["LUKKEVAGT"],
                "employee_id": str(maja_id),
                "starts_at": _cph_iso(day1, 15, 0),
                "ends_at": _cph_iso(day1, 23, 0),
                "break_minutes": 30,
            },
        )
    ).status_code == 201

    # Day 2:
    # - Jasmina (keyholder): 09:30-14:30 (covers opening keyholder + supervises)
    # - Anna (keyholder): 14:00-19:00 (covers closing keyholder)
    # - Freja (ERFAREN): 10:00-15:00 (floor shift)
    jasmina_day2 = (
        await manager_client.post(
            f"/api/v1/schedules/{sched_id}/shifts",
            json={
                "shift_type_id": shift_types["AABNEVAGT"],
                "employee_id": str(jasmina_id),
                "starts_at": _cph_iso(day2, 9, 30),
                "ends_at": _cph_iso(day2, 14, 30),
                "break_minutes": 0,
            },
        )
    ).json()
    assert (
        await manager_client.post(
            f"/api/v1/schedules/{sched_id}/shifts",
            json={
                "shift_type_id": shift_types["LUKKEVAGT"],
                "employee_id": str(anna_id),
                "starts_at": _cph_iso(day2, 14, 0),
                "ends_at": _cph_iso(day2, 19, 0),
                "break_minutes": 0,
            },
        )
    ).status_code == 201
    freja_day2 = (
        await manager_client.post(
            f"/api/v1/schedules/{sched_id}/shifts",
            json={
                "shift_type_id": shift_types["MELLEMVAGT"],
                "employee_id": str(freja_id),
                "starts_at": _cph_iso(day2, 10, 0),
                "ends_at": _cph_iso(day2, 15, 0),
                "break_minutes": 0,
            },
        )
    ).json()
    pub = await manager_client.post(f"/api/v1/schedules/{sched_id}/publish")
    assert pub.status_code == 200

    # 1. KEYHOLDER + NYANSAT check on Anna's sole Day 1 keyholder shift:
    #    Jasmina (keyholder) is eligible; Freja (no keyholder) & Sofie (NYANSAT, no keyholder)
    #    are ineligible with Danish reasons.
    el_day1 = await manager_client.get(
        f"/api/v1/shifts/{anna_day1['id']}/eligible-colleagues"
    )
    assert el_day1.status_code == 200
    by_emp1 = {item["employee"]["id"]: item for item in el_day1.json()}
    assert by_emp1[str(jasmina_id)]["is_eligible"] is True
    assert by_emp1[str(freja_id)]["is_eligible"] is False
    assert any(
        "åbne-/lukkeansvarlig" in r.lower()
        for r in by_emp1[str(freja_id)]["ineligible_reasons_da"]
    )
    assert by_emp1[str(sofie_id)]["is_eligible"] is False
    assert any(
        "nyansat" in r.lower() or "åbne-/lukkeansvarlig" in r.lower()
        for r in by_emp1[str(sofie_id)]["ineligible_reasons_da"]
    )

    # 2. REST_11H check on Jasmina's Day 2 09:30 shift:
    #    Maja ended 23:00 on Day 1 (10h30m rest < 11h) -> ineligible with 11-timers hvile reason!
    async with _make_client_for(
        started_app, db_schema, test_settings, DEMO_EMAILS["jasmina"]
    ) as jasmina_client:
        el_day2 = await jasmina_client.get(
            f"/api/v1/shifts/{jasmina_day2['id']}/eligible-colleagues"
        )
        assert el_day2.status_code == 200
        by_emp2 = {item["employee"]["id"]: item for item in el_day2.json()}
        assert by_emp2[str(maja_id)]["is_eligible"] is False
        assert any(
            "11" in r and "hvile" in r.lower()
            for r in by_emp2[str(maja_id)]["ineligible_reasons_da"]
        )

    # 3. 1-to-1 dual-employee validation:
    #    Freja tries to swap Freja Day 2 (10-15) with Anna Day 1 (10-19 sole keyholder):
    #    Anna can take Freja's shift, but Freja CANNOT take Anna's sole keyholder shift!
    el_1to1 = await employee_client.get(
        f"/api/v1/shifts/{freja_day2['id']}/eligible-colleagues",
        params={"counter_shift_id": anna_day1["id"]},
    )
    assert el_1to1.status_code == 200
    cand_list = el_1to1.json()
    assert len(cand_list) == 1
    assert cand_list[0]["employee"]["id"] == str(anna_id)
    assert cand_list[0]["is_eligible"] is False
    assert any(
        "åbne-/lukkeansvarlig" in r.lower()
        for r in cand_list[0]["ineligible_reasons_da"]
    )

    # Submitting that ineligible 1-to-1 swap MUST be blocked with 409 Conflict
    blocked_1to1 = await employee_client.post(
        "/api/v1/swap-requests",
        json={
            "request_type": "DIRECT_SWAP_1_TO_1",
            "source_shift_id": freja_day2["id"],
            "counter_shift_id": anna_day1["id"],
            "target_employee_id": str(anna_id),
        },
    )
    assert blocked_1to1.status_code == 409
    assert blocked_1to1.json()["code"] == "COMPLIANCE_VIOLATION"

    # 4. Compliant 1-to-1 swap on a clean third day:
    #    Freja Day 2 (10-15, ERFAREN) <-> Maja Day 3 (11-16, ERFAREN) while Anna covers keyholder
    day3 = _next_open_weekday(76)
    sched3 = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "US10 Compliant 1to1 Day3",
                "start_date": day3.isoformat(),
                "end_date": day3.isoformat(),
            },
        )
    ).json()
    assert (
        await manager_client.post(
            f"/api/v1/schedules/{sched3['id']}/shifts",
            json={
                "shift_type_id": shift_types["AABNEVAGT"],
                "employee_id": str(anna_id),
                "starts_at": _cph_iso(day3, 10, 0),
                "ends_at": _cph_iso(day3, 19, 0),
                "break_minutes": 30,
            },
        )
    ).status_code == 201
    maja_day3 = (
        await manager_client.post(
            f"/api/v1/schedules/{sched3['id']}/shifts",
            json={
                "shift_type_id": shift_types["MELLEMVAGT"],
                "employee_id": str(maja_id),
                "starts_at": _cph_iso(day3, 11, 0),
                "ends_at": _cph_iso(day3, 16, 0),
                "break_minutes": 0,
            },
        )
    ).json()
    assert (
        await manager_client.post(f"/api/v1/schedules/{sched3['id']}/publish")
    ).status_code == 200

    ok_1to1_check = await employee_client.get(
        f"/api/v1/shifts/{freja_day2['id']}/eligible-colleagues",
        params={"counter_shift_id": maja_day3["id"]},
    )
    assert ok_1to1_check.status_code == 200
    assert ok_1to1_check.json()[0]["is_eligible"] is True

    created_1to1 = await employee_client.post(
        "/api/v1/swap-requests",
        json={
            "request_type": "DIRECT_SWAP_1_TO_1",
            "source_shift_id": freja_day2["id"],
            "counter_shift_id": maja_day3["id"],
            "note": "Kan vi bytte vagt?",
        },
    )
    assert created_1to1.status_code == 201
    swap_1to1 = created_1to1.json()
    assert swap_1to1["request_type"] == "DIRECT_SWAP_1_TO_1"
    assert swap_1to1["status"] == "AFVENTER_KOLLEGA"
    assert swap_1to1["target_employee_id"] == str(maja_id)


@pytest.mark.asyncio
async def test_us10_open_shift_claim_409_colleague_response_cancel_and_schedule_immutability(
    started_app: object,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
    test_settings: Settings,
) -> None:
    """US-10: Post open, ineligible claim 409, accept/decline/cancel, schedule immutable."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    sofie_id = _lookup_employee_id(db_schema, DEMO_EMAILS["sofie"])

    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    day = _next_open_weekday(72)
    sched = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "US10 Open & Lifecycle",
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
            },
        )
    ).json()
    sched_id = sched["id"]

    # Anna covers full day as keyholder (10-19); Freja works 11-16
    anna_shift = (
        await manager_client.post(
            f"/api/v1/schedules/{sched_id}/shifts",
            json={
                "shift_type_id": shift_types["AABNEVAGT"],
                "employee_id": str(anna_id),
                "starts_at": _cph_iso(day, 10, 0),
                "ends_at": _cph_iso(day, 19, 0),
                "break_minutes": 30,
            },
        )
    ).json()
    freja_shift = (
        await manager_client.post(
            f"/api/v1/schedules/{sched_id}/shifts",
            json={
                "shift_type_id": shift_types["MELLEMVAGT"],
                "employee_id": str(freja_id),
                "starts_at": _cph_iso(day, 11, 0),
                "ends_at": _cph_iso(day, 16, 0),
                "break_minutes": 0,
            },
        )
    ).json()
    assert (await manager_client.post(f"/api/v1/schedules/{sched_id}/publish")).status_code == 200

    # Non-owner gets 403 trying to post Anna's shift open
    assert (
        await employee_client.post(f"/api/v1/shifts/{anna_shift['id']}/post-open")
    ).status_code == 403

    # Anna posts her sole keyholder shift open -> Sofie (NYANSAT) cannot claim it (409)
    post_anna = await manager_client.post(f"/api/v1/shifts/{anna_shift['id']}/post-open")
    assert post_anna.status_code == 200
    assert post_anna.json()["open_status"] == "LEDIG_VAGT"

    async with _make_client_for(
        started_app, db_schema, test_settings, DEMO_EMAILS["sofie"]
    ) as sofie_client:
        open_for_sofie = await sofie_client.get("/api/v1/shifts/open")
        assert open_for_sofie.status_code == 200
        anna_open_entry = next(
            item for item in open_for_sofie.json() if item["shift"]["id"] == anna_shift["id"]
        )
        assert anna_open_entry["is_eligible"] is False
        assert len(anna_open_entry["ineligible_reasons_da"]) >= 1

        bad_claim = await sofie_client.post(
            "/api/v1/swap-requests",
            json={
                "request_type": "OPEN_SHIFT_CLAIM",
                "source_shift_id": anna_shift["id"],
            },
        )
        assert bad_claim.status_code == 409
        assert bad_claim.json()["code"] == "COMPLIANCE_VIOLATION"

    # Eligible Jasmina (keyholder) claims Anna's open shift -> AFVENTER_CHEF, expires at shift start
    async with _make_client_for(
        started_app, db_schema, test_settings, DEMO_EMAILS["jasmina"]
    ) as jasmina_client:
        open_for_jasmina = await jasmina_client.get("/api/v1/shifts/open")
        assert open_for_jasmina.status_code == 200
        entry_j = next(
            item for item in open_for_jasmina.json() if item["shift"]["id"] == anna_shift["id"]
        )
        assert entry_j["is_eligible"] is True

        claim_res = await jasmina_client.post(
            "/api/v1/swap-requests",
            json={
                "request_type": "OPEN_SHIFT_CLAIM",
                "source_shift_id": anna_shift["id"],
                "note": "Jeg tager gerne åbnevagten!",
            },
        )
        assert claim_res.status_code == 201
        claim = claim_res.json()
        assert claim["status"] == "AFVENTER_CHEF"
        assert claim["requester_id"] == str(jasmina_id)
        assert claim["target_employee_id"] == str(jasmina_id)
        assert datetime.fromisoformat(claim["expires_at"]) == datetime.fromisoformat(
            anna_shift["starts_at"]
        )

        # Published schedule MUST remain unchanged prior to manager approval
        sched_detail = (await manager_client.get(f"/api/v1/schedules/{sched_id}")).json()
        anna_after = next(s for s in sched_detail["shifts"] if s["id"] == anna_shift["id"])
        assert anna_after["employee"]["id"] == str(anna_id)

        # Direct handover flow: Freja -> Jasmina (AFVENTER_KOLLEGA -> AFVENTER_CHEF -> ANNULLERET)
        handover_res = await employee_client.post(
            "/api/v1/swap-requests",
            json={
                "request_type": "DIRECT_HANDOVER",
                "source_shift_id": freja_shift["id"],
                "target_employee_id": str(jasmina_id),
                "note": "CBS eksamenslæsning",
            },
        )
        assert handover_res.status_code == 201
        handover = handover_res.json()
        assert handover["status"] == "AFVENTER_KOLLEGA"

        # Non-target (Freja herself) gets 403 on colleague-response
        wrong_resp = await employee_client.post(
            f"/api/v1/swap-requests/{handover['id']}/colleague-response",
            json={"decision": "ACCEPTER"},
        )
        assert wrong_resp.status_code == 403

        # Jasmina accepts -> AFVENTER_CHEF & expires_at updated to shift.starts_at
        acc_res = await jasmina_client.post(
            f"/api/v1/swap-requests/{handover['id']}/colleague-response",
            json={"decision": "ACCEPTER"},
        )
        assert acc_res.status_code == 200
        accepted = acc_res.json()
        assert accepted["status"] == "AFVENTER_CHEF"
        assert accepted["colleague_responded_at"] is not None
        assert datetime.fromisoformat(accepted["expires_at"]) == datetime.fromisoformat(
            freja_shift["starts_at"]
        )

        # Published shift STILL assigned to Freja before manager approval
        with db_schema.uow_factory() as uow:
            still_freja = uow.schedules.get_shift(UUID(freja_shift["id"]))
            assert still_freja is not None
            assert still_freja.employee_id == freja_id

        # Non-requester (Jasmina) gets 403 on cancel
        assert (
            await jasmina_client.post(f"/api/v1/swap-requests/{handover['id']}/cancel")
        ).status_code == 403

        # Requester (Freja) cancels -> ANNULLERET
        cancel_res = await employee_client.post(
            f"/api/v1/swap-requests/{handover['id']}/cancel"
        )
        assert cancel_res.status_code == 200
        assert cancel_res.json()["status"] == "ANNULLERET"

        # Re-cancelling an already finalised swap -> 409
        assert (
            await employee_client.post(f"/api/v1/swap-requests/{handover['id']}/cancel")
        ).status_code == 409

        # Direct handover decline flow: Freja -> Sofie -> AFVIST_KOLLEGA
        handover2 = (
            await employee_client.post(
                "/api/v1/swap-requests",
                json={
                    "request_type": "DIRECT_HANDOVER",
                    "source_shift_id": freja_shift["id"],
                    "target_employee_id": str(sofie_id),
                },
            )
        ).json()
        async with _make_client_for(
            started_app, db_schema, test_settings, DEMO_EMAILS["sofie"]
        ) as sofie_client:
            dec_res = await sofie_client.post(
                f"/api/v1/swap-requests/{handover2['id']}/colleague-response",
                json={"decision": "AFVIS"},
            )
            assert dec_res.status_code == 200
            assert dec_res.json()["status"] == "AFVIST_KOLLEGA"


@pytest.mark.asyncio
async def test_us10_distinct_auto_expiry_colleague_vs_manager(
    started_app: object,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
    test_settings: Settings,
) -> None:
    """US-10: AFVENTER_KOLLEGA expires at min(24h, start-2h); AFVENTER_CHEF at shift.starts_at."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])

    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    # Far shift (> 26h away): colleague expires_at should be created_at + 24h
    far_day = _next_open_weekday(80)
    far_sched = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "US10 Expiry Far",
                "start_date": far_day.isoformat(),
                "end_date": far_day.isoformat(),
            },
        )
    ).json()
    assert (
        await manager_client.post(
            f"/api/v1/schedules/{far_sched['id']}/shifts",
            json={
                "shift_type_id": shift_types["AABNEVAGT"],
                "employee_id": str(anna_id),
                "starts_at": _cph_iso(far_day, 10, 0),
                "ends_at": _cph_iso(far_day, 19, 0),
                "break_minutes": 30,
            },
        )
    ).status_code == 201
    far_freja = (
        await manager_client.post(
            f"/api/v1/schedules/{far_sched['id']}/shifts",
            json={
                "shift_type_id": shift_types["MELLEMVAGT"],
                "employee_id": str(freja_id),
                "starts_at": _cph_iso(far_day, 11, 0),
                "ends_at": _cph_iso(far_day, 16, 0),
                "break_minutes": 0,
            },
        )
    ).json()
    assert (
        await manager_client.post(f"/api/v1/schedules/{far_sched['id']}/publish")
    ).status_code == 200

    # Near shift (~6 hours from now): colleague expires_at MUST be shift.starts_at - 2h (< 24h)
    # Create a dedicated free colleague so seeded shifts on today's date never cause a conflict.
    create_free_emp = await manager_client.post(
        "/api/v1/employees",
        json={
            "full_name": "Clara Vikar",
            "email": "clara.vikar@bodyshift.dk",
            "role": "BUTIKSMEDARBEJDER",
            "contract_weekly_hours": 15.0,
            "hourly_wage_dkk": 155.0,
            "competencies": ["ERFAREN", "AABNE_LUKKEANSVARLIG"],
        },
    )
    assert create_free_emp.status_code == 201
    free_emp_id = UUID(create_free_emp.json()["employee"]["id"])

    now_utc = datetime.now(UTC).replace(microsecond=0)
    near_start = now_utc + timedelta(hours=6)
    near_end = near_start + timedelta(hours=4)
    near_local_day = near_start.astimezone(CPH).date()

    with db_schema.uow_factory() as uow:
        near_sched = uow.schedules.create_schedule(
            name="US10 Expiry Near",
            start_date=near_local_day,
            end_date=near_local_day,
            status="UDGIVET",
        )
        # Ensure keyholder & no supervision issues by placing Anna on overlapping shift
        uow.schedules.create_shift(
            schedule_id=near_sched.id,
            shift_type_id=UUID(shift_types["AABNEVAGT"]),
            employee_id=anna_id,
            local_date=near_local_day,
            starts_at=datetime.combine(
                near_local_day, datetime.min.time(), tzinfo=CPH
            ).replace(hour=0, minute=0).astimezone(UTC),
            ends_at=datetime.combine(
                near_local_day, datetime.min.time(), tzinfo=CPH
            ).replace(hour=23, minute=55).astimezone(UTC),
            break_minutes=30,
        )
        near_shift = uow.schedules.create_shift(
            schedule_id=near_sched.id,
            shift_type_id=UUID(shift_types["MELLEMVAGT"]),
            employee_id=freja_id,
            local_date=near_local_day,
            starts_at=near_start,
            ends_at=near_end,
            break_minutes=0,
        )

    # 1. Verify far handover expires ~24h after creation
    far_swap = (
        await employee_client.post(
            "/api/v1/swap-requests",
            json={
                "request_type": "DIRECT_HANDOVER",
                "source_shift_id": far_freja["id"],
                "target_employee_id": str(jasmina_id),
            },
        )
    ).json()
    far_exp = datetime.fromisoformat(far_swap["expires_at"])
    far_created = datetime.fromisoformat(far_swap["created_at"])
    assert (
        timedelta(hours=23, minutes=59)
        <= (far_exp - far_created)
        <= timedelta(hours=24, minutes=1)
    )

    # 2. Verify near handover expires at shift.starts_at - 2h (strictly < 24h)
    near_swap_res = await employee_client.post(
        "/api/v1/swap-requests",
        json={
            "request_type": "DIRECT_HANDOVER",
            "source_shift_id": str(near_shift.id),
            "target_employee_id": str(free_emp_id),
        },
    )
    assert near_swap_res.status_code == 201
    near_swap = near_swap_res.json()
    assert datetime.fromisoformat(near_swap["expires_at"]) == near_start - timedelta(hours=2)

    # 3. Also create an AFVENTER_CHEF open-shift claim on far_freja
    assert (
        await employee_client.post(f"/api/v1/shifts/{far_freja['id']}/post-open")
    ).status_code == 200
    async with _make_client_for(
        started_app, db_schema, test_settings, DEMO_EMAILS["jasmina"]
    ) as jasmina_client:
        mgr_pending_res = await jasmina_client.post(
            "/api/v1/swap-requests",
            json={
                "request_type": "OPEN_SHIFT_CLAIM",
                "source_shift_id": far_freja["id"],
            },
        )
        assert mgr_pending_res.status_code == 201
        mgr_pending = mgr_pending_res.json()
        assert mgr_pending["status"] == "AFVENTER_CHEF"
        assert datetime.fromisoformat(mgr_pending["expires_at"]) == datetime.fromisoformat(
            far_freja["starts_at"]
        )

        # Backdate both expires_at timestamps into the past to verify lazy UDLOEBET expiry
        past_ts = datetime.now(UTC) - timedelta(minutes=5)
        with db_schema.uow_factory() as uow:
            uow.swaps.update_status(
                UUID(far_swap["id"]), status="AFVENTER_KOLLEGA", expires_at=past_ts
            )
            uow.swaps.update_status(
                UUID(mgr_pending["id"]), status="AFVENTER_CHEF", expires_at=past_ts
            )

        # Listing triggers lazy expiry -> both transition to UDLOEBET
        list_res = await manager_client.get("/api/v1/swap-requests")
        assert list_res.status_code == 200
        by_id = {item["id"]: item for item in list_res.json()}
        assert by_id[far_swap["id"]]["status"] == "UDLOEBET"
        assert by_id[mgr_pending["id"]]["status"] == "UDLOEBET"

        # Attempting to accept an expired request -> 409 SWAP_EXPIRED
        late_accept = await jasmina_client.post(
            f"/api/v1/swap-requests/{far_swap['id']}/colleague-response",
            json={"decision": "ACCEPTER"},
        )
        assert late_accept.status_code == 409
        assert late_accept.json()["code"] == "SWAP_EXPIRED"


@pytest.mark.asyncio
async def test_us11_manager_approval_1to1_open_claim_competing_cancel_and_ics_tombstones(
    started_app: object,
    async_client: httpx.AsyncClient,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
    test_settings: Settings,
) -> None:
    """US-11: 1-click approval atomicity (1-to-1 + open claim), competing cancel & .ics sync."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    maja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["maja"])
    sofie_id = _lookup_employee_id(db_schema, DEMO_EMAILS["sofie"])

    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    day1 = _next_open_weekday(90)
    while day1.weekday() >= 4 or is_closed_danish_holiday(day1 + timedelta(days=1)):
        day1 += timedelta(days=1)
    day2 = day1 + timedelta(days=1)

    sched = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "US11 Approval Atomicity",
                "start_date": day1.isoformat(),
                "end_date": day2.isoformat(),
            },
        )
    ).json()
    sched_id = sched["id"]

    # Anna covers keyholder on both days; Freja works Day 1 (11-16); Maja works Day 2 (11-16)
    for d in (day1, day2):
        assert (
            await manager_client.post(
                f"/api/v1/schedules/{sched_id}/shifts",
                json={
                    "shift_type_id": shift_types["AABNEVAGT"],
                    "employee_id": str(anna_id),
                    "starts_at": _cph_iso(d, 10, 0),
                    "ends_at": _cph_iso(d, 19, 0),
                    "break_minutes": 30,
                },
            )
        ).status_code == 201

    freja_d1 = (
        await manager_client.post(
            f"/api/v1/schedules/{sched_id}/shifts",
            json={
                "shift_type_id": shift_types["MELLEMVAGT"],
                "employee_id": str(freja_id),
                "starts_at": _cph_iso(day1, 11, 0),
                "ends_at": _cph_iso(day1, 16, 0),
                "break_minutes": 0,
            },
        )
    ).json()
    maja_d2 = (
        await manager_client.post(
            f"/api/v1/schedules/{sched_id}/shifts",
            json={
                "shift_type_id": shift_types["MELLEMVAGT"],
                "employee_id": str(maja_id),
                "starts_at": _cph_iso(day2, 11, 0),
                "ends_at": _cph_iso(day2, 16, 0),
                "break_minutes": 0,
            },
        )
    ).json()
    assert (await manager_client.post(f"/api/v1/schedules/{sched_id}/publish")).status_code == 200

    async with (
        _make_client_for(started_app, db_schema, test_settings, DEMO_EMAILS["maja"]) as maja_client,
        _make_client_for(
            started_app, db_schema, test_settings, DEMO_EMAILS["jasmina"]
        ) as jasmina_client,
        _make_client_for(
            started_app, db_schema, test_settings, DEMO_EMAILS["sofie"]
        ) as sofie_client,
    ):
        freja_cal_token = (await employee_client.get("/api/v1/calendar/token")).json()[
            "calendar_token"
        ]
        maja_cal_token = (await maja_client.get("/api/v1/calendar/token")).json()["calendar_token"]

        # 1. Create a 1-to-1 swap (Freja D1 <-> Maja D2) and competing handover
        swap_1to1 = (
            await employee_client.post(
                "/api/v1/swap-requests",
                json={
                    "request_type": "DIRECT_SWAP_1_TO_1",
                    "source_shift_id": freja_d1["id"],
                    "counter_shift_id": maja_d2["id"],
                    "note": "Bytte mellem dag 1 og dag 2",
                },
            )
        ).json()
        competing_handover = (
            await employee_client.post(
                "/api/v1/swap-requests",
                json={
                    "request_type": "DIRECT_HANDOVER",
                    "source_shift_id": freja_d1["id"],
                    "target_employee_id": str(jasmina_id),
                },
            )
        ).json()
        assert competing_handover["status"] == "AFVENTER_KOLLEGA"

        # Maja accepts -> AFVENTER_CHEF
        acc = await maja_client.post(
            f"/api/v1/swap-requests/{swap_1to1['id']}/colleague-response",
            json={"decision": "ACCEPTER"},
        )
        assert acc.status_code == 200
        assert acc.json()["status"] == "AFVENTER_CHEF"

        # Unauthenticated -> 401; non-manager (Freja) -> 403
        assert (
            await async_client.post(
                f"/api/v1/swap-requests/{swap_1to1['id']}/manager-decision",
                json={"decision": "GODKEND"},
            )
        ).status_code == 401
        non_mgr = await employee_client.post(
            f"/api/v1/swap-requests/{swap_1to1['id']}/manager-decision",
            json={"decision": "GODKEND"},
        )
        assert non_mgr.status_code == 403

        # Manager GET /swap-requests shows live compliance_warnings (empty = compliant)
        mgr_list = await manager_client.get("/api/v1/swap-requests")
        assert mgr_list.status_code == 200
        mgr_swap_item = next(x for x in mgr_list.json() if x["id"] == swap_1to1["id"])
        assert mgr_swap_item["compliance_warnings"] == []

        # Manager approves 1-to-1 swap with 1 click -> GODKENDT
        approve_res = await manager_client.post(
            f"/api/v1/swap-requests/{swap_1to1['id']}/manager-decision",
            json={"decision": "GODKEND"},
        )
        assert approve_res.status_code == 200
        approved = approve_res.json()
        assert approved["status"] == "GODKENDT"
        assert approved["reviewed_by"] == str(anna_id)
        assert approved["reviewed_at"] is not None

        # Verify both shifts swapped atomically, version bumped, competing handover ANNULLERET
        with db_schema.uow_factory() as uow:
            d1_after = uow.schedules.get_shift(UUID(freja_d1["id"]))
            d2_after = uow.schedules.get_shift(UUID(maja_d2["id"]))
            assert d1_after is not None and d2_after is not None
            assert d1_after.employee_id == maja_id
            assert d1_after.version == 2
            assert d1_after.open_status == "NONE"
            assert d1_after.is_sick_reported is False
            assert d2_after.employee_id == freja_id
            assert d2_after.version == 2
            assert d2_after.open_status == "NONE"
            assert d2_after.is_sick_reported is False

            comp_after = uow.swaps.get_swap_request(UUID(competing_handover["id"]))
            assert comp_after is not None
            assert comp_after.status == "ANNULLERET"

            # Verify notifications for Freja, Maja (approved) and Jasmina (competing cancelled)
            freja_notifs = uow.notifications.list_for_employee(freja_id)
            maja_notifs = uow.notifications.list_for_employee(maja_id)
            jasmina_notifs = uow.notifications.list_for_employee(jasmina_id)
            assert any("godkendt" in n.title_da.lower() for n in freja_notifs)
            assert any("godkendt" in n.title_da.lower() for n in maja_notifs)
            assert any(
                "annulleret" in n.body_da.lower()
                and "overtaget af en anden kollega" in n.body_da.lower()
                for n in jasmina_notifs
            )

        # Verify .ics tombstones & SEQUENCE updates for BOTH former assignees
        freja_ics = (await async_client.get(f"/api/v1/calendar/{freja_cal_token}.ics")).text
        maja_ics = (await async_client.get(f"/api/v1/calendar/{maja_cal_token}.ics")).text
        assert f"UID:shift-{freja_d1['id']}@bodyshift.local" in freja_ics
        assert "STATUS:CANCELLED" in freja_ics
        assert "SEQUENCE:2" in freja_ics
        assert f"UID:shift-{maja_d2['id']}@bodyshift.local" in freja_ics

        assert f"UID:shift-{maja_d2['id']}@bodyshift.local" in maja_ics
        assert "STATUS:CANCELLED" in maja_ics
        assert "SEQUENCE:2" in maja_ics
        assert f"UID:shift-{freja_d1['id']}@bodyshift.local" in maja_ics

        # 2. Open-shift claim with two competing bidders (Jasmina & Sofie) on Freja's Day 2 shift
        assert (
            await employee_client.post(f"/api/v1/shifts/{maja_d2['id']}/post-open")
        ).status_code == 200

        claim_jasmina = (
            await jasmina_client.post(
                "/api/v1/swap-requests",
                json={
                    "request_type": "OPEN_SHIFT_CLAIM",
                    "source_shift_id": maja_d2["id"],
                },
            )
        ).json()
        claim_sofie = (
            await sofie_client.post(
                "/api/v1/swap-requests",
                json={
                    "request_type": "OPEN_SHIFT_CLAIM",
                    "source_shift_id": maja_d2["id"],
                },
            )
        ).json()
        assert claim_jasmina["status"] == "AFVENTER_CHEF"
        assert claim_sofie["status"] == "AFVENTER_CHEF"

        # Manager approves Jasmina's claim -> Sofie's competing claim auto-cancels to ANNULLERET
        approve_claim = await manager_client.post(
            f"/api/v1/swap-requests/{claim_jasmina['id']}/manager-decision",
            json={"decision": "GODKEND"},
        )
        assert approve_claim.status_code == 200
        assert approve_claim.json()["status"] == "GODKENDT"

        with db_schema.uow_factory() as uow:
            d2_final = uow.schedules.get_shift(UUID(maja_d2["id"]))
            assert d2_final is not None
            assert d2_final.employee_id == jasmina_id
            assert d2_final.open_status == "NONE"
            assert d2_final.version == 3

            sofie_claim_after = uow.swaps.get_swap_request(UUID(claim_sofie["id"]))
            assert sofie_claim_after is not None
            assert sofie_claim_after.status == "ANNULLERET"

            sofie_notifs = uow.notifications.list_for_employee(sofie_id)
            assert any(
                "annulleret – vagten er overtaget af en anden kollega" in n.body_da.lower()
                for n in sofie_notifs
            )

        # Freja's .ics now emits a SEQUENCE:3 STATUS:CANCELLED tombstone for Day 2 shift
        freja_ics_after = (await async_client.get(f"/api/v1/calendar/{freja_cal_token}.ics")).text
        assert "SEQUENCE:3" in freja_ics_after


@pytest.mark.asyncio
async def test_us11_manager_reject_leaves_shift_intact_and_notifies_both(
    started_app: object,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
    test_settings: Settings,
) -> None:
    """US-11: Manager AFVIS sets AFVIST_CHEF, leaves shift unchanged & notifies both employees."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])

    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    day = _next_open_weekday(98)
    sched = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "US11 Reject Flow",
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
            },
        )
    ).json()
    sched_id = sched["id"]

    assert (
        await manager_client.post(
            f"/api/v1/schedules/{sched_id}/shifts",
            json={
                "shift_type_id": shift_types["AABNEVAGT"],
                "employee_id": str(anna_id),
                "starts_at": _cph_iso(day, 10, 0),
                "ends_at": _cph_iso(day, 19, 0),
                "break_minutes": 30,
            },
        )
    ).status_code == 201
    freja_shift = (
        await manager_client.post(
            f"/api/v1/schedules/{sched_id}/shifts",
            json={
                "shift_type_id": shift_types["MELLEMVAGT"],
                "employee_id": str(freja_id),
                "starts_at": _cph_iso(day, 11, 0),
                "ends_at": _cph_iso(day, 16, 0),
                "break_minutes": 0,
            },
        )
    ).json()
    assert (await manager_client.post(f"/api/v1/schedules/{sched_id}/publish")).status_code == 200

    handover = (
        await employee_client.post(
            "/api/v1/swap-requests",
            json={
                "request_type": "DIRECT_HANDOVER",
                "source_shift_id": freja_shift["id"],
                "target_employee_id": str(jasmina_id),
            },
        )
    ).json()

    async with _make_client_for(
        started_app, db_schema, test_settings, DEMO_EMAILS["jasmina"]
    ) as jasmina_client:
        assert (
            await jasmina_client.post(
                f"/api/v1/swap-requests/{handover['id']}/colleague-response",
                json={"decision": "ACCEPTER"},
            )
        ).status_code == 200

    reject_res = await manager_client.post(
        f"/api/v1/swap-requests/{handover['id']}/manager-decision",
        json={"decision": "AFVIS"},
    )
    assert reject_res.status_code == 200
    rejected = reject_res.json()
    assert rejected["status"] == "AFVIST_CHEF"
    assert rejected["reviewed_by"] == str(anna_id)
    assert rejected["reviewed_at"] is not None

    # Shift stays unchanged (owner = Freja, version = 1, zero tombstones)
    with db_schema.uow_factory() as uow:
        shift_after = uow.schedules.get_shift(UUID(freja_shift["id"]))
        assert shift_after is not None
        assert shift_after.employee_id == freja_id
        assert shift_after.version == 1
        assert uow.schedules.list_tombstones_for_employee(freja_id) == []

        freja_notifs = uow.notifications.list_for_employee(freja_id)
        jasmina_notifs = uow.notifications.list_for_employee(jasmina_id)
        assert any("afvist" in n.title_da.lower() for n in freja_notifs)
        assert any("afvist" in n.title_da.lower() for n in jasmina_notifs)

    # Re-deciding an already-finalised request -> 409
    repeat = await manager_client.post(
        f"/api/v1/swap-requests/{handover['id']}/manager-decision",
        json={"decision": "GODKEND"},
    )
    assert repeat.status_code == 409


@pytest.mark.asyncio
async def test_us11_manager_revalidation_blocks_interim_violation_and_logs_override_audit(
    started_app: object,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
    test_settings: Settings,
) -> None:
    """US-11: Interim rule break blocks approval with 409; override logs SWAP_APPROVAL audit."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    maja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["maja"])

    settings_res = await manager_client.get("/api/v1/store-settings")
    shift_types = {st["code"]: st["id"] for st in settings_res.json()["shift_types"]}

    day1 = _next_open_weekday(104)
    while day1.weekday() >= 4 or is_closed_danish_holiday(day1 + timedelta(days=1)):
        day1 += timedelta(days=1)
    day2 = day1 + timedelta(days=1)

    sched = (
        await manager_client.post(
            "/api/v1/schedules",
            json={
                "name": "US11 Interim Rule Break & Override",
                "start_date": day1.isoformat(),
                "end_date": day2.isoformat(),
            },
        )
    ).json()
    sched_id = sched["id"]

    # Anna covers keyholder on both days; Freja works Day 2 09:30-14:30
    for d in (day1, day2):
        assert (
            await manager_client.post(
                f"/api/v1/schedules/{sched_id}/shifts",
                json={
                    "shift_type_id": shift_types["AABNEVAGT"],
                    "employee_id": str(anna_id),
                    "starts_at": _cph_iso(d, 10, 0),
                    "ends_at": _cph_iso(d, 19, 0),
                    "break_minutes": 30,
                },
            )
        ).status_code == 201
    freja_d2 = (
        await manager_client.post(
            f"/api/v1/schedules/{sched_id}/shifts",
            json={
                "shift_type_id": shift_types["MELLEMVAGT"],
                "employee_id": str(freja_id),
                "starts_at": _cph_iso(day2, 9, 30),
                "ends_at": _cph_iso(day2, 14, 30),
                "break_minutes": 0,
            },
        )
    ).json()
    assert (await manager_client.post(f"/api/v1/schedules/{sched_id}/publish")).status_code == 200

    # Compliant handover: Freja -> Maja on Day 2 (Maja is free on Day 1 & Day 2)
    handover = (
        await employee_client.post(
            "/api/v1/swap-requests",
            json={
                "request_type": "DIRECT_HANDOVER",
                "source_shift_id": freja_d2["id"],
                "target_employee_id": str(maja_id),
            },
        )
    ).json()
    async with _make_client_for(
        started_app, db_schema, test_settings, DEMO_EMAILS["maja"]
    ) as maja_client:
        assert (
            await maja_client.post(
                f"/api/v1/swap-requests/{handover['id']}/colleague-response",
                json={"decision": "ACCEPTER"},
            )
        ).status_code == 200

    # Interim edit: Manager schedules Maja late on Day 1 (15:00-23:00 -> only 10h30m rest!)
    assert (
        await manager_client.post(
            f"/api/v1/schedules/{sched_id}/shifts",
            json={
                "shift_type_id": shift_types["LUKKEVAGT"],
                "employee_id": str(maja_id),
                "starts_at": _cph_iso(day1, 15, 0),
                "ends_at": _cph_iso(day1, 23, 0),
                "break_minutes": 30,
            },
        )
    ).status_code == 201

    # Manager GET /swap-requests surfaces live REST_11H blocking warning
    mgr_list = await manager_client.get("/api/v1/swap-requests")
    assert mgr_list.status_code == 200
    pending_item = next(x for x in mgr_list.json() if x["id"] == handover["id"])
    assert any(
        w["rule_code"] == "REST_11H" and w["severity"] == "BLOCKING"
        for w in pending_item["compliance_warnings"]
    )

    # 1-click GODKEND without override -> 409 ComplianceConflictError
    blocked = await manager_client.post(
        f"/api/v1/swap-requests/{handover['id']}/manager-decision",
        json={"decision": "GODKEND"},
    )
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "COMPLIANCE_VIOLATION"
    assert any(w["rule_code"] == "REST_11H" for w in blocked.json()["warnings"])

    # Short override justification -> 422
    short_override = await manager_client.post(
        f"/api/v1/swap-requests/{handover['id']}/manager-decision",
        json={
            "decision": "GODKEND",
            "override": {"override_confirmed": True, "justification": "nej"},
        },
    )
    assert short_override.status_code == 422

    # Valid manager emergency override -> 200 OK & immutable SWAP_APPROVAL audit row
    justification = "Akut bemanding ved sygdom – aftalt direkte med Maja."
    overridden = await manager_client.post(
        f"/api/v1/swap-requests/{handover['id']}/manager-decision",
        json={
            "decision": "GODKEND",
            "override": {
                "override_confirmed": True,
                "justification": justification,
            },
        },
    )
    assert overridden.status_code == 200
    assert overridden.json()["status"] == "GODKENDT"

    with db_schema.uow_factory() as uow:
        shift_after = uow.schedules.get_shift(UUID(freja_d2["id"]))
        assert shift_after is not None
        assert shift_after.employee_id == maja_id
        assert shift_after.version == 2

        overrides = uow.schedules.list_overrides_for_schedule(UUID(sched_id))
        swap_overrides = [
            ov
            for ov in overrides
            if ov.context_type == "SWAP_APPROVAL"
            and ov.swap_request_id == UUID(handover["id"])
        ]
        assert len(swap_overrides) >= 1
        assert any(
            ov.rule_code == "REST_11H"
            and ov.justification == justification
            and ov.manager_id == anna_id
            for ov in swap_overrides
        )
