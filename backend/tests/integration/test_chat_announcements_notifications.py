"""REST & WebSocket integration tests for shift chat & announcements (T092 US-14, T098 US-15).

Covers:
- US-14 (`FR-024`): contextual shift chat header, `403` isolation, WS routing, archive lock,
  and pre-validated open-shift *"Overtag"*.
- US-15 (`FR-025`): dedicated announcement board, audience targeting (`ALL` vs.
  `AABNE_LUKKEANSVARLIG`), non-manager `403` publish denial, targeted `ANNOUNCEMENT`
  notifications + `announcement.published` WS routing isolation, idempotent read receipts,
  and accurate manager `read_by`/`unread_by` rosters (excluding deactivated and
  post-publication hires from `unread_by` while preserving historical receipts and
  late readers in `read_by`).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
import pytest
import pywebpush
from fastapi.testclient import TestClient
from pywebpush import WebPushException

from bodyshift.business.models import NotificationInput
from bodyshift.config import DEFAULT_SESSION_COOKIE_NAME, Settings
from tests.conftest import DEMO_EMAILS
from tests.conftest import TestDatabaseHandle as DbHandle

CPH_TZ = ZoneInfo("Europe/Copenhagen")


def _lookup_employee_id(db_schema: DbHandle, email: str) -> UUID:
    with db_schema.uow_factory() as uow:
        emp = uow.employees.get_by_email(email)
        assert emp is not None, f"Seeded employee missing: {email}"
        return emp.id


def _lookup_shift_type_ids(db_schema: DbHandle) -> dict[str, UUID]:
    with db_schema.uow_factory() as uow:
        return {st.code: st.id for st in uow.store_settings.list_shift_types()}


def _future_non_holiday_monday(weeks_ahead: int = 8) -> date:
    """Pick a future Monday well away from Danish spring/winter holidays."""
    today_cph = datetime.now(CPH_TZ).date()
    days_until_monday = (7 - today_cph.weekday()) % 7 or 7
    candidate = today_cph + timedelta(days=days_until_monday + 7 * weeks_ahead)
    # Avoid Easter/Pinse/Christmas Mondays (if May/Dec/Apr, advance 1 week if needed)
    from bodyshift.business.rules.danish_holidays import is_closed_danish_holiday

    while is_closed_danish_holiday(candidate) or is_closed_danish_holiday(
        candidate + timedelta(days=1)
    ):
        candidate += timedelta(days=7)
    return candidate


def _local_iso(day: date, clock: time) -> str:
    return datetime.combine(day, clock, tzinfo=CPH_TZ).astimezone(UTC).isoformat()


def _create_published_day_with_shifts(
    db_schema: DbHandle,
    *,
    day: date,
    opener_email: str = DEMO_EMAILS["maja"],
    closer_email: str = DEMO_EMAILS["anna"],
    mid_email: str | None = DEMO_EMAILS["freja"],
) -> dict[str, UUID]:
    """Insert a clean published schedule + compliant shifts on `day` directly via UoW."""
    st_ids = _lookup_shift_type_ids(db_schema)
    opener_id = _lookup_employee_id(db_schema, opener_email)
    closer_id = _lookup_employee_id(db_schema, closer_email)
    mid_id = _lookup_employee_id(db_schema, mid_email) if mid_email else None
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])

    with db_schema.uow_factory() as uow:
        sched = uow.schedules.create_schedule(
            name=f"Vagtchat-test {day.isoformat()}",
            start_date=day,
            end_date=day,
            planning_period_id=None,
        )
        uow.schedules.update_schedule_status(
            sched.id,
            status="UDGIVET",
            published_at=datetime.now(UTC) - timedelta(days=1),
            published_by=anna_id,
        )
        opener_shift = uow.schedules.create_shift(
            schedule_id=sched.id,
            shift_type_id=st_ids["AABNEVAGT"],
            employee_id=opener_id,
            local_date=day,
            starts_at=datetime.combine(day, time(9, 45), tzinfo=CPH_TZ).astimezone(UTC),
            ends_at=datetime.combine(day, time(15, 45), tzinfo=CPH_TZ).astimezone(UTC),
            break_minutes=30,
            notes="Åbnevagt med nøglebærer",
        )
        closer_shift = uow.schedules.create_shift(
            schedule_id=sched.id,
            shift_type_id=st_ids["LUKKEVAGT"],
            employee_id=closer_id,
            local_date=day,
            starts_at=datetime.combine(day, time(13, 15), tzinfo=CPH_TZ).astimezone(UTC),
            ends_at=datetime.combine(day, time(19, 15), tzinfo=CPH_TZ).astimezone(UTC),
            break_minutes=30,
            notes="Lukkevagt med nøglebærer",
        )
        result: dict[str, UUID] = {
            "schedule_id": sched.id,
            "opener_shift_id": opener_shift.id,
            "closer_shift_id": closer_shift.id,
        }
        if mid_id is not None:
            mid_shift = uow.schedules.create_shift(
                schedule_id=sched.id,
                shift_type_id=st_ids["MELLEMVAGT"],
                employee_id=mid_id,
                local_date=day,
                starts_at=datetime.combine(day, time(10, 0), tzinfo=CPH_TZ).astimezone(UTC),
                ends_at=datetime.combine(day, time(19, 0), tzinfo=CPH_TZ).astimezone(UTC),
                break_minutes=30,
                notes="Mellemvagt",
            )
            result["mid_shift_id"] = mid_shift.id
        return result


def _drain_until_event(
    ws: Any,
    target_event: str,
    *,
    max_frames: int = 8,
) -> dict[str, Any]:
    for _ in range(max_frames):
        frame = ws.receive_json()
        if frame.get("event") == target_event:
            return frame
    raise AssertionError(f"Did not receive expected WS event {target_event!r}")


@pytest.mark.asyncio
async def test_us14_shift_chat_context_header_access_control_and_archive_lock(
    started_app: Any,
    async_client: httpx.AsyncClient,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
    test_settings: Settings,
    create_employee_session: Callable[..., str],
) -> None:
    """US-14 & FR-024: Unauth 401, context header, 403 isolation, swap access, & 409 archive."""
    dummy_id = "00000000-0000-0000-0000-000000000001"

    # 1. Unauthenticated access -> 401 across all chat endpoints
    assert (await async_client.get("/api/v1/chat/threads")).status_code == 401
    assert (
        await async_client.post(
            "/api/v1/chat/threads",
            json={"thread_type": "SHIFT", "shift_id": dummy_id},
        )
    ).status_code == 401
    assert (
        await async_client.get(f"/api/v1/chat/threads/{dummy_id}/messages")
    ).status_code == 401
    assert (
        await async_client.post(
            f"/api/v1/chat/threads/{dummy_id}/messages",
            json={"body": "Hej"},
        )
    ).status_code == 401
    assert (
        await async_client.post(f"/api/v1/chat/threads/{dummy_id}/takeover")
    ).status_code == 401

    # 2. Provision a published future day with Freja on Mellemvagt (open_status='NONE')
    future_day = _future_non_holiday_monday(weeks_ahead=8)
    created_future = _create_published_day_with_shifts(db_schema, day=future_day)
    freja_shift_id = created_future["mid_shift_id"]

    # Build dedicated clients for Sofie (uninvolved NYANSAT) and Jasmina (swap participant later)
    sofie_token = create_employee_session(DEMO_EMAILS["sofie"])
    jasmina_token = create_employee_session(DEMO_EMAILS["jasmina"])
    transport = httpx.ASGITransport(app=started_app)

    async with (
        httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
            cookies={test_settings.session_cookie_name: sofie_token},
        ) as sofie_client,
        httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
            cookies={test_settings.session_cookie_name: jasmina_token},
        ) as jasmina_client,
    ):
        # 3. Assigned employee (Freja) opens contextual shift thread -> 200 with shift_context
        open_resp = await employee_client.post(
            "/api/v1/chat/threads",
            json={"thread_type": "SHIFT", "shift_id": str(freja_shift_id)},
        )
        assert open_resp.status_code == 200, open_resp.text
        thread = open_resp.json()
        thread_id = thread["id"]
        assert thread["thread_type"] == "SHIFT"
        ctx = thread["shift_context"]
        assert ctx is not None
        assert ctx["shift_id"] == str(freja_shift_id)
        assert ctx["local_date"] == future_day.isoformat()
        assert ctx["shift_type_name_da"] == "Mellemvagt"
        assert ctx["color_hex"].startswith("#")
        assert ctx["open_status"] == "NONE"

        # GDPR-safe members projection (zero wages/phone/email)
        for member in thread["members"]:
            assert "hourly_wage_dkk" not in member
            assert "phone" not in member
            assert "email" not in member

        # Idempotent re-open returns same thread ID
        reopen_resp = await manager_client.post(
            "/api/v1/chat/threads",
            json={"thread_type": "SHIFT", "shift_id": str(freja_shift_id)},
        )
        assert reopen_resp.status_code == 200
        assert reopen_resp.json()["id"] == thread_id

        # Freja posts a message -> 201
        msg_resp = await employee_client.post(
            f"/api/v1/chat/threads/{thread_id}/messages",
            json={"body": "Hej Anna, jeg møder 10 min før til kampagneopstilling."},
        )
        assert msg_resp.status_code == 201, msg_resp.text
        msg_data = msg_resp.json()
        assert msg_data["thread_id"] == thread_id
        assert msg_data["sender_name"] == "Freja Lindholm"
        assert msg_data["message_kind"] == "TEXT"

        # 4. Uninvolved colleague (Sofie) is strictly denied (403) and thread hidden from list
        assert (
            await sofie_client.post(
                "/api/v1/chat/threads",
                json={"thread_type": "SHIFT", "shift_id": str(freja_shift_id)},
            )
        ).status_code == 403
        assert (
            await sofie_client.get(f"/api/v1/chat/threads/{thread_id}/messages")
        ).status_code == 403
        assert (
            await sofie_client.post(
                f"/api/v1/chat/threads/{thread_id}/messages",
                json={"body": "Uautoriseret besked"},
            )
        ).status_code == 403

        sofie_threads = (await sofie_client.get("/api/v1/chat/threads")).json()
        assert all(t["id"] != thread_id for t in sofie_threads)

        # 5. Once Freja creates an active DIRECT_HANDOVER to Jasmina, Jasmina gains access
        jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])
        swap_resp = await employee_client.post(
            "/api/v1/swap-requests",
            json={
                "request_type": "DIRECT_HANDOVER",
                "source_shift_id": str(freja_shift_id),
                "target_employee_id": str(jasmina_id),
                "note": "Kan du tage vagten?",
            },
        )
        assert swap_resp.status_code == 201, swap_resp.text

        j_msgs = await jasmina_client.get(f"/api/v1/chat/threads/{thread_id}/messages")
        assert j_msgs.status_code == 200
        assert len(j_msgs.json()) == 1

        j_post = await jasmina_client.post(
            f"/api/v1/chat/threads/{thread_id}/messages",
            json={"body": "Ja, jeg tager den gerne!"},
        )
        assert j_post.status_code == 201
        assert j_post.json()["sender_name"] == "Jasmina El-Khoury"

        # Sofie is STILL denied (403)
        assert (
            await sofie_client.get(f"/api/v1/chat/threads/{thread_id}/messages")
        ).status_code == 403

        # 6. Takeover on non-open shift returns 409 SHIFT_NOT_OPEN
        non_open_takeover = await jasmina_client.post(
            f"/api/v1/chat/threads/{thread_id}/takeover"
        )
        assert non_open_takeover.status_code == 409
        assert non_open_takeover.json()["code"] == "SHIFT_NOT_OPEN"

        # 7. Completed past shift (ends_at < NOW()) is readable (200) but read-only archive (409)
        past_day = datetime.now(CPH_TZ).date() - timedelta(days=5)
        created_past = _create_published_day_with_shifts(db_schema, day=past_day)
        past_shift_id = created_past["mid_shift_id"]

        past_thread_resp = await employee_client.post(
            "/api/v1/chat/threads",
            json={"thread_type": "SHIFT", "shift_id": str(past_shift_id)},
        )
        assert past_thread_resp.status_code == 200, past_thread_resp.text
        past_thread_id = past_thread_resp.json()["id"]

        # History remains readable for Freja and Butikschef Anna
        assert (
            await employee_client.get(f"/api/v1/chat/threads/{past_thread_id}/messages")
        ).status_code == 200
        assert (
            await manager_client.get(f"/api/v1/chat/threads/{past_thread_id}/messages")
        ).status_code == 200

        # Posting after shift end is blocked with 409 SHIFT_CHAT_ARCHIVED
        archive_post = await employee_client.post(
            f"/api/v1/chat/threads/{past_thread_id}/messages",
            json={"body": "Efterfølgende besked i afsluttet vagt"},
        )
        assert archive_post.status_code == 409
        assert archive_post.json()["code"] == "SHIFT_CHAT_ARCHIVED"
        assert "arkiv" in archive_post.json()["detail"].lower()

        # Uninvolved Sofie still gets 403 (never leaking archive status via 409)
        assert (
            await sofie_client.post(
                f"/api/v1/chat/threads/{past_thread_id}/messages",
                json={"body": "Prøver at skrive i andens arkiv"},
            )
        ).status_code == 403


def test_us14_ws_isolation_realtime_push_and_open_shift_takeover(
    sync_client: TestClient,
    db_schema: DbHandle,
    create_employee_session: Callable[..., str],
) -> None:
    """US-14 WS + Overtag: live push, assigned-shift WS isolation, eligible 201 & ineligible 409."""
    future_day = _future_non_holiday_monday(weeks_ahead=10)
    created = _create_published_day_with_shifts(
        db_schema,
        day=future_day,
        opener_email=DEMO_EMAILS["maja"],
        closer_email=DEMO_EMAILS["anna"],
        mid_email=DEMO_EMAILS["freja"],
    )
    freja_shift_id = created["mid_shift_id"]
    maja_opener_shift_id = created["opener_shift_id"]
    maja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["maja"])
    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])

    anna_token = create_employee_session(DEMO_EMAILS["anna"])
    freja_token = create_employee_session(DEMO_EMAILS["freja"])
    jasmina_token = create_employee_session(DEMO_EMAILS["jasmina"])
    maja_token = create_employee_session(DEMO_EMAILS["maja"])
    sofie_token = create_employee_session(DEMO_EMAILS["sofie"])

    def _cookie_headers(token: str) -> dict[str, str]:
        return {"cookie": f"{DEFAULT_SESSION_COOKIE_NAME}={token}"}

    # 1. Open contextual thread on Freja's assigned non-open shift
    open_private = sync_client.post(
        "/api/v1/chat/threads",
        json={"thread_type": "SHIFT", "shift_id": str(freja_shift_id)},
        headers=_cookie_headers(freja_token),
    )
    assert open_private.status_code == 200, open_private.text
    private_thread_id = open_private.json()["id"]

    # 2. Verify real-time chat.message push + strict WS isolation for uninvolved Sofie
    with (
        sync_client.websocket_connect("/ws", headers=_cookie_headers(anna_token)) as anna_ws,
        sync_client.websocket_connect("/ws", headers=_cookie_headers(freja_token)) as freja_ws,
        sync_client.websocket_connect("/ws", headers=_cookie_headers(sofie_token)) as sofie_ws,
        sync_client.websocket_connect("/ws", headers=_cookie_headers(jasmina_token)) as jasmina_ws,
    ):
        post_private = sync_client.post(
            f"/api/v1/chat/threads/{private_thread_id}/messages",
            json={"body": "Kun til Anna og mig om denne vagt."},
            headers=_cookie_headers(freja_token),
        )
        assert post_private.status_code == 201, post_private.text

        anna_evt = _drain_until_event(anna_ws, "chat.message")
        assert anna_evt["data"]["thread_id"] == private_thread_id
        assert anna_evt["data"]["body"] == "Kun til Anna og mig om denne vagt."
        assert anna_evt["data"]["sender_name"] == "Freja Lindholm"

        freja_evt = _drain_until_event(freja_ws, "chat.message")
        assert freja_evt["data"]["thread_id"] == private_thread_id

        # Sofie MUST NOT receive any chat.message for Freja's assigned non-open shift
        sofie_ws.send_text("ping")
        sofie_next = sofie_ws.receive_json()
        assert sofie_next["event"] == "pong", (
            f"Uninvolved colleague unexpectedly received WS event: {sofie_next}"
        )

        # 3. Maja posts her keyholder Åbnevagt open (`LEDIG_VAGT`)
        post_open_resp = sync_client.post(
            f"/api/v1/shifts/{maja_opener_shift_id}/post-open",
            headers=_cookie_headers(maja_token),
        )
        assert post_open_resp.status_code == 200, post_open_resp.text

        # Open contextual shift thread on Maja's open Åbnevagt -> accessible to all staff
        open_thread_resp = sync_client.post(
            "/api/v1/chat/threads",
            json={"thread_type": "SHIFT", "shift_id": str(maja_opener_shift_id)},
            headers=_cookie_headers(sofie_token),
        )
        assert open_thread_resp.status_code == 200, open_thread_resp.text
        open_thread = open_thread_resp.json()
        open_thread_id = open_thread["id"]
        assert open_thread["shift_context"]["open_status"] == "LEDIG_VAGT"
        assert open_thread["shift_context"]["shift_type_name_da"] == "Åbnevagt"

        # Sofie (NYANSAT) can post a question in the open-shift chat and all active staff get WS
        q_resp = sync_client.post(
            f"/api/v1/chat/threads/{open_thread_id}/messages",
            json={"body": "Kræver denne åbnevagt nøglebærer?"},
            headers=_cookie_headers(sofie_token),
        )
        assert q_resp.status_code == 201, q_resp.text
        j_chat_evt = _drain_until_event(jasmina_ws, "chat.message")
        assert j_chat_evt["data"]["thread_id"] == open_thread_id
        assert j_chat_evt["data"]["body"] == "Kræver denne åbnevagt nøglebærer?"

        # 4. Ineligible colleague (Sofie, NYANSAT) clicks "Overtag" -> 409 ComplianceConflictError
        ineligible_takeover = sync_client.post(
            f"/api/v1/chat/threads/{open_thread_id}/takeover",
            headers=_cookie_headers(sofie_token),
        )
        assert ineligible_takeover.status_code == 409, ineligible_takeover.text
        conflict_body = ineligible_takeover.json()
        assert conflict_body["code"] == "COMPLIANCE_VIOLATION"
        assert any(
            w["rule_code"] == "KEYHOLDER_COVERAGE" for w in conflict_body["warnings"]
        )

        # Verify atomicity: zero orphan SHIFT_TAKEOVER_REQUEST messages or swap_requests created
        msgs_after_409 = sync_client.get(
            f"/api/v1/chat/threads/{open_thread_id}/messages",
            headers=_cookie_headers(sofie_token),
        ).json()
        assert all(m["message_kind"] != "SHIFT_TAKEOVER_REQUEST" for m in msgs_after_409)

        # 5. Eligible colleague (Jasmina, AABNE_LUKKEANSVARLIG) clicks "Overtag" -> 201
        takeover_resp = sync_client.post(
            f"/api/v1/chat/threads/{open_thread_id}/takeover",
            headers=_cookie_headers(jasmina_token),
        )
        assert takeover_resp.status_code == 201, takeover_resp.text
        swap_data = takeover_resp.json()
        assert swap_data["request_type"] == "OPEN_SHIFT_CLAIM"
        assert swap_data["source_shift_id"] == str(maja_opener_shift_id)
        assert swap_data["requester_id"] == str(jasmina_id)
        assert swap_data["target_employee_id"] == str(jasmina_id)
        assert swap_data["status"] == "AFVENTER_CHEF"

        # Verify BOTH swap.updated AND chat.message (SHIFT_TAKEOVER_REQUEST) pushed via WS
        anna_events: list[dict[str, Any]] = []
        has_swap_evt = False
        has_takeover_chat_evt = False
        for _ in range(12):
            frame = anna_ws.receive_json()
            anna_events.append(frame)
            if (
                frame["event"] == "swap.updated"
                and frame["data"].get("swap_id") == swap_data["id"]
            ):
                has_swap_evt = True
            if (
                frame["event"] == "chat.message"
                and frame["data"].get("thread_id") == open_thread_id
                and frame["data"].get("message_kind") == "SHIFT_TAKEOVER_REQUEST"
            ):
                has_takeover_chat_evt = True
            if has_swap_evt and has_takeover_chat_evt:
                break
        assert has_swap_evt, anna_events
        assert has_takeover_chat_evt, anna_events

    # 6. Verify DB invariants: initiated_from_chat_message_id linked & shift owner NOT mutated yet
    with db_schema.uow_factory() as uow:
        swap_row = uow.swaps.get_swap_request(UUID(swap_data["id"]))
        assert swap_row is not None
        assert swap_row.initiated_from_chat_message_id is not None

        messages = uow.chat.list_messages(UUID(open_thread_id))
        takeover_msgs = [m for m in messages if m.message_kind == "SHIFT_TAKEOVER_REQUEST"]
        assert len(takeover_msgs) == 1
        assert takeover_msgs[0].id == swap_row.initiated_from_chat_message_id

        # Published shift owner MUST still be Maja until Butikschef Anna approves (US-14 / FR-020)
        shift_row = uow.schedules.get_shift(maja_opener_shift_id)
        assert shift_row is not None
        assert shift_row.employee_id == maja_id
        assert shift_row.open_status == "LEDIG_VAGT"

    # 7. Calling /takeover on STORE_GROUP thread returns 409 NOT_SHIFT_THREAD
    all_threads = sync_client.get(
        "/api/v1/chat/threads",
        headers=_cookie_headers(jasmina_token),
    ).json()
    store_group = next(t for t in all_threads if t["thread_type"] == "STORE_GROUP")
    bad_takeover = sync_client.post(
        f"/api/v1/chat/threads/{store_group['id']}/takeover",
        headers=_cookie_headers(jasmina_token),
    )
    assert bad_takeover.status_code == 409
    assert bad_takeover.json()["code"] == "NOT_SHIFT_THREAD"


# =============================================================================
# Phase 15 (T098, US-15, FR-025): Dedicated Opslagstavle & read receipts
# =============================================================================


@pytest.mark.asyncio
async def test_us15_announcements_targeting_rbac_idempotent_receipts_and_roster(
    started_app: Any,
    async_client: httpx.AsyncClient,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
    test_settings: Settings,
    create_employee_session: Callable[..., str],
) -> None:
    """US-15 & FR-025: 401/403 RBAC, audience targeting, idempotent receipts & roster rules."""
    missing_id = "00000000-0000-0000-0000-000000000099"

    # 1. Unauthenticated requests -> 401 across all /announcements endpoints
    assert (await async_client.get("/api/v1/announcements")).status_code == 401
    assert (
        await async_client.post(
            "/api/v1/announcements",
            json={
                "title": "Test",
                "body": "Indhold",
                "target_audience": "ALL",
            },
        )
    ).status_code == 401
    assert (
        await async_client.post(f"/api/v1/announcements/{missing_id}/read")
    ).status_code == 401

    # 2. Non-manager (Freja) publish attempt -> 403 FORBIDDEN_ROLE
    forbidden_pub = await employee_client.post(
        "/api/v1/announcements",
        json={
            "title": "Uautoriseret opslag",
            "body": "Medarbejdere må ikke publicere på opslagstavlen.",
            "target_audience": "ALL",
        },
    )
    assert forbidden_pub.status_code == 403
    assert forbidden_pub.json()["code"] == "FORBIDDEN_ROLE"

    # 3. Validation error on whitespace-only title/body -> 422
    invalid_pub = await manager_client.post(
        "/api/v1/announcements",
        json={
            "title": "   ",
            "body": "Gyldig tekst",
            "target_audience": "ALL",
        },
    )
    assert invalid_pub.status_code == 422

    # 4. Seeded ALL announcement: Anna sees read/unread roster; Freja sees zero receipt leakage
    anna_list = (await manager_client.get("/api/v1/announcements")).json()
    assert len(anna_list) >= 1
    seeded = anna_list[0]
    assert seeded["target_audience"] == "ALL"
    seeded_read_names = {r["employee"]["full_name"] for r in seeded["read_by"]}
    seeded_unread_names = {e["full_name"] for e in seeded["unread_by"]}
    assert seeded_read_names == {"Anna Jacobsen", "Jasmina El-Khoury"}
    assert seeded_unread_names == {
        "Camilla Lind",
        "Emilie Krogh",
        "Freja Lindholm",
        "Laura Bjerre",
        "Maja Sørensen",
        "Nadia Vestergaard",
        "Sofie Nørgaard",
    }
    # GDPR projection invariant: no wages/phone/email in read_by or unread_by
    for entry in seeded["unread_by"]:
        assert "hourly_wage_dkk" not in entry
        assert "phone" not in entry
        assert "email" not in entry

    freja_initial = (await employee_client.get("/api/v1/announcements")).json()
    freja_seeded = next(a for a in freja_initial if a["id"] == seeded["id"])
    assert freja_seeded["is_read_by_me"] is False
    assert freja_seeded["read_by"] == []
    assert freja_seeded["unread_by"] == []

    # Prepare dedicated clients for Jasmina (AABNE_LUKKEANSVARLIG) and Sofie (NYANSAT)
    jasmina_token = create_employee_session(DEMO_EMAILS["jasmina"])
    sofie_token = create_employee_session(DEMO_EMAILS["sofie"])
    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    maja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["maja"])
    sofie_id = _lookup_employee_id(db_schema, DEMO_EMAILS["sofie"])

    transport = httpx.ASGITransport(app=started_app)
    async with (
        httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
            cookies={test_settings.session_cookie_name: jasmina_token},
        ) as jasmina_client,
        httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
            cookies={test_settings.session_cookie_name: sofie_token},
        ) as sofie_client,
    ):
        # 5. Anna publishes one ALL announcement and one AABNE_LUKKEANSVARLIG announcement
        all_resp = await manager_client.post(
            "/api/v1/announcements",
            json={
                "title": "Julekampagne starter mandag",
                "body": "Alle kampagnestativer skal være opdateret inden åbning kl. 10:00.",
                "target_audience": "ALL",
            },
        )
        assert all_resp.status_code == 201, all_resp.text
        all_ann = all_resp.json()
        assert all_ann["author_name"] == "Anna Jacobsen"
        assert all_ann["is_read_by_me"] is True
        assert all_ann["read_by"] == []
        assert {e["full_name"] for e in all_ann["unread_by"]} == {
            "Camilla Lind",
            "Emilie Krogh",
            "Freja Lindholm",
            "Jasmina El-Khoury",
            "Laura Bjerre",
            "Maja Sørensen",
            "Nadia Vestergaard",
            "Sofie Nørgaard",
        }

        keyholder_resp = await manager_client.post(
            "/api/v1/announcements",
            json={
                "title": "Ny alarmkode ved lukning",
                "body": "Husk ny procedure for alarmtilkobling i baglokalet fra i morgen.",
                "target_audience": "AABNE_LUKKEANSVARLIG",
            },
        )
        assert keyholder_resp.status_code == 201, keyholder_resp.text
        keyholder_ann = keyholder_resp.json()
        keyholder_ann_id = keyholder_ann["id"]
        assert keyholder_ann["read_by"] == []
        assert {e["full_name"] for e in keyholder_ann["unread_by"]} == {
            "Camilla Lind",
            "Emilie Krogh",
            "Jasmina El-Khoury",
            "Maja Sørensen",
        }

        # Verify persisted ANNOUNCEMENT notifications match exact audience targeting
        with db_schema.uow_factory() as uow:
            j_notifs = uow.notifications.list_for_employee(jasmina_id, limit=20)
            m_notifs = uow.notifications.list_for_employee(maja_id, limit=20)
            f_notifs = uow.notifications.list_for_employee(freja_id, limit=20)
            s_notifs = uow.notifications.list_for_employee(sofie_id, limit=20)

        assert any(
            n.category == "ANNOUNCEMENT" and "Ny alarmkode ved lukning" in n.title_da
            for n in j_notifs
        )
        assert any(
            n.category == "ANNOUNCEMENT" and "Ny alarmkode ved lukning" in n.title_da
            for n in m_notifs
        )
        # Freja & Sofie receive the ALL announcement notification, NEVER the keyholder one
        assert any(
            n.category == "ANNOUNCEMENT" and "Julekampagne starter mandag" in n.title_da
            for n in f_notifs
        )
        assert not any("Ny alarmkode ved lukning" in n.title_da for n in f_notifs)
        assert any(
            n.category == "ANNOUNCEMENT" and "Julekampagne starter mandag" in n.title_da
            for n in s_notifs
        )
        assert not any("Ny alarmkode ved lukning" in n.title_da for n in s_notifs)

        # 6. Visibility check: Jasmina sees keyholder post; Freja & Sofie do NOT
        jasmina_ids = {
            a["id"] for a in (await jasmina_client.get("/api/v1/announcements")).json()
        }
        freja_ids = {
            a["id"] for a in (await employee_client.get("/api/v1/announcements")).json()
        }
        sofie_ids = {
            a["id"] for a in (await sofie_client.get("/api/v1/announcements")).json()
        }
        assert all_ann["id"] in jasmina_ids
        assert all_ann["id"] in freja_ids
        assert all_ann["id"] in sofie_ids
        assert keyholder_ann_id in jasmina_ids
        assert keyholder_ann_id not in freja_ids
        assert keyholder_ann_id not in sofie_ids

        # Non-targeted employee trying to mark restricted announcement read -> 403
        untargeted_read = await sofie_client.post(
            f"/api/v1/announcements/{keyholder_ann_id}/read"
        )
        assert untargeted_read.status_code == 403

        # Missing announcement -> 404
        assert (
            await jasmina_client.post(f"/api/v1/announcements/{missing_id}/read")
        ).status_code == 404

        # 7. Idempotent read receipt for Jasmina
        first_read = await jasmina_client.post(
            f"/api/v1/announcements/{keyholder_ann_id}/read"
        )
        assert first_read.status_code == 200, first_read.text
        first_read_body = first_read.json()
        assert first_read_body["is_read_by_me"] is True
        assert first_read_body["read_by"] == []
        assert first_read_body["unread_by"] == []

        anna_after_first = next(
            a
            for a in (await manager_client.get("/api/v1/announcements")).json()
            if a["id"] == keyholder_ann_id
        )
        assert len(anna_after_first["read_by"]) == 1
        assert anna_after_first["read_by"][0]["employee"]["full_name"] == "Jasmina El-Khoury"
        first_read_at = anna_after_first["read_by"][0]["read_at"]
        assert {e["full_name"] for e in anna_after_first["unread_by"]} == {
            "Camilla Lind",
            "Emilie Krogh",
            "Maja Sørensen",
        }

        # Calling POST /read a second time is idempotent (same read_at, still 1 receipt)
        second_read = await jasmina_client.post(
            f"/api/v1/announcements/{keyholder_ann_id}/read"
        )
        assert second_read.status_code == 200
        anna_after_second = next(
            a
            for a in (await manager_client.get("/api/v1/announcements")).json()
            if a["id"] == keyholder_ann_id
        )
        assert len(anna_after_second["read_by"]) == 1
        assert anna_after_second["read_by"][0]["read_at"] == first_read_at

        # 8. FR-025 roster edge case: post-publication hire excluded from unread_by,
        #    included in read_by once they click "Markér som læst"
        new_hire_resp = await manager_client.post(
            "/api/v1/employees",
            json={
                "full_name": "Clara Vestergaard",
                "email": "clara@bodyshift.dk",
                "role": "BUTIKSMEDARBEJDER",
                "contract_weekly_hours": 15.0,
                "hourly_wage_dkk": 162.0,
                "competencies": ["AABNE_LUKKEANSVARLIG"],
            },
        )
        assert new_hire_resp.status_code == 201, new_hire_resp.text
        clara_id = UUID(new_hire_resp.json()["employee"]["id"])
        # Clear must_change_password for test session convenience
        with db_schema.uow_factory() as uow:
            clara_rec = uow.employees.get_by_id(clara_id)
            assert clara_rec is not None
            uow.employees.set_password_hash(
                clara_id,
                password_hash=clara_rec.password_hash,
                must_change_password=False,
            )

        anna_before_clara_read = next(
            a
            for a in (await manager_client.get("/api/v1/announcements")).json()
            if a["id"] == keyholder_ann_id
        )
        assert "Clara Vestergaard" not in {
            e["full_name"] for e in anna_before_clara_read["unread_by"]
        }

        clara_token = create_employee_session("clara@bodyshift.dk")
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
            cookies={test_settings.session_cookie_name: clara_token},
        ) as clara_client:
            clara_read = await clara_client.post(
                f"/api/v1/announcements/{keyholder_ann_id}/read"
            )
            assert clara_read.status_code == 200
            assert clara_read.json()["is_read_by_me"] is True

        anna_after_clara_read = next(
            a
            for a in (await manager_client.get("/api/v1/announcements")).json()
            if a["id"] == keyholder_ann_id
        )
        assert {r["employee"]["full_name"] for r in anna_after_clara_read["read_by"]} == {
            "Jasmina El-Khoury",
            "Clara Vestergaard",
        }

        # 9. FR-025 deactivation edge case:
        #    - Deactivating unread Maja removes her from unread_by
        #    - Deactivating Jasmina preserves her historical receipt in read_by (is_active=False)
        assert (
            await manager_client.post(f"/api/v1/employees/{maja_id}/deactivate")
        ).status_code == 200
        assert (
            await manager_client.post(f"/api/v1/employees/{jasmina_id}/deactivate")
        ).status_code == 200

        anna_after_deactivations = next(
            a
            for a in (await manager_client.get("/api/v1/announcements")).json()
            if a["id"] == keyholder_ann_id
        )
        assert {e["full_name"] for e in anna_after_deactivations["unread_by"]} == {
            "Camilla Lind",
            "Emilie Krogh",
        }
        jasmina_receipt = next(
            r
            for r in anna_after_deactivations["read_by"]
            if r["employee"]["full_name"] == "Jasmina El-Khoury"
        )
        assert jasmina_receipt["employee"]["is_active"] is False


def test_us15_announcement_published_ws_audience_isolation(
    sync_client: TestClient,
    create_employee_session: Callable[..., str],
) -> None:
    """US-15 WS routing: `announcement.published` reaches targeted staff, never non-targeted."""
    anna_token = create_employee_session(DEMO_EMAILS["anna"])
    jasmina_token = create_employee_session(DEMO_EMAILS["jasmina"])
    sofie_token = create_employee_session(DEMO_EMAILS["sofie"])

    def _cookie_headers(token: str) -> dict[str, str]:
        return {"cookie": f"{DEFAULT_SESSION_COOKIE_NAME}={token}"}

    with (
        sync_client.websocket_connect("/ws", headers=_cookie_headers(jasmina_token)) as jasmina_ws,
        sync_client.websocket_connect("/ws", headers=_cookie_headers(sofie_token)) as sofie_ws,
    ):
        resp = sync_client.post(
            "/api/v1/announcements",
            json={
                "title": "Nøglebærer-briefing kl. 09:45",
                "body": "Kort gennemgang af den nye kasseoptælling for nøglebærere.",
                "target_audience": "AABNE_LUKKEANSVARLIG",
            },
            headers=_cookie_headers(anna_token),
        )
        assert resp.status_code == 201, resp.text
        created_id = resp.json()["id"]

        # Jasmina (AABNE_LUKKEANSVARLIG) receives announcement.published (+ notification.created)
        evt = _drain_until_event(jasmina_ws, "announcement.published")
        assert evt["data"]["id"] == created_id
        assert evt["data"]["target_audience"] == "AABNE_LUKKEANSVARLIG"
        assert evt["data"]["title"] == "Nøglebærer-briefing kl. 09:45"

        # Sofie (NYANSAT) MUST NOT receive announcement.published or notification.created
        sofie_ws.send_text("ping")
        sofie_next = sofie_ws.receive_json()
        assert sofie_next["event"] == "pong", (
            f"Non-targeted employee unexpectedly received WS event: {sofie_next}"
        )


# =============================================================================
# Phase 16 (T104, US-16, FR-026 & FR-027): 1-to-1 Chat, Group Chat & Web Push
# =============================================================================


@pytest.mark.asyncio
async def test_us16_direct_chat_privacy_403_and_notifications_rest_endpoints(
    started_app: Any,
    async_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
    test_settings: Settings,
    create_employee_session: Callable[..., str],
) -> None:
    """US-16: 1-to-1 privacy (403 for 3rd party), notification REST endpoints & VAPID."""
    dummy_id = "00000000-0000-0000-0000-000000000055"

    # 1. All /notifications endpoints require authentication (401)
    assert (await async_client.get("/api/v1/notifications")).status_code == 401
    assert (await async_client.post("/api/v1/notifications/read-all")).status_code == 401
    assert (await async_client.post(f"/api/v1/notifications/{dummy_id}/read")).status_code == 401
    assert (await async_client.get("/api/v1/notifications/preferences")).status_code == 401
    assert (
        await async_client.put(
            "/api/v1/notifications/preferences",
            json={"mute_group_chat": True},
        )
    ).status_code == 401
    assert (await async_client.get("/api/v1/notifications/vapid-public-key")).status_code == 401
    assert (
        await async_client.post(
            "/api/v1/notifications/push-subscriptions",
            json={
                "endpoint": "https://push.example.invalid/sub/1",
                "p256dh_key": "test-p256dh",
                "auth_key": "test-auth",
            },
        )
    ).status_code == 401

    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])
    jasmina_token = create_employee_session(DEMO_EMAILS["jasmina"])
    sofie_token = create_employee_session(DEMO_EMAILS["sofie"])

    transport = httpx.ASGITransport(app=started_app)
    async with (
        httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
            cookies={test_settings.session_cookie_name: jasmina_token},
        ) as jasmina_client,
        httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
            cookies={test_settings.session_cookie_name: sofie_token},
        ) as sofie_client,
    ):
        # 2. Freja opens a DIRECT_1_TO_1 thread with Jasmina; idempotent re-open returns same ID
        dm_resp = await employee_client.post(
            "/api/v1/chat/threads",
            json={"thread_type": "DIRECT_1_TO_1", "other_employee_id": str(jasmina_id)},
        )
        assert dm_resp.status_code == 200, dm_resp.text
        dm_thread = dm_resp.json()
        dm_thread_id = dm_thread["id"]
        assert dm_thread["thread_type"] == "DIRECT_1_TO_1"
        assert len(dm_thread["members"]) == 2
        for member in dm_thread["members"]:
            assert "hourly_wage_dkk" not in member
            assert "phone" not in member
            assert "email" not in member

        freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
        dm_reopen = await jasmina_client.post(
            "/api/v1/chat/threads",
            json={"thread_type": "DIRECT_1_TO_1", "other_employee_id": str(freja_id)},
        )
        assert dm_reopen.status_code == 200
        assert dm_reopen.json()["id"] == dm_thread_id

        # 3. Freja posts in 1-to-1 thread -> Jasmina receives unread DIRECT_CHAT notification,
        #    and reading thread messages auto-marks it read (FR-026, T145)
        send_dm = await employee_client.post(
            f"/api/v1/chat/threads/{dm_thread_id}/messages",
            json={"body": "Hej Jasmina, vil du dele frokostpause på torsdag?"},
        )
        assert send_dm.status_code == 201, send_dm.text

        # Before opening the thread, Jasmina sees an unread DIRECT_CHAT notification
        j_notifs_before = await jasmina_client.get("/api/v1/notifications")
        assert j_notifs_before.status_code == 200, j_notifs_before.text
        dm_notif = next(
            (n for n in j_notifs_before.json()["items"] if n["category"] == "DIRECT_CHAT"),
            None,
        )
        assert dm_notif is not None
        assert "Freja Lindholm" in dm_notif["title_da"]
        assert dm_notif["link_path"] == f"/chat?threadId={dm_thread_id}"
        assert dm_notif["is_read"] is False

        # Reading the thread marks the matching DIRECT_CHAT notification as read automatically
        j_msgs = await jasmina_client.get(f"/api/v1/chat/threads/{dm_thread_id}/messages")
        assert j_msgs.status_code == 200
        assert len(j_msgs.json()) == 1
        assert j_msgs.json()[0]["sender_name"] == "Freja Lindholm"

        j_notifs_after = await jasmina_client.get("/api/v1/notifications")
        assert j_notifs_after.status_code == 200
        dm_notif_after = next(
            (n for n in j_notifs_after.json()["items"] if n["id"] == dm_notif["id"]),
            None,
        )
        assert dm_notif_after is not None
        assert dm_notif_after["is_read"] is True

        # 4. Third party (Sofie) is strictly blocked (403) from reading or posting & hidden in list
        assert (
            await sofie_client.get(f"/api/v1/chat/threads/{dm_thread_id}/messages")
        ).status_code == 403
        assert (
            await sofie_client.post(
                f"/api/v1/chat/threads/{dm_thread_id}/messages",
                json={"body": "Uautoriseret DM-besked"},
            )
        ).status_code == 403
        sofie_threads = (await sofie_client.get("/api/v1/chat/threads")).json()
        assert all(t["id"] != dm_thread_id for t in sofie_threads)

        # 5. Notification ownership & read endpoint checks
        # Sofie cannot mark Jasmina's notification as read -> 403 FORBIDDEN_OWNERSHIP
        forbidden_mark = await sofie_client.post(
            f"/api/v1/notifications/{dm_notif['id']}/read"
        )
        assert forbidden_mark.status_code == 403
        assert forbidden_mark.json()["code"] == "FORBIDDEN_OWNERSHIP"

        # Missing notification -> 404
        assert (
            await jasmina_client.post(f"/api/v1/notifications/{dummy_id}/read")
        ).status_code == 404

        marked = await jasmina_client.post(f"/api/v1/notifications/{dm_notif['id']}/read")
        assert marked.status_code == 200
        assert marked.json()["is_read"] is True

        # 5b. Mark all read (T164): clears caller's unread count without touching peers
        started_app.state.notification_service.create_and_dispatch(
            [
                NotificationInput(
                    recipient_id=jasmina_id,
                    category="CRITICAL_SHIFT",
                    title_da="Test notifikation 1",
                    body_da="Første ulæste notifikation til Jasmina.",
                    link_path="/min-vagtplan",
                ),
                NotificationInput(
                    recipient_id=jasmina_id,
                    category="ANNOUNCEMENT",
                    title_da="Test notifikation 2",
                    body_da="Anden ulæste notifikation til Jasmina.",
                    link_path="/opslagstavle",
                ),
                NotificationInput(
                    recipient_id=freja_id,
                    category="CRITICAL_SHIFT",
                    title_da="Frejas separate notifikation",
                    body_da="Skal forblive ulæst når Jasmina markerer alt som læst.",
                    link_path="/min-vagtplan",
                ),
            ]
        )
        freja_unread_before = (await employee_client.get("/api/v1/notifications")).json()[
            "unread_count"
        ]
        assert freja_unread_before >= 1
        jasmina_unread_before = (await jasmina_client.get("/api/v1/notifications")).json()[
            "unread_count"
        ]
        assert jasmina_unread_before >= 2

        mark_all_res = await jasmina_client.post("/api/v1/notifications/read-all")
        assert mark_all_res.status_code == 200, mark_all_res.text
        assert mark_all_res.json()["marked_read_count"] == jasmina_unread_before
        assert mark_all_res.json()["unread_count"] == 0

        assert (await jasmina_client.get("/api/v1/notifications")).json()["unread_count"] == 0
        # Idempotent second call returns 0
        mark_all_again = await jasmina_client.post("/api/v1/notifications/read-all")
        assert mark_all_again.status_code == 200
        assert mark_all_again.json() == {"marked_read_count": 0, "unread_count": 0}
        # Freja's unread notifications MUST remain untouched
        assert (await employee_client.get("/api/v1/notifications")).json()[
            "unread_count"
        ] == freja_unread_before

        # 6. Notification preferences GET/PUT, VAPID public key, and push subscription registration
        prefs_get = await employee_client.get("/api/v1/notifications/preferences")
        assert prefs_get.status_code == 200
        prefs_body = prefs_get.json()
        assert prefs_body["receive_critical_shift_alerts"] is True
        assert prefs_body["quiet_on_days_off"] is True

        prefs_put = await employee_client.put(
            "/api/v1/notifications/preferences",
            json={"mute_group_chat": True, "quiet_on_days_off": False},
        )
        assert prefs_put.status_code == 200
        assert prefs_put.json()["mute_group_chat"] is True
        assert prefs_put.json()["quiet_on_days_off"] is False

        # Explicit null and extra fields rejected -> 422
        assert (
            await employee_client.put(
                "/api/v1/notifications/preferences",
                json={"mute_group_chat": None},
            )
        ).status_code == 422
        assert (
            await employee_client.put(
                "/api/v1/notifications/preferences",
                json={"unknown_flag": True},
            )
        ).status_code == 422

        vapid_resp = await employee_client.get("/api/v1/notifications/vapid-public-key")
        assert vapid_resp.status_code == 200
        assert len(vapid_resp.json()["vapid_public_key"]) == 87

        sub_resp = await employee_client.post(
            "/api/v1/notifications/push-subscriptions",
            json={
                "endpoint": "https://push.example.invalid/devices/freja-1",
                "p256dh_key": "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQ",
                "auth_key": "tBHItJI5svbpez7KI4CCXg",
            },
        )
        assert sub_resp.status_code == 201
        assert sub_resp.json()["endpoint"] == "https://push.example.invalid/devices/freja-1"

        bad_sub = await employee_client.post(
            "/api/v1/notifications/push-subscriptions",
            json={
                "endpoint": "ftp://invalid-endpoint",
                "p256dh_key": "abc",
                "auth_key": "def",
            },
        )
        assert bad_sub.status_code == 422


def test_us16_realtime_group_and_direct_ws_delivery_and_isolation(
    sync_client: TestClient,
    db_schema: DbHandle,
    create_employee_session: Callable[..., str],
) -> None:
    """US-16 WS routing: 1-to-1 chat isolated to participants; group chat reaches all staff."""
    freja_token = create_employee_session(DEMO_EMAILS["freja"])
    jasmina_token = create_employee_session(DEMO_EMAILS["jasmina"])
    sofie_token = create_employee_session(DEMO_EMAILS["sofie"])
    jasmina_id = _lookup_employee_id(db_schema, DEMO_EMAILS["jasmina"])

    def _cookie_headers(token: str) -> dict[str, str]:
        return {"cookie": f"{DEFAULT_SESSION_COOKIE_NAME}={token}"}

    dm_resp = sync_client.post(
        "/api/v1/chat/threads",
        json={"thread_type": "DIRECT_1_TO_1", "other_employee_id": str(jasmina_id)},
        headers=_cookie_headers(freja_token),
    )
    assert dm_resp.status_code == 200, dm_resp.text
    dm_thread_id = dm_resp.json()["id"]

    threads = sync_client.get(
        "/api/v1/chat/threads",
        headers=_cookie_headers(freja_token),
    ).json()
    group_thread_id = next(t["id"] for t in threads if t["thread_type"] == "STORE_GROUP")

    with (
        sync_client.websocket_connect("/ws", headers=_cookie_headers(jasmina_token)) as jasmina_ws,
        sync_client.websocket_connect("/ws", headers=_cookie_headers(sofie_token)) as sofie_ws,
    ):
        # 1. Freja sends 1-to-1 message -> Jasmina gets chat.message + notification.created
        post_dm = sync_client.post(
            f"/api/v1/chat/threads/{dm_thread_id}/messages",
            json={"body": "Privat 1-til-1 besked kun til Jasmina"},
            headers=_cookie_headers(freja_token),
        )
        assert post_dm.status_code == 201, post_dm.text

        j_dm_evt = _drain_until_event(jasmina_ws, "chat.message")
        assert j_dm_evt["data"]["thread_id"] == dm_thread_id
        assert j_dm_evt["data"]["body"] == "Privat 1-til-1 besked kun til Jasmina"

        j_notif_evt = _drain_until_event(jasmina_ws, "notification.created")
        assert j_notif_evt["data"]["category"] == "DIRECT_CHAT"

        # Sofie MUST NOT receive any WS event for Freja <-> Jasmina's 1-to-1 chat
        sofie_ws.send_text("ping")
        sofie_next = sofie_ws.receive_json()
        assert sofie_next["event"] == "pong", (
            f"Uninvolved third party unexpectedly received 1-to-1 WS event: {sofie_next}"
        )

        # 2. Freja sends STORE_GROUP message -> both Jasmina and Sofie receive chat.message
        post_grp = sync_client.post(
            f"/api/v1/chat/threads/{group_thread_id}/messages",
            json={"body": "Hej holdet, der er kommet nye julegavesæt til lageret!"},
            headers=_cookie_headers(freja_token),
        )
        assert post_grp.status_code == 201, post_grp.text

        j_grp_evt = _drain_until_event(jasmina_ws, "chat.message")
        assert j_grp_evt["data"]["thread_id"] == group_thread_id
        s_grp_evt = _drain_until_event(sofie_ws, "chat.message")
        assert s_grp_evt["data"]["thread_id"] == group_thread_id
        s_grp_notif = _drain_until_event(sofie_ws, "notification.created")
        assert s_grp_notif["data"]["category"] == "GROUP_CHAT"


@pytest.mark.asyncio
async def test_us16_quiet_mode_web_push_suppression_critical_bypass_and_404_410_cleanup(
    started_app: Any,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
    test_settings: Settings,
    create_employee_session: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """US-16 & FR-027: Quiet-mode Web Push filtering, CRITICAL bypass, & 404/410 cleanup."""
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])
    jasmina_token = create_employee_session(DEMO_EMAILS["jasmina"])
    today_cph = datetime.now(CPH_TZ).date()

    # Ensure deterministic day-off baseline for Freja on today's Europe/Copenhagen date
    with db_schema.uow_factory() as uow, uow.conn.cursor() as cur:
        cur.execute(
            "UPDATE shifts SET employee_id = NULL WHERE employee_id = %s AND local_date = %s",
            (freja_id, today_cph),
        )

    push_calls: list[dict[str, Any]] = []
    failing_status_by_endpoint: dict[str, int] = {}

    def _fake_webpush(**kwargs: Any) -> SimpleNamespace:
        endpoint = kwargs["subscription_info"]["endpoint"]
        push_calls.append(kwargs)
        if endpoint in failing_status_by_endpoint:
            status_code = failing_status_by_endpoint[endpoint]
            raise WebPushException(
                f"Push endpoint error {status_code}",
                response=SimpleNamespace(status_code=status_code),
            )
        return SimpleNamespace(status_code=201)

    monkeypatch.setattr(pywebpush, "webpush", _fake_webpush)

    # Register two push subscriptions for Freja
    ep_ok = "https://push.example.invalid/freja-active"
    ep_gone = "https://push.example.invalid/freja-gone-410"
    for ep in (ep_ok, ep_gone):
        r = await employee_client.post(
            "/api/v1/notifications/push-subscriptions",
            json={
                "endpoint": ep,
                "p256dh_key": "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQ",
                "auth_key": "tBHItJI5svbpez7KI4CCXg",
            },
        )
        assert r.status_code == 201, r.text

    transport = httpx.ASGITransport(app=started_app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
        cookies={test_settings.session_cookie_name: jasmina_token},
    ) as jasmina_client:
        threads = (await jasmina_client.get("/api/v1/chat/threads")).json()
        group_thread_id = next(t["id"] for t in threads if t["thread_type"] == "STORE_GROUP")
        dm_thread_id = (
            await jasmina_client.post(
                "/api/v1/chat/threads",
                json={"thread_type": "DIRECT_1_TO_1", "other_employee_id": str(freja_id)},
            )
        ).json()["id"]

        # 1. mute_group_chat=True, quiet_on_days_off=False:
        #    GROUP_CHAT push suppressed (stored in-app), DIRECT_CHAT push delivered
        assert (
            await employee_client.put(
                "/api/v1/notifications/preferences",
                json={
                    "mute_group_chat": True,
                    "quiet_on_days_off": False,
                    "receive_critical_shift_alerts": True,
                    "web_push_enabled": True,
                },
            )
        ).status_code == 200

        push_calls.clear()
        assert (
            await jasmina_client.post(
                f"/api/v1/chat/threads/{group_thread_id}/messages",
                json={"body": "Gruppebesked mens gruppechat er slået fra"},
            )
        ).status_code == 201
        assert push_calls == []

        # Verify suppressed GROUP_CHAT notification is still stored in-app
        in_app_items = (await employee_client.get("/api/v1/notifications")).json()["items"]
        assert any(
            item["category"] == "GROUP_CHAT"
            and "Gruppebesked mens gruppechat er slået fra" in item["body_da"]
            for item in in_app_items
        )

        # DIRECT_CHAT still pushes when quiet_on_days_off=False
        assert (
            await jasmina_client.post(
                f"/api/v1/chat/threads/{dm_thread_id}/messages",
                json={"body": "Direkte besked skal give push"},
            )
        ).status_code == 201
        assert len(push_calls) == 2  # delivered to both ep_ok and ep_gone
        assert all("vapid_private_key" in call for call in push_calls)

        # 2. quiet_on_days_off=True on Freja's day off:
        #    GROUP_CHAT/DIRECT_CHAT/TIME_AND_PAYROLL suppressed; CRITICAL & ANNOUNCEMENT pass
        assert (
            await employee_client.put(
                "/api/v1/notifications/preferences",
                json={
                    "mute_group_chat": False,
                    "quiet_on_days_off": True,
                    "receive_critical_shift_alerts": True,
                    "web_push_enabled": True,
                },
            )
        ).status_code == 200

        push_calls.clear()
        assert (
            await jasmina_client.post(
                f"/api/v1/chat/threads/{group_thread_id}/messages",
                json={"body": "Gruppebesked på fridag"},
            )
        ).status_code == 201
        assert (
            await jasmina_client.post(
                f"/api/v1/chat/threads/{dm_thread_id}/messages",
                json={"body": "Direkte besked på fridag"},
            )
        ).status_code == 201
        started_app.state.notification_service.create_and_dispatch(
            [
                NotificationInput(
                    recipient_id=freja_id,
                    category="TIME_AND_PAYROLL",
                    title_da="Timeoversigt klar",
                    body_da="Dine timer er opdateret.",
                    link_path="/timer",
                )
            ]
        )
        assert push_calls == []

        # CRITICAL_SHIFT & ANNOUNCEMENT MUST still deliver Web Push on day off
        started_app.state.notification_service.create_and_dispatch(
            [
                NotificationInput(
                    recipient_id=freja_id,
                    category="CRITICAL_SHIFT",
                    title_da="Akut vagtændring",
                    body_da="Din vagt i morgen er ændret.",
                    link_path="/min-vagtplan",
                )
            ]
        )
        assert len(push_calls) == 2

        push_calls.clear()
        assert (
            await manager_client.post(
                "/api/v1/announcements",
                json={
                    "title": "Vigtigt driftsopslag",
                    "body": "Butikken åbner kl. 09:30 i morgen.",
                    "target_audience": "ALL",
                },
            )
        ).status_code == 201
        assert len(push_calls) == 2

        # 3. Once Freja has an active non-sick published shift today, DIRECT_CHAT push delivers
        today_shifts = _create_published_day_with_shifts(
            db_schema,
            day=today_cph,
            mid_email=DEMO_EMAILS["freja"],
        )
        freja_today_shift_id = today_shifts["mid_shift_id"]

        push_calls.clear()
        assert (
            await jasmina_client.post(
                f"/api/v1/chat/threads/{dm_thread_id}/messages",
                json={"body": "Direkte besked på vagtdag"},
            )
        ).status_code == 201
        assert len(push_calls) == 2

        # If today's shift is sick-reported, Freja is considered off-duty again -> suppressed
        with db_schema.uow_factory() as uow:
            uow.schedules.update_shift(freja_today_shift_id, is_sick_reported=True)

        push_calls.clear()
        assert (
            await jasmina_client.post(
                f"/api/v1/chat/threads/{dm_thread_id}/messages",
                json={"body": "Direkte besked efter sygemelding"},
            )
        ).status_code == 201
        assert push_calls == []

        # 4. web_push_enabled=False suppresses even CRITICAL_SHIFT push (still stored in-app)
        assert (
            await employee_client.put(
                "/api/v1/notifications/preferences",
                json={"web_push_enabled": False},
            )
        ).status_code == 200
        push_calls.clear()
        started_app.state.notification_service.create_and_dispatch(
            [
                NotificationInput(
                    recipient_id=freja_id,
                    category="CRITICAL_SHIFT",
                    title_da="Test uden web push",
                    body_da="Skal kun gemmes i appen.",
                    link_path="/min-vagtplan",
                )
            ]
        )
        assert push_calls == []

        # 5. HTTP 404 & 410 from push service automatically delete stale push_subscriptions
        ep_not_found = "https://push.example.invalid/freja-404"
        assert (
            await employee_client.post(
                "/api/v1/notifications/push-subscriptions",
                json={
                    "endpoint": ep_not_found,
                    "p256dh_key": "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQ",
                    "auth_key": "tBHItJI5svbpez7KI4CCXg",
                },
            )
        ).status_code == 201
        assert (
            await employee_client.put(
                "/api/v1/notifications/preferences",
                json={"web_push_enabled": True},
            )
        ).status_code == 200

        failing_status_by_endpoint[ep_gone] = 410
        failing_status_by_endpoint[ep_not_found] = 404
        push_calls.clear()

        started_app.state.notification_service.create_and_dispatch(
            [
                NotificationInput(
                    recipient_id=freja_id,
                    category="CRITICAL_SHIFT",
                    title_da="Oprydningstest",
                    body_da="Fjerner udløbne endpoints ved 404/410.",
                    link_path="/min-vagtplan",
                )
            ]
        )
        assert len(push_calls) == 3

        with db_schema.uow_factory() as uow:
            remaining = uow.notifications.list_push_subscriptions(freja_id)
        assert [sub.endpoint for sub in remaining] == [ep_ok]


@pytest.mark.asyncio
async def test_t170_test_push_endpoint_diagnostics_vapid_subject_and_cleanup(
    async_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T170: POST /notifications/test-push uses valid mailto: VAPID subject & reports errors."""
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])

    # 1. Unauthenticated caller is denied with 401
    unauth = await async_client.post("/api/v1/notifications/test-push")
    assert unauth.status_code == 401

    # 2. Caller with zero registered push subscriptions receives clear Danish guidance
    empty_res = await employee_client.post("/api/v1/notifications/test-push")
    assert empty_res.status_code == 200, empty_res.text
    empty_body = empty_res.json()
    assert empty_body["subscription_count"] == 0
    assert empty_body["delivered_count"] == 0
    assert empty_body["failed_count"] == 0
    assert "Tilmeld denne enhed" in empty_body["detail_da"]

    # 3. Register two subscriptions and mock pywebpush.webpush
    push_calls: list[dict[str, Any]] = []
    failing_status: dict[str, int] = {}

    def _fake_webpush(**kwargs: Any) -> SimpleNamespace:
        endpoint = kwargs["subscription_info"]["endpoint"]
        push_calls.append(kwargs)
        if endpoint in failing_status:
            code = failing_status[endpoint]
            raise WebPushException(
                f"Push error {code}",
                response=SimpleNamespace(
                    status_code=code,
                    text="BadJwtToken" if code == 400 else "",
                ),
            )
        return SimpleNamespace(status_code=201)

    monkeypatch.setattr(pywebpush, "webpush", _fake_webpush)

    ep_phone = "https://web.push.apple.com/test-phone-1"
    ep_stale = "https://fcm.googleapis.com/fcm/send/test-stale-410"
    for ep in (ep_phone, ep_stale):
        reg = await employee_client.post(
            "/api/v1/notifications/push-subscriptions",
            json={
                "endpoint": ep,
                "p256dh_key": "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQ",
                "auth_key": "tBHItJI5svbpez7KI4CCXg",
            },
        )
        assert reg.status_code == 201, reg.text

    # 3a. Successful delivery verifies non-.local mailto: VAPID subject & high Urgency header
    ok_res = await employee_client.post("/api/v1/notifications/test-push")
    assert ok_res.status_code == 200, ok_res.text
    ok_body = ok_res.json()
    assert ok_body["subscription_count"] == 2
    assert ok_body["delivered_count"] == 2
    assert ok_body["failed_count"] == 0
    assert ok_body["errors_da"] == []
    assert len(push_calls) == 2
    for call in push_calls:
        sub_claim = call["vapid_claims"]["sub"]
        assert sub_claim.startswith("mailto:")
        assert not sub_claim.endswith(".local")
        assert call["headers"]["Urgency"] == "high"

    # 3b. Partial failure: 403 VAPID mismatch + 410 expired -> Danish diagnostics & removes 410
    failing_status[ep_phone] = 403
    failing_status[ep_stale] = 410
    push_calls.clear()

    fail_res = await employee_client.post("/api/v1/notifications/test-push")
    assert fail_res.status_code == 200, fail_res.text
    fail_body = fail_res.json()
    assert fail_body["delivered_count"] == 0
    assert fail_body["failed_count"] == 2
    assert fail_body["removed_expired_count"] == 1
    assert len(fail_body["errors_da"]) == 2
    assert any("VAPID" in err for err in fail_body["errors_da"])
    assert any("410" in err for err in fail_body["errors_da"])

    with db_schema.uow_factory() as uow:
        remaining = uow.notifications.list_push_subscriptions(freja_id)
    assert [sub.endpoint for sub in remaining] == [ep_phone]


@pytest.mark.asyncio
async def test_t174_push_subscription_delete_and_shared_device_account_switch(
    started_app: Any,
    async_client: httpx.AsyncClient,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
    db_schema: DbHandle,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T174: DELETE /notifications/push-subscriptions unbinds device on logout/user switch."""
    anna_id = _lookup_employee_id(db_schema, DEMO_EMAILS["anna"])
    freja_id = _lookup_employee_id(db_schema, DEMO_EMAILS["freja"])

    # 1. Unauthenticated caller is denied with 401; invalid endpoint URI fails with 422
    assert (
        await async_client.delete("/api/v1/notifications/push-subscriptions")
    ).status_code == 401
    bad_ep = await manager_client.delete(
        "/api/v1/notifications/push-subscriptions",
        params={"endpoint": "ftp://not-http.invalid/sub"},
    )
    assert bad_ep.status_code == 422

    push_calls: list[dict[str, Any]] = []

    def _fake_webpush(**kwargs: Any) -> SimpleNamespace:
        push_calls.append(kwargs)
        return SimpleNamespace(status_code=201)

    monkeypatch.setattr(pywebpush, "webpush", _fake_webpush)

    shared_phone_ep = "https://web.push.apple.com/shared-store-iphone"
    anna_laptop_ep = "https://fcm.googleapis.com/fcm/send/anna-laptop"
    sub_keys = {
        "p256dh_key": "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQ",
        "auth_key": "tBHItJI5svbpez7KI4CCXg",
    }

    # Enable push for both Anna (manager) and Freja (employee)
    for client in (manager_client, employee_client):
        assert (
            await client.put(
                "/api/v1/notifications/preferences",
                json={"web_push_enabled": True},
            )
        ).status_code == 200

    # 2. Anna registers both her phone and laptop, then signs out of the phone
    for ep in (shared_phone_ep, anna_laptop_ep):
        assert (
            await manager_client.post(
                "/api/v1/notifications/push-subscriptions",
                json={"endpoint": ep, **sub_keys},
            )
        ).status_code == 201

    unbind_phone = await manager_client.delete(
        "/api/v1/notifications/push-subscriptions",
        params={"endpoint": shared_phone_ep},
    )
    assert unbind_phone.status_code == 204

    # Manager notification for Anna reaches ONLY Anna's laptop, never the signed-out phone
    push_calls.clear()
    started_app.state.notification_service.create_and_dispatch(
        [
            NotificationInput(
                recipient_id=anna_id,
                category="SWAP_AND_SICK",
                title_da="Chef-notifikation",
                body_da="Ny sygemelding afventer godkendelse.",
                link_path="/utilgaengelighed",
            )
        ]
    )
    assert [c["subscription_info"]["endpoint"] for c in push_calls] == [anna_laptop_ep]

    # 3. Account switch on shared phone (Anna -> Freja with web_push_enabled=True):
    #    Even if Anna never signed out, Freja's automatic login re-sync transfers endpoint to Freja
    assert (
        await manager_client.post(
            "/api/v1/notifications/push-subscriptions",
            json={"endpoint": shared_phone_ep, **sub_keys},
        )
    ).status_code == 201
    assert (
        await employee_client.post(
            "/api/v1/notifications/push-subscriptions",
            json={"endpoint": shared_phone_ep, **sub_keys},
        )
    ).status_code == 201

    push_calls.clear()
    started_app.state.notification_service.create_and_dispatch(
        [
            NotificationInput(
                recipient_id=anna_id,
                category="SWAP_AND_SICK",
                title_da="Chef-alarm",
                body_da="Kun til butikschefen.",
                link_path="/utilgaengelighed",
            )
        ]
    )
    assert [c["subscription_info"]["endpoint"] for c in push_calls] == [anna_laptop_ep]

    push_calls.clear()
    started_app.state.notification_service.create_and_dispatch(
        [
            NotificationInput(
                recipient_id=freja_id,
                category="CRITICAL_SHIFT",
                title_da="Vagtopdatering til Freja",
                body_da="Din vagt er opdateret.",
                link_path="/min-vagtplan",
            )
        ]
    )
    assert [c["subscription_info"]["endpoint"] for c in push_calls] == [shared_phone_ep]

    # 4. Stale shared-device cleanup when next user has web_push_enabled=False:
    #    Anna still owns shared_phone_ep; Freja calls DELETE ?endpoint=shared_phone_ep -> cleared!
    assert (
        await manager_client.post(
            "/api/v1/notifications/push-subscriptions",
            json={"endpoint": shared_phone_ep, **sub_keys},
        )
    ).status_code == 201
    cleanup_resp = await employee_client.delete(
        "/api/v1/notifications/push-subscriptions",
        params={"endpoint": shared_phone_ep},
    )
    assert cleanup_resp.status_code == 204
    with db_schema.uow_factory() as uow:
        anna_subs = [s.endpoint for s in uow.notifications.list_push_subscriptions(anna_id)]
    assert anna_subs == [anna_laptop_ep]

    # 5. Calling DELETE without endpoint removes only caller's own subscriptions
    assert (
        await employee_client.post(
            "/api/v1/notifications/push-subscriptions",
            json={"endpoint": "https://fcm.googleapis.com/fcm/send/freja-only", **sub_keys},
        )
    ).status_code == 201
    delete_own = await employee_client.delete("/api/v1/notifications/push-subscriptions")
    assert delete_own.status_code == 204
    with db_schema.uow_factory() as uow:
        assert uow.notifications.list_push_subscriptions(freja_id) == []
        assert [s.endpoint for s in uow.notifications.list_push_subscriptions(anna_id)] == [
            anna_laptop_ep
        ]
