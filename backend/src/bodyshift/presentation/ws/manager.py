"""In-memory WebSocket ConnectionManager for real-time BodyShift events.

Layer 1 (presentation) ONLY: tracks live sockets by employee_id, broadcasts typed
JSON envelopes, enforces immediate session revocation (session.revoked + 4401),
and supports graceful shutdown cleanup.

Note (research.md R-10): Single-process in-memory state is intentional for MVP's
single-store scale (~5-25 staff).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import WebSocket

logger = logging.getLogger(__name__)

WS_CLOSE_UNAUTHORIZED = 4401
WS_CLOSE_PASSWORD_CHANGE_REQUIRED = 4403
WS_CLOSE_UNSUPPORTED_DATA = 1003
WS_CLOSE_GOING_AWAY = 1001
DEFAULT_REVOCATION_REASON_DA = "Din konto er blevet deaktiveret."


def build_ws_envelope(event: str, data: dict[str, Any]) -> dict[str, Any]:
    """Construct the canonical server-to-client WebSocket JSON envelope."""
    timestamp = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return {
        "event": event,
        "timestamp": timestamp,
        "data": data,
    }


def _log_background_task_error(task: asyncio.Task[Any]) -> None:
    """Retrieve and log any unexpected error from scheduled async WS tasks."""
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        logger.exception("Unhandled error in scheduled WebSocket task", exc_info=exc)


class ConnectionManager:
    """Tracks active WebSocket connections keyed by employee_id."""

    def __init__(self) -> None:
        self._connections: dict[UUID, set[WebSocket]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock: asyncio.Lock | None = None
        self._background_tasks: set[asyncio.Task[Any]] = set()

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    def bind_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind the running asyncio event loop so sync threads can schedule dispatches."""
        self._loop = loop
        self._lock = asyncio.Lock()

    async def connect(self, employee_id: UUID, websocket: WebSocket) -> None:
        """Accept a validated WebSocket handshake and register it under employee_id."""
        if self._loop is None:
            self._loop = asyncio.get_running_loop()
        await websocket.accept()
        async with self._get_lock():
            self._connections.setdefault(employee_id, set()).add(websocket)

    def disconnect(self, employee_id: UUID, websocket: WebSocket) -> None:
        """Remove a closed or broken WebSocket from the active registry."""
        sockets = self._connections.get(employee_id)
        if not sockets:
            return
        sockets.discard(websocket)
        if not sockets:
            self._connections.pop(employee_id, None)

    def active_connection_count(self, employee_id: UUID | None = None) -> int:
        """Return total active socket count (or count for one specific employee)."""
        if employee_id is not None:
            return len(self._connections.get(employee_id, ()))
        return sum(len(sockets) for sockets in self._connections.values())

    def connected_employee_ids(self) -> set[UUID]:
        """Return the set of employee IDs with at least one active WebSocket."""
        return set(self._connections.keys())

    async def send_to_employees(
        self,
        employee_ids: Sequence[UUID],
        event: str,
        data: dict[str, Any],
    ) -> int:
        """Deliver a JSON event envelope to all active sockets of target employees."""
        envelope = build_ws_envelope(event, data)
        seen_ids = set(employee_ids)

        async with self._get_lock():
            snapshot: list[tuple[UUID, WebSocket]] = [
                (emp_id, ws)
                for emp_id in seen_ids
                for ws in self._connections.get(emp_id, ())
            ]

        delivered = 0
        for emp_id, ws in snapshot:
            try:
                await ws.send_json(envelope)
                delivered += 1
            except Exception:
                logger.debug("Removing broken WebSocket for employee %s", emp_id)
                async with self._get_lock():
                    self.disconnect(emp_id, ws)
        return delivered

    async def broadcast(
        self,
        event: str,
        data: dict[str, Any],
        *,
        recipient_ids: Sequence[UUID] | None = None,
    ) -> int:
        """Send a JSON event envelope to specified recipients or all connected users."""
        if recipient_ids is None:
            async with self._get_lock():
                targets = list(self._connections.keys())
        else:
            targets = list(recipient_ids)
        if not targets:
            return 0
        return await self.send_to_employees(targets, event, data)

    async def revoke_employee(
        self,
        employee_id: UUID,
        *,
        reason_da: str = DEFAULT_REVOCATION_REASON_DA,
    ) -> int:
        """Send `session.revoked` and close all active sockets for an employee with 4401."""
        async with self._get_lock():
            sockets = list(self._connections.pop(employee_id, ()))
        if not sockets:
            return 0

        envelope = build_ws_envelope("session.revoked", {"reason_da": reason_da})
        closed = 0
        for ws in sockets:
            try:
                await ws.send_json(envelope)
            except Exception:
                logger.debug("Could not deliver session.revoked frame to %s", employee_id)
            try:
                await ws.close(code=WS_CLOSE_UNAUTHORIZED, reason="Unauthorized")
            except Exception:
                logger.debug("WebSocket already closed during revocation for %s", employee_id)
            closed += 1
        return closed

    async def close_all(
        self,
        *,
        code: int = WS_CLOSE_GOING_AWAY,
        reason: str = "Server shutting down",
    ) -> int:
        """Gracefully close all active WebSockets (called during FastAPI lifespan shutdown)."""
        async with self._get_lock():
            all_sockets = [
                ws
                for sockets in self._connections.values()
                for ws in sockets
            ]
            self._connections.clear()

        closed = 0
        for ws in all_sockets:
            try:
                await ws.close(code=code, reason=reason)
            except Exception:
                logger.debug("WebSocket already closed during server shutdown")
            closed += 1
        return closed

    def _spawn_tracked_task(
        self,
        loop: asyncio.AbstractEventLoop,
        coro: Coroutine[Any, Any, Any],
    ) -> None:
        task = loop.create_task(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        task.add_done_callback(_log_background_task_error)

    def _schedule_coro(self, coro: Coroutine[Any, Any, Any]) -> None:
        """Schedule an async coroutine safely from either the event loop or a worker thread."""
        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        if running_loop is not None and running_loop.is_running():
            self._spawn_tracked_task(running_loop, coro)
            return

        if self._loop is not None and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._spawn_tracked_task, self._loop, coro)
            return

        # No active event loop (e.g., synchronous unit test): avoid leaked coroutine warning
        coro.close()

    def schedule_broadcast(
        self,
        event: str,
        recipient_ids: Sequence[UUID] | None,
        data: dict[str, Any],
    ) -> None:
        """Sync-safe hook for NotificationService to emit real-time WebSocket events."""
        self._schedule_coro(self.broadcast(event, data, recipient_ids=recipient_ids))

    def schedule_revoke_employee(
        self,
        employee_id: UUID,
        reason_da: str = DEFAULT_REVOCATION_REASON_DA,
    ) -> None:
        """Sync-safe hook for EmployeeService deactivation to terminate sockets immediately."""
        self._schedule_coro(self.revoke_employee(employee_id, reason_da=reason_da))
