"""Integration tests for US-01 employee profiles, RBAC, and atomic deactivation (T027).

Verifies:
- Role-tailored GET /api/v1/employees (manager full details vs. GDPR-safe colleague directory)
- Employee creation (201) with all three competencies and Argon2id temporary password
- Employee partial update (PATCH 200) and duplicate email 409 Conflict
- Temporary password reset (200) + must_change_password=True enforcement
- 401 unauthenticated and 403 FORBIDDEN_ROLE / PASSWORD_CHANGE_REQUIRED denials
- 409 Conflict guard blocking deactivation or demotion of the sole active BUTIKSCHEF
- Immediate atomic deactivation revocation (sessions deleted + 401, calendar_token=NULL,
  push_subscriptions deleted, active WebSocket closed with session.revoked + 4401,
  pending swaps cancelled to ANNULLERET, future shifts unassigned, historical shifts &
  time_entries preserved intact).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from bodyshift.business.services.employee_service import verify_password
from bodyshift.config import DEFAULT_SESSION_COOKIE_NAME
from bodyshift.presentation.ws.manager import WS_CLOSE_UNAUTHORIZED
from tests.conftest import DEMO_EMAILS
from tests.conftest import TestDatabaseHandle as DbHandle


def _lookup_employee_id(db_schema: DbHandle, email: str) -> UUID:
    with db_schema.uow_factory() as uow:
        emp = uow.employees.get_by_email(email)
        assert emp is not None, f"Expected seeded employee {email!r}"
        return emp.id


@pytest.mark.asyncio
async def test_list_employees_is_role_tailored_and_gdpr_safe(
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
) -> None:
    """Butikschef sees full employee details; Butiksmedarbejder sees GDPR-safe summaries only."""
    mgr_res = await manager_client.get("/api/v1/employees")
    assert mgr_res.status_code == 200
    mgr_items = mgr_res.json()
    assert len(mgr_items) >= 5
    anna = next(item for item in mgr_items if item["email"] == DEMO_EMAILS["anna"])
    assert anna["role"] == "BUTIKSCHEF"
    assert anna["contract_weekly_hours"] == 37.0
    assert anna["hourly_wage_dkk"] >= 0
    assert "AABNE_LUKKEANSVARLIG" in anna["competencies"]
    assert "phone" not in anna
    assert "phone_number" not in anna
    assert "password_hash" not in anna
    assert "calendar_token" not in anna

    emp_res = await employee_client.get("/api/v1/employees")
    assert emp_res.status_code == 200
    emp_items = emp_res.json()
    assert len(emp_items) >= 5
    allowed_keys = {"id", "full_name", "role", "competencies", "is_active"}
    for colleague in emp_items:
        assert set(colleague.keys()) == allowed_keys
        assert colleague["is_active"] is True
        for forbidden in (
            "email",
            "hourly_wage_dkk",
            "contract_weekly_hours",
            "must_change_password",
            "deactivated_at",
            "phone",
            "phone_number",
            "password_hash",
            "calendar_token",
        ):
            assert forbidden not in colleague


@pytest.mark.asyncio
async def test_employee_crud_temporary_password_and_duplicate_email_409(
    manager_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """Manager can create with all 3 competencies, edit profile, and duplicate email returns 409."""
    create_payload = {
        "full_name": "Clara Holm",
        "email": "Clara.Holm@BodyShift.DK",
        "role": "BUTIKSMEDARBEJDER",
        "contract_weekly_hours": 24.5,
        "hourly_wage_dkk": 162.5,
        "competencies": ["AABNE_LUKKEANSVARLIG", "ERFAREN", "NYANSAT"],
    }
    create_res = await manager_client.post("/api/v1/employees", json=create_payload)
    assert create_res.status_code == 201
    body = create_res.json()
    emp = body["employee"]
    temp_password = body["temporary_password"]

    assert emp["full_name"] == "Clara Holm"
    assert emp["email"] == "clara.holm@bodyshift.dk"
    assert emp["role"] == "BUTIKSMEDARBEJDER"
    assert emp["contract_weekly_hours"] == 24.5
    assert emp["hourly_wage_dkk"] == 162.5
    assert emp["is_active"] is True
    assert emp["must_change_password"] is True
    assert sorted(emp["competencies"]) == ["AABNE_LUKKEANSVARLIG", "ERFAREN", "NYANSAT"]
    assert len(temp_password) >= 12
    assert not any(ch.isspace() for ch in temp_password)

    # Verify Argon2id hash in PostgreSQL matches returned one-time password
    with db_schema.uow_factory() as uow:
        stored = uow.employees.get_by_id(UUID(emp["id"]))
        assert stored is not None
        assert stored.password_hash.startswith("$argon2")
        assert verify_password(temp_password, stored.password_hash)

    # Duplicate email (different casing) -> 409 Conflict
    dup_res = await manager_client.post(
        "/api/v1/employees",
        json={
            **create_payload,
            "full_name": "Anden Clara",
            "email": "CLARA.HOLM@bodyshift.dk",
        },
    )
    assert dup_res.status_code == 409
    assert dup_res.json()["code"] == "DUPLICATE_EMAIL"

    # PATCH updates profile and replaces competencies
    patch_res = await manager_client.patch(
        f"/api/v1/employees/{emp['id']}",
        json={
            "full_name": "Clara Lind Holm",
            "email": "clara.lind@bodyshift.dk",
            "contract_weekly_hours": 30.0,
            "hourly_wage_dkk": 170.0,
            "competencies": ["ERFAREN"],
        },
    )
    assert patch_res.status_code == 200
    updated = patch_res.json()
    assert updated["full_name"] == "Clara Lind Holm"
    assert updated["email"] == "clara.lind@bodyshift.dk"
    assert updated["contract_weekly_hours"] == 30.0
    assert updated["hourly_wage_dkk"] == 170.0
    assert updated["competencies"] == ["ERFAREN"]

    # PATCH with another employee's email -> 409 Conflict
    dup_patch = await manager_client.patch(
        f"/api/v1/employees/{emp['id']}",
        json={"email": DEMO_EMAILS["freja"].upper()},
    )
    assert dup_patch.status_code == 409
    assert dup_patch.json()["code"] == "DUPLICATE_EMAIL"

    # Validation checks: phone field forbidden (extra='forbid'), hours out of range -> 422
    bad_phone = await manager_client.post(
        "/api/v1/employees",
        json={
            **create_payload,
            "email": "new.person@bodyshift.dk",
            "phone": "+4512345678",
        },
    )
    assert bad_phone.status_code == 422

    bad_hours = await manager_client.patch(
        f"/api/v1/employees/{emp['id']}",
        json={"contract_weekly_hours": 50.0},
    )
    assert bad_hours.status_code == 422


@pytest.mark.asyncio
async def test_reset_password_generates_new_temp_password_and_sets_flag(
    manager_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """Manager password reset returns a new one-time password and sets must_change_password=True."""
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])

    reset_res = await manager_client.post(f"/api/v1/employees/{freja_id}/reset-password")
    assert reset_res.status_code == 200
    payload = reset_res.json()
    assert payload["employee_id"] == str(freja_id)
    new_temp_pw = payload["temporary_password"]
    assert len(new_temp_pw) >= 12

    with db_schema.uow_factory() as uow:
        freja = uow.employees.get_by_id(freja_id)
        assert freja is not None
        assert freja.must_change_password is True
        assert verify_password(new_temp_pw, freja.password_hash)
        assert not verify_password(db_schema.seed_password, freja.password_hash)

    # Unknown UUID -> 404
    missing_res = await manager_client.post(f"/api/v1/employees/{uuid4()}/reset-password")
    assert missing_res.status_code == 404


@pytest.mark.asyncio
async def test_rbac_denies_unauthenticated_401_and_employee_mutations_403(
    async_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
    create_employee_session: Callable[..., str],
    started_app: Any,
) -> None:
    """Enforces 401 unauthenticated, 403 FORBIDDEN_ROLE, and 403 PASSWORD_CHANGE_REQUIRED."""
    sofie_id = _lookup_employee_id(db_schema, DEMO_EMAILS["sofie"])

    # Unauthenticated -> 401
    assert (await async_client.get("/api/v1/employees")).status_code == 401
    assert (
        await async_client.post(
            "/api/v1/employees",
            json={
                "full_name": "Uautoriseret Bruger",
                "email": "unauth@bodyshift.dk",
                "role": "BUTIKSMEDARBEJDER",
                "contract_weekly_hours": 15.0,
                "hourly_wage_dkk": 150.0,
                "competencies": [],
            },
        )
    ).status_code == 401
    assert (
        await async_client.patch(f"/api/v1/employees/{sofie_id}", json={"full_name": "Ny"})
    ).status_code == 401
    assert (
        await async_client.post(f"/api/v1/employees/{sofie_id}/deactivate")
    ).status_code == 401
    assert (
        await async_client.post(f"/api/v1/employees/{sofie_id}/reset-password")
    ).status_code == 401

    # Butiksmedarbejder -> 403 FORBIDDEN_ROLE on all staff mutations
    for response in (
        await employee_client.post(
            "/api/v1/employees",
            json={
                "full_name": "Ny Medarbejder",
                "email": "ny@bodyshift.dk",
                "role": "BUTIKSMEDARBEJDER",
                "contract_weekly_hours": 15.0,
                "hourly_wage_dkk": 150.0,
                "competencies": [],
            },
        ),
        await employee_client.patch(
            f"/api/v1/employees/{sofie_id}",
            json={"hourly_wage_dkk": 999.0},
        ),
        await employee_client.post(f"/api/v1/employees/{sofie_id}/deactivate"),
        await employee_client.post(f"/api/v1/employees/{sofie_id}/reset-password"),
    ):
        assert response.status_code == 403
        assert response.json()["code"] == "FORBIDDEN_ROLE"

    # Employee with must_change_password=True -> 403 PASSWORD_CHANGE_REQUIRED
    with db_schema.uow_factory() as uow:
        sofie = uow.employees.get_by_id(sofie_id)
        assert sofie is not None
        uow.employees.set_password_hash(
            sofie_id,
            sofie.password_hash,
            must_change_password=True,
        )
    sofie_token = create_employee_session(sofie_id)
    transport = httpx.ASGITransport(app=started_app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
        cookies={DEFAULT_SESSION_COOKIE_NAME: sofie_token},
    ) as temp_pw_client:
        gated = await temp_pw_client.get("/api/v1/employees")
        assert gated.status_code == 403
        assert gated.json()["code"] == "PASSWORD_CHANGE_REQUIRED"


@pytest.mark.asyncio
async def test_last_active_manager_cannot_be_deactivated_or_demoted(
    manager_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """FR-003: 409 Conflict blocks deactivating or demoting the sole remaining active Butikschef."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])

    # Anna is the sole seeded active BUTIKSCHEF -> deactivation blocked with 409
    block_deact = await manager_client.post(f"/api/v1/employees/{anna_id}/deactivate")
    assert block_deact.status_code == 409
    assert block_deact.json()["code"] == "LAST_ACTIVE_MANAGER"

    # Demoting Anna to BUTIKSMEDARBEJDER is also blocked with 409
    block_demote = await manager_client.patch(
        f"/api/v1/employees/{anna_id}",
        json={"role": "BUTIKSMEDARBEJDER"},
    )
    assert block_demote.status_code == 409
    assert block_demote.json()["code"] == "LAST_ACTIVE_MANAGER"

    with db_schema.uow_factory() as uow:
        anna = uow.employees.get_by_id(anna_id)
        assert anna is not None
        assert anna.is_active is True
        assert anna.role == "BUTIKSCHEF"

    # Promote Jasmina to BUTIKSCHEF -> now 2 active managers exist -> deactivating Jasmina succeeds
    promote_res = await manager_client.patch(
        f"/api/v1/employees/{jasmina_id}",
        json={"role": "BUTIKSCHEF"},
    )
    assert promote_res.status_code == 200
    assert promote_res.json()["role"] == "BUTIKSCHEF"

    deact_jasmina = await manager_client.post(f"/api/v1/employees/{jasmina_id}/deactivate")
    assert deact_jasmina.status_code == 200
    assert deact_jasmina.json()["is_active"] is False

    # Reset password on deactivated employee is blocked with 409
    reset_deact = await manager_client.post(
        f"/api/v1/employees/{jasmina_id}/reset-password"
    )
    assert reset_deact.status_code == 409
    assert reset_deact.json()["code"] == "EMPLOYEE_DEACTIVATED"


def test_deactivate_employee_atomically_revokes_sessions_ws_ics_swaps_and_future_shifts(
    sync_client: TestClient,
    db_schema: DbHandle,
    create_employee_session: Callable[..., str],
) -> None:
    """FR-003 & SC-005: Deactivation immediately revokes HTTP/WS/.ics/push/swaps & future shifts
    while preserving historical shifts and time_entries intact.
    """
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])

    now = datetime.now(UTC)
    past_start = now - timedelta(days=3, hours=6)
    past_end = now - timedelta(days=3)
    future_start = now + timedelta(days=5, hours=2)
    future_end = now + timedelta(days=5, hours=8)

    # Seed explicit test state for Freja: calendar_token, push_subscription,
    # historical shift + time_entry, future shift, and pending swap_request.
    with db_schema.uow_factory() as uow:
        uow.employees.update_calendar_token(freja_id, "secret-ics-token-freja-test")
        uow.notifications.save_push_subscription(
            freja_id,
            endpoint="https://push.example.test/freja-device",
            p256dh_key="p256dh-test-key",
            auth_key="auth-test-key",
        )
        with uow.conn.cursor() as cur:
            cur.execute("SELECT id FROM schedules LIMIT 1")
            schedule_id = cur.fetchone()["id"]
            cur.execute("SELECT id FROM shift_types LIMIT 1")
            shift_type_id = cur.fetchone()["id"]

            cur.execute(
                """
                INSERT INTO shifts (
                    schedule_id, shift_type_id, employee_id, local_date,
                    starts_at, ends_at, break_minutes, open_status, version
                )
                VALUES (%s, %s, %s, %s, %s, %s, 30, 'NONE', 1)
                RETURNING id
                """,
                (
                    schedule_id,
                    shift_type_id,
                    freja_id,
                    past_start.date(),
                    past_start,
                    past_end,
                ),
            )
            historical_shift_id: UUID = cur.fetchone()["id"]

            cur.execute(
                """
                INSERT INTO time_entries (
                    employee_id, shift_id, pay_period, clock_in_at, clock_out_at,
                    break_minutes, status, approval_source, approved_at
                )
                VALUES (%s, %s, %s, %s, %s, 30, 'GODKENDT', 'AUTO_WITHIN_5M', NOW())
                RETURNING id
                """,
                (
                    freja_id,
                    historical_shift_id,
                    past_start.strftime("%Y-%m"),
                    past_start,
                    past_end,
                ),
            )
            historical_time_entry_id: UUID = cur.fetchone()["id"]

            cur.execute(
                """
                INSERT INTO shifts (
                    schedule_id, shift_type_id, employee_id, local_date,
                    starts_at, ends_at, break_minutes, open_status, version
                )
                VALUES (%s, %s, %s, %s, %s, %s, 30, 'LEDIG_VAGT', 1)
                RETURNING id
                """,
                (
                    schedule_id,
                    shift_type_id,
                    freja_id,
                    future_start.date(),
                    future_start,
                    future_end,
                ),
            )
            future_shift_id: UUID = cur.fetchone()["id"]

            cur.execute(
                """
                INSERT INTO swap_requests (
                    request_type, source_shift_id, requester_id, target_employee_id,
                    status, expires_at
                )
                VALUES ('DIRECT_HANDOVER', %s, %s, %s, 'AFVENTER_KOLLEGA', %s)
                RETURNING id
                """,
                (future_shift_id, freja_id, jasmina_id, future_start - timedelta(hours=2)),
            )
            pending_swap_id: UUID = cur.fetchone()["id"]

    # Create active sessions for both Anna (manager) and Freja (employee to deactivate)
    anna_token = create_employee_session(anna_id)
    freja_token = create_employee_session(freja_id)

    # Connect Freja's live WebSocket using her session cookie
    sync_client.cookies.set(DEFAULT_SESSION_COOKIE_NAME, freja_token)
    with sync_client.websocket_connect("/ws") as freja_ws:
        freja_ws.send_text("ping")
        assert freja_ws.receive_json()["event"] == "pong"

        # Verify Freja can access authenticated REST endpoint before deactivation
        pre_check = sync_client.get("/api/v1/employees")
        assert pre_check.status_code == 200

        # Manager (Anna) deactivates Freja
        sync_client.cookies.set(DEFAULT_SESSION_COOKIE_NAME, anna_token)
        deact_res = sync_client.post(f"/api/v1/employees/{freja_id}/deactivate")
        assert deact_res.status_code == 200
        deact_body = deact_res.json()
        assert deact_body["is_active"] is False
        assert deact_body["deactivated_at"] is not None

        # Freja's open WebSocket immediately receives `session.revoked` and closes with 4401
        revoked_frame = freja_ws.receive_json()
        assert revoked_frame["event"] == "session.revoked"
        assert "deaktiveret" in revoked_frame["data"]["reason_da"].lower()

        close_frame = freja_ws.receive()
        assert close_frame["type"] == "websocket.close"
        assert close_frame["code"] == WS_CLOSE_UNAUTHORIZED

    # Subsequent HTTP request with Freja's old session cookie immediately returns 401
    sync_client.cookies.set(DEFAULT_SESSION_COOKIE_NAME, freja_token)
    post_check = sync_client.get("/api/v1/employees")
    assert post_check.status_code == 401

    # Verify PostgreSQL SSOT state after atomic deactivation
    with db_schema.uow_factory() as uow:
        freja_after = uow.employees.get_by_id(freja_id)
        assert freja_after is not None
        assert freja_after.is_active is False
        assert freja_after.deactivated_at is not None
        assert freja_after.calendar_token is None

        # Push subscriptions deleted
        assert uow.notifications.list_push_subscriptions(freja_id) == []

        with uow.conn.cursor() as cur:
            # Sessions deleted
            cur.execute("SELECT COUNT(*) AS cnt FROM sessions WHERE employee_id = %s", (freja_id,))
            assert cur.fetchone()["cnt"] == 0

            # Pending swap request cancelled
            cur.execute("SELECT status FROM swap_requests WHERE id = %s", (pending_swap_id,))
            assert cur.fetchone()["status"] == "ANNULLERET"

            # Future shift unassigned & version incremented
            cur.execute(
                "SELECT employee_id, open_status, version FROM shifts WHERE id = %s",
                (future_shift_id,),
            )
            future_row = cur.fetchone()
            assert future_row["employee_id"] is None
            assert future_row["open_status"] == "NONE"
            assert future_row["version"] == 2

            # Historical shift & time entry preserved 100% intact
            cur.execute("SELECT employee_id FROM shifts WHERE id = %s", (historical_shift_id,))
            assert cur.fetchone()["employee_id"] == freja_id

            cur.execute(
                "SELECT employee_id, status FROM time_entries WHERE id = %s",
                (historical_time_entry_id,),
            )
            te_row = cur.fetchone()
            assert te_row["employee_id"] == freja_id
            assert te_row["status"] == "GODKENDT"


# =============================================================================
# US-02 Authentication, Cookie Flags, Mandatory Password Change & Revocation (T032)
# =============================================================================


@pytest.mark.asyncio
async def test_auth_login_cookie_flags_me_and_logout_lifecycle(
    async_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """US-02: /auth/login sets HttpOnly; SameSite=Lax cookie, /auth/me returns own profile,
    and /auth/logout deletes the PostgreSQL session and clears the cookie.
    """
    # Unauthenticated /auth/me and /auth/logout -> 401
    assert (await async_client.get("/api/v1/auth/me")).status_code == 401
    assert (await async_client.post("/api/v1/auth/logout")).status_code == 401

    login_res = await async_client.post(
        "/api/v1/auth/login",
        json={
            "email": DEMO_EMAILS["freja"].upper(),
            "password": db_schema.seed_password,
        },
    )
    assert login_res.status_code == 200
    profile = login_res.json()
    assert profile["email"] == DEMO_EMAILS["freja"]
    assert profile["role"] == "BUTIKSMEDARBEJDER"
    assert profile["contract_weekly_hours"] == 15.0
    assert profile["hourly_wage_dkk"] >= 0
    assert profile["must_change_password"] is False
    assert "password_hash" not in profile
    assert "phone" not in profile

    # Verify HttpOnly and SameSite=Lax cookie attributes on Set-Cookie header
    set_cookie_headers = login_res.headers.get_list("set-cookie")
    session_cookie_header = next(
        (h for h in set_cookie_headers if h.startswith(f"{DEFAULT_SESSION_COOKIE_NAME}=")),
        "",
    )
    assert session_cookie_header, f"Missing session Set-Cookie header: {set_cookie_headers}"
    lower_header = session_cookie_header.lower()
    assert "httponly" in lower_header
    assert "samesite=lax" in lower_header
    assert "path=/" in lower_header

    # /auth/me returns the same authenticated user's profile
    me_res = await async_client.get("/api/v1/auth/me")
    assert me_res.status_code == 200
    assert me_res.json()["id"] == profile["id"]
    assert me_res.json()["email"] == DEMO_EMAILS["freja"]

    # Confirm PostgreSQL session row exists before logout
    freja_id = UUID(profile["id"])
    with db_schema.uow_factory() as uow, uow.conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS cnt FROM sessions WHERE employee_id = %s", (freja_id,))
        assert cur.fetchone()["cnt"] == 1

    # Logout deletes server-side session and clears cookie (204)
    logout_res = await async_client.post("/api/v1/auth/logout")
    assert logout_res.status_code == 204
    logout_cookie_headers = logout_res.headers.get_list("set-cookie")
    assert any(
        DEFAULT_SESSION_COOKIE_NAME in h and ("max-age=0" in h.lower() or "expires=" in h.lower())
        for h in logout_cookie_headers
    )

    with db_schema.uow_factory() as uow, uow.conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS cnt FROM sessions WHERE employee_id = %s", (freja_id,))
        assert cur.fetchone()["cnt"] == 0

    # Subsequent /auth/me fails with 401
    assert (await async_client.get("/api/v1/auth/me")).status_code == 401


@pytest.mark.asyncio
async def test_auth_invalid_credentials_deactivated_login_and_active_session_401_revocation(
    started_app: Any,
    manager_client: httpx.AsyncClient,
    db_schema: DbHandle,
) -> None:
    """US-02 & FR-003: Invalid credentials and deactivated logins return Danish 401 errors,
    and deactivating a logged-in employee immediately invalidates their active /auth/login session.
    """
    transport = httpx.ASGITransport(app=started_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Unknown email -> 401 with Danish message
        unknown_res = await client.post(
            "/api/v1/auth/login",
            json={"email": "ukendt@bodyshift.dk", "password": db_schema.seed_password},
        )
        assert unknown_res.status_code == 401
        assert unknown_res.json()["code"] == "INVALID_CREDENTIALS"
        assert "forkert" in unknown_res.json()["detail"].lower()

        # Wrong password -> 401 with Danish message
        wrong_pw_res = await client.post(
            "/api/v1/auth/login",
            json={"email": DEMO_EMAILS["sofie"], "password": "HeltForkertPassword99!"},
        )
        assert wrong_pw_res.status_code == 401
        assert wrong_pw_res.json()["code"] == "INVALID_CREDENTIALS"
        assert "forkert" in wrong_pw_res.json()["detail"].lower()

        # Valid login as Sofie establishes active session
        ok_login = await client.post(
            "/api/v1/auth/login",
            json={"email": DEMO_EMAILS["sofie"], "password": db_schema.seed_password},
        )
        assert ok_login.status_code == 200
        sofie_id = ok_login.json()["id"]
        assert (await client.get("/api/v1/auth/me")).status_code == 200

        # Manager deactivates Sofie -> her active session immediately receives 401
        deact_res = await manager_client.post(f"/api/v1/employees/{sofie_id}/deactivate")
        assert deact_res.status_code == 200

        revoked_me = await client.get("/api/v1/auth/me")
        assert revoked_me.status_code == 401

        # Re-attempting login as deactivated Sofie returns clear Danish 401
        deact_login = await client.post(
            "/api/v1/auth/login",
            json={"email": DEMO_EMAILS["sofie"], "password": db_schema.seed_password},
        )
        assert deact_login.status_code == 401
        assert deact_login.json()["code"] == "ACCOUNT_DEACTIVATED"
        assert "deaktiveret" in deact_login.json()["detail"].lower()


@pytest.mark.asyncio
async def test_mandatory_first_login_password_change_gating_validation_and_gdpr_directory(
    started_app: Any,
    manager_client: httpx.AsyncClient,
) -> None:
    """FR-002 & US-02: Temporary password login enforces 403 PASSWORD_CHANGE_REQUIRED until
    changed, rejects whitespace-only/identical passwords with 422, and unlocks GDPR-safe /employees.
    """
    # Manager creates a new employee with a one-time temporary password
    create_res = await manager_client.post(
        "/api/v1/employees",
        json={
            "full_name": "Nanna Kvist",
            "email": "nanna@bodyshift.dk",
            "role": "BUTIKSMEDARBEJDER",
            "contract_weekly_hours": 18.0,
            "hourly_wage_dkk": 158.0,
            "competencies": ["NYANSAT"],
        },
    )
    assert create_res.status_code == 201
    temp_password = create_res.json()["temporary_password"]

    transport = httpx.ASGITransport(app=started_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as nanna_client:
        # Sign in with the temporary password
        login_res = await nanna_client.post(
            "/api/v1/auth/login",
            json={"email": "nanna@bodyshift.dk", "password": temp_password},
        )
        assert login_res.status_code == 200
        assert login_res.json()["must_change_password"] is True

        # /auth/me works while store endpoints are blocked with 403 PASSWORD_CHANGE_REQUIRED
        assert (await nanna_client.get("/api/v1/auth/me")).status_code == 200
        blocked_emp = await nanna_client.get("/api/v1/employees")
        assert blocked_emp.status_code == 403
        assert blocked_emp.json()["code"] == "PASSWORD_CHANGE_REQUIRED"

        blocked_settings = await nanna_client.get("/api/v1/store-settings")
        assert blocked_settings.status_code == 403
        assert blocked_settings.json()["code"] == "PASSWORD_CHANGE_REQUIRED"

        # 422 rejections: whitespace-only, < 8 non-whitespace, short, or identical to temporary pw
        for bad_new_pw in (
            "        ",
            "   abc   ",
            "kort7",
            temp_password,
        ):
            bad_res = await nanna_client.post(
                "/api/v1/auth/change-password",
                json={
                    "current_password": temp_password,
                    "new_password": bad_new_pw,
                },
            )
            assert bad_res.status_code == 422, f"Expected 422 for new_password={bad_new_pw!r}"

        # Wrong current_password -> 401
        wrong_current = await nanna_client.post(
            "/api/v1/auth/change-password",
            json={
                "current_password": "ForkertMidlertidig1!",
                "new_password": "NyPersonligKode2026!",
            },
        )
        assert wrong_current.status_code == 401

        # Valid distinct password clears must_change_password
        new_personal_pw = "NyPersonligKode2026!"
        change_res = await nanna_client.post(
            "/api/v1/auth/change-password",
            json={
                "current_password": temp_password,
                "new_password": new_personal_pw,
            },
        )
        assert change_res.status_code == 200
        assert change_res.json()["must_change_password"] is False

        # Colleague directory is now unlocked and strictly GDPR-safe (zero phone/wage/email)
        colleagues_res = await nanna_client.get("/api/v1/employees")
        assert colleagues_res.status_code == 200
        colleagues = colleagues_res.json()
        assert len(colleagues) >= 6
        for colleague in colleagues:
            assert set(colleague.keys()) == {
                "id",
                "full_name",
                "role",
                "competencies",
                "is_active",
            }
            assert "hourly_wage_dkk" not in colleague
            assert "email" not in colleague
            assert "phone" not in colleague
            assert "phone_number" not in colleague

        # Logout and verify old temporary password fails while new password logs in cleanly
        assert (await nanna_client.post("/api/v1/auth/logout")).status_code == 204
        old_pw_login = await nanna_client.post(
            "/api/v1/auth/login",
            json={"email": "nanna@bodyshift.dk", "password": temp_password},
        )
        assert old_pw_login.status_code == 401

        new_pw_login = await nanna_client.post(
            "/api/v1/auth/login",
            json={"email": "nanna@bodyshift.dk", "password": new_personal_pw},
        )
        assert new_pw_login.status_code == 200
        assert new_pw_login.json()["must_change_password"] is False

