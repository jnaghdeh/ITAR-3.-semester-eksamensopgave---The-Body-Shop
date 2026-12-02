"""REST & WebSocket integration tests for contextual shift chat (T092, US-14, FR-024).

Covers:
- Unauthenticated 401 gating across all `/api/v1/chat/*` routes
- Contextual `SHIFT` thread header (`local_date`, `starts_at`, `ends_at`,
  `shift_type_name_da`, `color_hex`, `open_status`) and GDPR-safe member projections
- `FR-024` access control on assigned non-open shifts (`403` for uninvolved colleagues)
  and strict WebSocket `chat.message` routing isolation
- Active swap/handover participant access on assigned shifts
- Post-`ends_at` read-only archive lock (`409 SHIFT_CHAT_ARCHIVED` on POST; `200` on GET)
- Open-shift direct *"Overtag"* (`POST /api/v1/chat/threads/{thread_id}/takeover`):
  - Eligible colleague creates `AFVENTER_CHEF` claim + linked `SHIFT_TAKEOVER_REQUEST`
    chat message (`swap_requests.initiated_from_chat_message_id`), broadcasts both
    `swap.updated` and `chat.message` over WebSocket, and keeps shift owner unchanged
    until manager approval
  - Ineligible colleague receives `409 ComplianceConflictError` with zero orphan chat
    messages or swap rows
  - Non-open shift thread and non-shift threads return `409 Conflict`.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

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
                starts_at=datetime.combine(day, time(12, 0), tzinfo=CPH_TZ).astimezone(UTC),
                ends_at=datetime.combine(day, time(17, 0), tzinfo=CPH_TZ).astimezone(UTC),
                break_minutes=0,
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
