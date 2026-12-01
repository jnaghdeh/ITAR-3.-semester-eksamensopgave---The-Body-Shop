"""Cookie-authenticated WebSocket endpoint (`/ws`).

Layer 1 (presentation) ONLY:
- Enforces same-origin `Origin` validation against the authoritative `Host` header and
  trusted scheme (never trusting `X-Forwarded-Host`, and only reading `X-Forwarded-Proto`
  from loopback/private reverse-proxy peers such as Nginx on `bodyshift_internal`).
- Rejects ALL query parameters on `/ws` with close code `4401` (Principle IV & VII).
- Authenticates via the `bodyshift_session` HttpOnly cookie, re-verifying after registration
  to close handshake-vs-deactivation race windows.
- Closes unauthenticated/expired/deactivated/cross-origin connections with `4401`.
- Closes users with `must_change_password=True` with `4403`.
- Handles binary frames cleanly with close code `1003` (Unsupported Data).
"""

from __future__ import annotations

import contextlib
import ipaddress
from urllib.parse import urlsplit

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from bodyshift.business.exceptions import DatabaseUnavailableError, UnauthorizedError
from bodyshift.config import DEFAULT_SESSION_COOKIE_NAME
from bodyshift.presentation.ws.manager import (
    DEFAULT_REVOCATION_REASON_DA,
    WS_CLOSE_PASSWORD_CHANGE_REQUIRED,
    WS_CLOSE_UNAUTHORIZED,
    WS_CLOSE_UNSUPPORTED_DATA,
    ConnectionManager,
    build_ws_envelope,
)

router = APIRouter()


_TRUSTED_PROXY_NETWORKS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
)


def _is_trusted_proxy_peer(client_host: str | None) -> bool:
    """Return True only when the immediate TCP peer is an explicit loopback or RFC1918/ULA proxy."""
    if not client_host:
        return False
    try:
        ip = ipaddress.ip_address(client_host)
    except ValueError:
        return False
    return any(ip in net for net in _TRUSTED_PROXY_NETWORKS)


def _normalize_host_port(raw_authority: str, scheme: str) -> tuple[str, int] | None:
    """Parse a host[:port] authority with default port normalization; reject invalid syntax."""
    cleaned = raw_authority.strip()
    if not cleaned or "/" in cleaned or "@" in cleaned or any(ch.isspace() for ch in cleaned):
        return None
    parsed = urlsplit(f"{scheme}://{cleaned}")
    if (
        not parsed.hostname
        or parsed.path
        or parsed.query
        or parsed.fragment
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    default_port = 443 if scheme == "https" else 80
    return parsed.hostname.lower(), (port if port is not None else default_port)


def _expected_origin_scheme(websocket: WebSocket, *, cookie_secure: bool) -> str:
    """Determine the authoritative expected Origin scheme without trusting arbitrary clients."""
    if cookie_secure:
        return "https"
    if websocket.url.scheme == "wss":
        return "https"
    peer_host = websocket.client.host if websocket.client else None
    if _is_trusted_proxy_peer(peer_host):
        forwarded_proto = (
            (websocket.headers.get("x-forwarded-proto") or "")
            .split(",")[0]
            .strip()
            .lower()
        )
        if forwarded_proto in ("http", "https"):
            return forwarded_proto
    return "http"


def is_valid_websocket_origin(websocket: WebSocket, *, cookie_secure: bool) -> bool:
    """Validate WebSocket Origin header against authoritative Host and trusted scheme."""
    host_header = (websocket.headers.get("host") or "").strip()
    expected_scheme = _expected_origin_scheme(websocket, cookie_secure=cookie_secure)
    expected_host_port = _normalize_host_port(host_header, expected_scheme)
    if expected_host_port is None:
        return False

    origin_header = websocket.headers.get("origin")
    if origin_header is None:
        # Non-browser clients (e.g., ASGI TestClient) may omit Origin; browsers always send it.
        return True

    cleaned_origin = origin_header.strip()
    if not cleaned_origin or cleaned_origin.lower() == "null":
        return False

    parsed = urlsplit(cleaned_origin)
    origin_scheme = parsed.scheme.lower()
    if origin_scheme not in ("http", "https"):
        return False
    if (
        not parsed.netloc
        or parsed.path
        or parsed.query
        or parsed.fragment
        or parsed.username is not None
        or parsed.password is not None
    ):
        return False

    if origin_scheme != expected_scheme:
        return False

    origin_host_port = _normalize_host_port(parsed.netloc, origin_scheme)
    return origin_host_port == expected_host_port


async def _reject_ws(websocket: WebSocket, code: int, reason: str) -> None:
    """Accept handshake and close immediately with the exact custom RFC 6455 close code."""
    await websocket.accept()
    await websocket.close(code=code, reason=reason)


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    """Single multiplexed real-time WebSocket channel authenticated via HttpOnly cookie."""
    settings = getattr(websocket.app.state, "settings", None)
    cookie_name = getattr(settings, "session_cookie_name", DEFAULT_SESSION_COOKIE_NAME)
    cookie_secure = bool(getattr(settings, "session_cookie_secure", False))

    # 1. Reject ALL query parameters on /ws to prevent credential leaks in proxy logs
    if websocket.query_params:
        await _reject_ws(
            websocket,
            WS_CLOSE_UNAUTHORIZED,
            "Query parameters are forbidden",
        )
        return

    # 2. Enforce strict same-origin validation (CSWSH protection)
    if not is_valid_websocket_origin(websocket, cookie_secure=cookie_secure):
        await _reject_ws(websocket, WS_CLOSE_UNAUTHORIZED, "Invalid origin")
        return

    session_validator = getattr(websocket.app.state, "auth_service", None) or getattr(
        websocket.app.state, "session_service", None
    )
    if session_validator is None:
        await _reject_ws(websocket, 1011, "Authentication service unavailable")
        return

    # 3. Authenticate via HttpOnly session cookie
    raw_token = websocket.cookies.get(cookie_name)
    try:
        user = await run_in_threadpool(session_validator.validate_session, raw_token)
    except UnauthorizedError:
        await _reject_ws(websocket, WS_CLOSE_UNAUTHORIZED, "Unauthorized")
        return
    except DatabaseUnavailableError:
        await _reject_ws(websocket, 1011, "Database unavailable")
        return

    if user.must_change_password:
        await _reject_ws(
            websocket,
            WS_CLOSE_PASSWORD_CHANGE_REQUIRED,
            "Password change required",
        )
        return

    manager: ConnectionManager = websocket.app.state.ws_manager
    await manager.connect(user.id, websocket)
    try:
        # 4. Post-registration re-verification closes handshake-vs-revocation race window
        try:
            rechecked = await run_in_threadpool(session_validator.validate_session, raw_token)
        except UnauthorizedError:
            with contextlib.suppress(Exception):
                await websocket.send_json(
                    build_ws_envelope(
                        "session.revoked",
                        {"reason_da": DEFAULT_REVOCATION_REASON_DA},
                    )
                )
            await websocket.close(code=WS_CLOSE_UNAUTHORIZED, reason="Unauthorized")
            return
        except DatabaseUnavailableError:
            await websocket.close(code=1011, reason="Database unavailable")
            return

        if rechecked.must_change_password:
            await websocket.close(
                code=WS_CLOSE_PASSWORD_CHANGE_REQUIRED,
                reason="Password change required",
            )
            return

        # 5. Receive loop handling text frames, binary frames, and disconnects cleanly
        while True:
            frame = await websocket.receive()
            frame_type = frame.get("type")
            if frame_type == "websocket.disconnect":
                break
            if frame_type != "websocket.receive":
                continue
            if frame.get("bytes") is not None:
                await websocket.close(
                    code=WS_CLOSE_UNSUPPORTED_DATA,
                    reason="Binary frames are not supported",
                )
                break
            text = frame.get("text")
            if text is not None and text.strip().lower() == "ping":
                await websocket.send_json(build_ws_envelope("pong", {}))
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(user.id, websocket)
