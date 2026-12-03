"""Comprehensive Security, RBAC, GDPR & 503 Resilience Verification Suite (T135).

Mandatory MVP release gate (Constitution Principles IV, V, VII):
1. Complete `401 Unauthorized` matrix across all protected REST endpoints
2. Stage-2a `403 PASSWORD_CHANGE_REQUIRED` gate across HTTP & WebSocket (`4403`)
3. Complete `403 FORBIDDEN_ROLE` matrix for `BUTIKSMEDARBEJDER` across all `BUTIKSCHEF`
   endpoints + cross-employee ownership / draft schedule / 1-to-1 chat isolation
4. WebSocket `/ws` `4401` enforcement & strict rejection of `?token=...` query tokens
5. Instant deactivation revocation across HTTP cookies, live WebSocket (`session.revoked`
   + `4401`), `.ics` calendar feed (`404`), and re-login denial (`401`)
6. GDPR zero-leakage audit (zero password hashes, phone numbers, colleague wages,
   private health notes, colleague time entries, or VAPID private keys in responses)
7. Clean Danish `503 Service Unavailable` (`DATABASE_UNAVAILABLE`) error envelope when
   PostgreSQL is unreachable (zero stack traces, SQL, or DSN leaks)
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bodyshift.config import DEFAULT_SESSION_COOKIE_NAME
from bodyshift.data.db import DataUnavailableError
from tests.conftest import DEMO_EMAILS
from tests.conftest import TestDatabaseHandle as DbHandle

CPH_TZ = ZoneInfo("Europe/Copenhagen")

FORBIDDEN_GDPR_KEYS = frozenset(
    {
        "password_hash",
        "password",
        "phone",
        "phone_number",
        "mobile_phone",
        "telefon",
        "telefonnummer",
        "cpr",
        "cpr_number",
        "token_hash",
        "vapid_private_key",
    }
)


def _walk_keys(payload: Any, path: str = "$") -> list[tuple[str, str]]:
    """Return `(json_path, key)` for every dict key in an arbitrary JSON tree."""
    found: list[tuple[str, str]] = []
    if isinstance(payload, list):
        for idx, item in enumerate(payload):
            found.extend(_walk_keys(item, f"{path}[{idx}]"))
    elif isinstance(payload, dict):
        for key, val in payload.items():
            found.append((f"{path}.{key}", str(key)))
            found.extend(_walk_keys(val, f"{path}.{key}"))
    return found


def _assert_danish_error_envelope(resp: httpx.Response, expected_status: int) -> dict[str, Any]:
    assert resp.status_code == expected_status, (
        f"Expected HTTP {expected_status}, got {resp.status_code}: {resp.text}"
    )
    body = resp.json()
    assert isinstance(body.get("code"), str) and body["code"]
    assert isinstance(body.get("detail"), str) and body["detail"]
    return body


@pytest.mark.asyncio
async def test_complete_401_unauthorized_matrix_and_public_endpoints(
    async_client: httpx.AsyncClient,
) -> None:
    """Every protected endpoint returns 401 Unauthorized without a valid session cookie."""
    fake_id = str(uuid4())

    # Public endpoints work without session cookie
    health = await async_client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "database": "connected"}

    bad_ics = await async_client.get("/api/v1/calendar/nonexistent-secret-token.ics")
    assert bad_ics.status_code == 404

    protected_requests: list[tuple[str, str, dict[str, Any] | None]] = [
        ("GET", "/api/v1/auth/me", None),
        ("POST", "/api/v1/auth/change-password", {"current_password": "a", "new_password": "b"}),
        ("GET", "/api/v1/employees", None),
        ("POST", "/api/v1/employees", {}),
        ("PATCH", f"/api/v1/employees/{fake_id}", {}),
        ("POST", f"/api/v1/employees/{fake_id}/deactivate", None),
        ("POST", f"/api/v1/employees/{fake_id}/reset-password", None),
        ("GET", "/api/v1/store-settings", None),
        ("PUT", "/api/v1/store-settings", {}),
        ("GET", "/api/v1/planning-periods", None),
        ("POST", "/api/v1/planning-periods", {}),
        ("GET", "/api/v1/unavailability", None),
        ("POST", "/api/v1/unavailability", {}),
        ("PATCH", f"/api/v1/unavailability/{fake_id}", {}),
        ("DELETE", f"/api/v1/unavailability/{fake_id}", None),
        ("GET", "/api/v1/schedules", None),
        ("POST", "/api/v1/schedules", {}),
        ("GET", f"/api/v1/schedules/{fake_id}", None),
        ("POST", f"/api/v1/schedules/{fake_id}/shifts", {}),
        ("POST", f"/api/v1/schedules/{fake_id}/validate", None),
        ("POST", f"/api/v1/schedules/{fake_id}/publish", {}),
        ("GET", "/api/v1/shifts/mine", None),
        ("GET", "/api/v1/shifts/open", None),
        ("PATCH", f"/api/v1/shifts/{fake_id}", {}),
        ("DELETE", f"/api/v1/shifts/{fake_id}", None),
        ("GET", f"/api/v1/shifts/{fake_id}/eligible-colleagues", None),
        ("POST", f"/api/v1/shifts/{fake_id}/post-open", None),
        ("GET", "/api/v1/shift-change-confirmations", None),
        ("POST", f"/api/v1/shift-change-confirmations/{fake_id}/respond", {}),
        ("GET", "/api/v1/swap-requests", None),
        ("POST", "/api/v1/swap-requests", {}),
        ("POST", f"/api/v1/swap-requests/{fake_id}/colleague-response", {}),
        ("POST", f"/api/v1/swap-requests/{fake_id}/cancel", None),
        ("POST", f"/api/v1/swap-requests/{fake_id}/manager-decision", {}),
        ("GET", "/api/v1/sick-reports", None),
        ("POST", "/api/v1/sick-reports", {}),
        ("POST", f"/api/v1/sick-reports/{fake_id}/review", {}),
        ("POST", f"/api/v1/sick-reports/{fake_id}/release-shift", None),
        ("GET", "/api/v1/chat/threads", None),
        ("POST", "/api/v1/chat/threads", {}),
        ("GET", f"/api/v1/chat/threads/{fake_id}/messages", None),
        ("POST", f"/api/v1/chat/threads/{fake_id}/messages", {}),
        ("POST", f"/api/v1/chat/threads/{fake_id}/takeover", None),
        ("GET", "/api/v1/announcements", None),
        ("POST", "/api/v1/announcements", {}),
        ("POST", f"/api/v1/announcements/{fake_id}/read", None),
        ("GET", "/api/v1/notifications", None),
        ("POST", f"/api/v1/notifications/{fake_id}/read", None),
        ("GET", "/api/v1/notifications/preferences", None),
        ("PUT", "/api/v1/notifications/preferences", {}),
        ("GET", "/api/v1/notifications/vapid-public-key", None),
        ("POST", "/api/v1/notifications/push-subscriptions", {}),
        ("DELETE", "/api/v1/notifications/push-subscriptions", None),
        ("POST", "/api/v1/notifications/test-push", None),
        ("GET", "/api/v1/time-entries?period=2026-12", None),
        ("POST", "/api/v1/time-entries/clock-in", {}),
        ("POST", f"/api/v1/time-entries/{fake_id}/clock-out", {}),
        ("POST", f"/api/v1/time-entries/{fake_id}/deviation", {}),
        ("POST", f"/api/v1/time-entries/{fake_id}/approve", {}),
        ("GET", "/api/v1/payroll/export?period=2026-12", None),
        ("GET", "/api/v1/calendar/token", None),
        ("POST", "/api/v1/calendar/token", None),
    ]

    for method, url, payload in protected_requests:
        resp = await async_client.request(method, url, json=payload)
        body = _assert_danish_error_envelope(resp, 401)
        assert body["code"] == "UNAUTHORIZED", f"Unexpected code on {method} {url}: {body}"


@pytest.mark.asyncio
async def test_must_change_password_403_gate_across_http_and_websocket(
    async_client: httpx.AsyncClient,
    sync_client: TestClient,
    login_as: Callable[..., Any],
) -> None:
    """New employee with temporary password is blocked with 403 / WS 4403 until changed."""
    await login_as(async_client, DEMO_EMAILS["anna"])
    create_resp = await async_client.post(
        "/api/v1/employees",
        json={
            "full_name": "Ny Medarbejder Test",
            "email": "ny.test@bodyshift.dk",
            "role": "BUTIKSMEDARBEJDER",
            "competencies": ["NYANSAT"],
            "contract_weekly_hours": 15.0,
            "hourly_wage_dkk": 150.0,
        },
    )
    assert create_resp.status_code == 201
    temp_pw = create_resp.json()["temporary_password"]

    token = await login_as(async_client, "ny.test@bodyshift.dk", password=temp_pw)

    # /auth/me remains reachable so frontend can redirect to /skift-adgangskode
    me_resp = await async_client.get("/api/v1/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["must_change_password"] is True

    # Store endpoints are blocked with 403 PASSWORD_CHANGE_REQUIRED
    for url in (
        "/api/v1/employees",
        "/api/v1/shifts/mine",
        "/api/v1/chat/threads",
        "/api/v1/announcements",
        "/api/v1/notifications",
        "/api/v1/time-entries?period=2026-12",
        "/api/v1/calendar/token",
    ):
        resp = await async_client.get(url)
        body = _assert_danish_error_envelope(resp, 403)
        assert body["code"] == "PASSWORD_CHANGE_REQUIRED", f"Wrong code on {url}: {body}"

    # WebSocket handshake closes with 4403
    sync_client.cookies.set(DEFAULT_SESSION_COOKIE_NAME, token)
    with sync_client.websocket_connect("/ws") as ws:
        close_frame = ws.receive()
    assert close_frame["type"] == "websocket.close"
    assert close_frame["code"] == 4403


@pytest.mark.asyncio
async def test_complete_403_rbac_matrix_for_employee_on_manager_endpoints(
    db_schema: DbHandle,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    """BUTIKSMEDARBEJDER receives 403 FORBIDDEN_ROLE on every BUTIKSCHEF-only endpoint."""
    fake_id = str(uuid4())
    await login_as(async_client, DEMO_EMAILS["freja"])

    manager_only_calls: list[tuple[str, str, dict[str, Any] | None]] = [
        (
            "POST",
            "/api/v1/employees",
            {
                "full_name": "Forsøg",
                "email": "forsoeg@bodyshift.dk",
                "role": "BUTIKSMEDARBEJDER",
                "competencies": ["NYANSAT"],
                "contract_weekly_hours": 15.0,
                "hourly_wage_dkk": 150.0,
            },
        ),
        ("PATCH", f"/api/v1/employees/{fake_id}", {"hourly_wage_dkk": 250.0}),
        ("POST", f"/api/v1/employees/{fake_id}/deactivate", None),
        ("POST", f"/api/v1/employees/{fake_id}/reset-password", None),
        (
            "PUT",
            "/api/v1/store-settings",
            {
                "store_name": "Hacked",
                "supplement_evening_dkk": 29.0,
                "supplement_saturday_dkk": 52.0,
                "supplement_sunday_holiday_dkk": 58.0,
            },
        ),
        (
            "POST",
            "/api/v1/planning-periods",
            {
                "name": "Hack",
                "start_date": "2027-01-01",
                "end_date": "2027-01-31",
                "wish_deadline_at": "2026-12-20T22:00:00Z",
            },
        ),
        (
            "POST",
            "/api/v1/schedules",
            {"name": "Hack", "start_date": "2027-01-01", "end_date": "2027-01-07"},
        ),
        (
            "POST",
            f"/api/v1/schedules/{fake_id}/shifts",
            {
                "shift_type_id": fake_id,
                "local_date": "2027-01-04",
                "starts_at": "2027-01-04T09:00:00Z",
                "ends_at": "2027-01-04T15:00:00Z",
                "break_minutes": 30,
            },
        ),
        (
            "PATCH",
            f"/api/v1/shifts/{fake_id}",
            {
                "shift_type_id": fake_id,
                "local_date": "2027-01-04",
                "starts_at": "2027-01-04T09:00:00Z",
                "ends_at": "2027-01-04T15:00:00Z",
                "break_minutes": 30,
                "expected_version": 1,
            },
        ),
        ("DELETE", f"/api/v1/shifts/{fake_id}", None),
        ("POST", f"/api/v1/schedules/{fake_id}/validate", None),
        ("POST", f"/api/v1/schedules/{fake_id}/publish", {}),
        ("POST", f"/api/v1/swap-requests/{fake_id}/manager-decision", {"decision": "GODKEND"}),
        ("POST", f"/api/v1/sick-reports/{fake_id}/review", {"decision": "GODKEND"}),
        ("POST", f"/api/v1/sick-reports/{fake_id}/release-shift", None),
        (
            "POST",
            "/api/v1/announcements",
            {"title": "Ulovligt opslag", "body": "Test", "target_audience": "ALL"},
        ),
        ("POST", f"/api/v1/time-entries/{fake_id}/approve", {"decision": "GODKEND"}),
        ("GET", "/api/v1/payroll/export?period=2026-12", None),
    ]

    for method, url, payload in manager_only_calls:
        resp = await async_client.request(method, url, json=payload)
        body = _assert_danish_error_envelope(resp, 403)
        assert body["code"] == "FORBIDDEN_ROLE", f"Unexpected code on {method} {url}: {body}"

    # Draft schedule visibility isolation (403 FORBIDDEN_DRAFT)
    with db_schema.uow_factory() as uow:
        draft = uow.schedules.create_schedule(
            name="Hemmelig kladde",
            start_date=date(2027, 2, 1),
            end_date=date(2027, 2, 7),
            planning_period_id=None,
        )
    draft_resp = await async_client.get(f"/api/v1/schedules/{draft.id}")
    assert draft_resp.status_code == 403


def test_websocket_4401_and_strict_query_token_rejection(
    sync_client: TestClient,
    create_employee_session: Callable[..., str],
) -> None:
    """`/ws` rejects missing cookies, forged cookies, and forbidden `?token=` query tokens."""
    # 1. No cookie -> 4401
    sync_client.cookies.clear()
    with sync_client.websocket_connect("/ws") as ws:
        close_missing = ws.receive()
    assert close_missing["type"] == "websocket.close"
    assert close_missing["code"] == 4401

    # 2. Valid session token passed via query parameter WITHOUT cookie -> MUST fail with 4401
    valid_token = create_employee_session(DEMO_EMAILS["freja"])
    sync_client.cookies.clear()
    with sync_client.websocket_connect(f"/ws?token={valid_token}") as ws:
        close_query = ws.receive()
    assert close_query["type"] == "websocket.close"
    assert close_query["code"] == 4401

    # 3. Forged cookie -> 4401
    sync_client.cookies.set(DEFAULT_SESSION_COOKIE_NAME, "forged-invalid-session-token")
    with sync_client.websocket_connect("/ws") as ws:
        close_forged = ws.receive()
    assert close_forged["type"] == "websocket.close"
    assert close_forged["code"] == 4401


def test_instant_deactivation_revocation_across_http_ws_and_ics(
    db_schema: DbHandle,
    sync_client: TestClient,
    create_employee_session: Callable[..., str],
) -> None:
    """Deactivating Sofie revokes HTTP cookie, live WebSocket, `.ics` URL, and login instantly."""
    with db_schema.uow_factory() as uow:
        sofie = uow.employees.get_by_email(DEMO_EMAILS["sofie"])
        anna = uow.employees.get_by_email(DEMO_EMAILS["anna"])
        assert sofie is not None and anna is not None
        sofie_id: UUID = sofie.id
        anna_id: UUID = anna.id

    # Login as Sofie on sync_client (HTTP + live WS)
    sofie_login = sync_client.post(
        "/api/v1/auth/login",
        json={"email": DEMO_EMAILS["sofie"], "password": db_schema.seed_password},
    )
    assert sofie_login.status_code == 200
    sofie_token = sync_client.cookies.get(DEFAULT_SESSION_COOKIE_NAME)
    assert sofie_token
    assert sync_client.get("/api/v1/auth/me").status_code == 200

    # Grab Sofie's live .ics subscription token and verify 200 before deactivation
    cal_resp = sync_client.get("/api/v1/calendar/token")
    assert cal_resp.status_code == 200
    sofie_cal_token = cal_resp.json()["calendar_token"]
    ics_before = sync_client.get(f"/api/v1/calendar/{sofie_cal_token}.ics")
    assert ics_before.status_code == 200

    anna_token = create_employee_session(anna_id)

    # Open live WebSocket as Sofie while Anna deactivates her on the same app instance
    sync_client.cookies.set(DEFAULT_SESSION_COOKIE_NAME, sofie_token)
    with sync_client.websocket_connect("/ws") as ws:
        ws.send_text("ping")
        assert ws.receive_json()["event"] == "pong"

        sync_client.cookies.set(DEFAULT_SESSION_COOKIE_NAME, anna_token)
        deact_resp = sync_client.post(f"/api/v1/employees/{sofie_id}/deactivate")
        assert deact_resp.status_code == 200
        assert deact_resp.json()["is_active"] is False

        # Live WS receives `session.revoked` then closes with 4401
        revoked_msg = ws.receive_json()
        assert revoked_msg["event"] == "session.revoked"
        close_frame = ws.receive()
        assert close_frame["type"] == "websocket.close"
        assert close_frame["code"] == 4401

    # Existing HTTP session cookie immediately returns 401
    sync_client.cookies.set(DEFAULT_SESSION_COOKIE_NAME, sofie_token)
    assert sync_client.get("/api/v1/auth/me").status_code == 401
    assert sync_client.get("/api/v1/shifts/mine").status_code == 401

    # `.ics` feed URL is immediately invalidated (404)
    assert sync_client.get(f"/api/v1/calendar/{sofie_cal_token}.ics").status_code == 404

    # Subsequent login attempt rejected with 401
    relogin = sync_client.post(
        "/api/v1/auth/login",
        json={"email": DEMO_EMAILS["sofie"], "password": db_schema.seed_password},
    )
    assert relogin.status_code == 401


@pytest.mark.asyncio
async def test_gdpr_zero_leakage_across_employee_and_manager_endpoints(
    db_schema: DbHandle,
    started_app: FastAPI,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    """Verify zero password hashes, phone numbers, colleague wages, health notes, or VAPID keys."""
    with db_schema.uow_factory() as uow:
        freja = uow.employees.get_by_email(DEMO_EMAILS["freja"])
        jasmina = uow.employees.get_by_email(DEMO_EMAILS["jasmina"])
        assert freja is not None and jasmina is not None

        # Create a private sick report for Jasmina with a sensitive health note
        jasmina_shifts = uow.schedules.list_published_shifts_for_employee(jasmina.id)
        future_shift = next(
            (s for s in jasmina_shifts if s.ends_at > datetime.now(UTC)),
            None,
        )
        if future_shift is None:
            st_id = uow.store_settings.list_shift_types()[0].id
            anna = uow.employees.get_by_email(DEMO_EMAILS["anna"])
            assert anna is not None
            day = date.today() + timedelta(days=5)
            sched = uow.schedules.create_schedule(
                name="GDPR test",
                start_date=day,
                end_date=day,
                planning_period_id=None,
            )
            uow.schedules.update_schedule_status(
                sched.id,
                status="UDGIVET",
                published_by=anna.id,
                published_at=datetime.now(UTC),
            )
            future_shift = uow.schedules.create_shift(
                schedule_id=sched.id,
                shift_type_id=st_id,
                employee_id=jasmina.id,
                local_date=day,
                starts_at=datetime.combine(day, time(10, 0), tzinfo=CPH_TZ).astimezone(UTC),
                ends_at=datetime.combine(day, time(15, 0), tzinfo=CPH_TZ).astimezone(UTC),
                break_minutes=0,
                open_status="NONE",
                notes=None,
            )
        uow.sick_reports.create_sick_report(
            shift_id=future_shift.id,
            employee_id=jasmina.id,
            note="FORTROLIG_HELBREDSNOTE_MIGRÆNE",
            status="AFVENTER_CHEF",
        )

    # Audit responses as BUTIKSMEDARBEJDER (Freja)
    await login_as(async_client, DEMO_EMAILS["freja"])

    # 1. /employees returns ONLY EmployeeColleagueSummary (no wages, emails, or contract hours)
    emp_resp = await async_client.get("/api/v1/employees")
    assert emp_resp.status_code == 200
    emp_list = emp_resp.json()
    assert len(emp_list) >= 5
    for row in emp_list:
        assert "hourly_wage_dkk" not in row
        assert "contract_weekly_hours" not in row
        assert "email" not in row
        assert "calendar_token" not in row

    # 2. Sweep all employee-visible JSON endpoints for forbidden GDPR keys & Jasmina's health note
    endpoints = [
        "/api/v1/auth/me",
        "/api/v1/employees",
        "/api/v1/store-settings",
        "/api/v1/schedules",
        "/api/v1/shifts/mine",
        "/api/v1/shifts/open",
        "/api/v1/swap-requests",
        "/api/v1/sick-reports",
        "/api/v1/chat/threads",
        "/api/v1/announcements",
        "/api/v1/notifications",
        "/api/v1/time-entries?period=2026-12",
    ]
    for url in endpoints:
        resp = await async_client.get(url)
        assert resp.status_code == 200, f"Unexpected status on {url}: {resp.text}"
        assert "FORTROLIG_HELBREDSNOTE_MIGRÆNE" not in resp.text, (
            f"Colleague health note leaked via {url}"
        )
        data = resp.json()
        leaked = [
            f"{jp} ({k})"
            for jp, k in _walk_keys(data)
            if k.lower() in FORBIDDEN_GDPR_KEYS
        ]
        assert leaked == [], f"Forbidden GDPR keys leaked in {url}: {leaked}"

    # 3. Private time_entries strictly belong to Freja
    time_data = (await async_client.get("/api/v1/time-entries?period=2026-12")).json()
    for entry in time_data["entries"]:
        assert entry["employee_id"] == str(freja.id)

    # 4. Personal `.ics` feed contains zero wages, emails, or private notes
    cal_token = (await async_client.get("/api/v1/calendar/token")).json()["calendar_token"]
    ics_text = (await async_client.get(f"/api/v1/calendar/{cal_token}.ics")).text
    assert "FORTROLIG_HELBREDSNOTE_MIGRÆNE" not in ics_text
    assert "hourly_wage" not in ics_text.lower()
    assert "dkk" not in ics_text.lower()

    # 5. Manager `/store-settings` and `/employees` never leak VAPID private key or password hashes
    await login_as(async_client, DEMO_EMAILS["anna"])
    for mgr_url in ("/api/v1/store-settings", "/api/v1/employees"):
        mgr_resp = await async_client.get(mgr_url)
        assert mgr_resp.status_code == 200
        leaked = [
            f"{jp} ({k})"
            for jp, k in _walk_keys(mgr_resp.json())
            if k.lower() in FORBIDDEN_GDPR_KEYS
        ]
        assert leaked == [], f"Forbidden secret keys leaked to manager in {mgr_url}: {leaked}"


@pytest.mark.asyncio
async def test_503_database_unavailable_clean_danish_error(
    started_app: FastAPI,
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When PostgreSQL is unreachable, API returns clean Danish 503 without stack/DSN leaks."""
    await login_as(async_client, DEMO_EMAILS["anna"])

    def _failing_uow() -> Any:
        raise DataUnavailableError(
            "connection refused: postgresql://bodyshift:super_secret_pw@db:5432/bodyshift"
        )

    # 1. Domain endpoint under DB outage -> 503 DATABASE_UNAVAILABLE
    monkeypatch.setattr(started_app.state.time_tracking_service, "_uow_factory", _failing_uow)
    resp = await async_client.get("/api/v1/time-entries?period=2026-12")
    body = _assert_danish_error_envelope(resp, 503)
    assert body["code"] == "DATABASE_UNAVAILABLE"
    assert "super_secret_pw" not in resp.text
    assert "postgresql://" not in resp.text
    assert "Traceback" not in resp.text
    assert "databasen" in body["detail"].lower()

    # 2. Health endpoint under DB outage -> 503 DATABASE_UNAVAILABLE
    monkeypatch.setattr(started_app.state.health_service, "_db_health_probe", lambda: False)
    health_resp = await async_client.get("/api/v1/health")
    health_body = _assert_danish_error_envelope(health_resp, 503)
    assert health_body["code"] == "DATABASE_UNAVAILABLE"
    assert "Traceback" not in health_resp.text
