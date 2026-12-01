"""Integration & isolation regression tests for shared pytest fixtures (`conftest.py`, T020)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import tests.conftest as conftest_mod
from bodyshift.config import DEFAULT_SESSION_COOKIE_NAME
from bodyshift.data.db import close_pool, create_pool
from bodyshift.presentation.ws.manager import WS_CLOSE_UNAUTHORIZED


@pytest.mark.asyncio
async def test_async_client_health_returns_200(async_client: httpx.AsyncClient) -> None:
    response = await async_client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "connected"}


@pytest.mark.asyncio
async def test_multiple_async_clients_share_single_lifespan_and_vapid_keys(
    started_app: FastAPI,
    async_client: httpx.AsyncClient,
    manager_client: httpx.AsyncClient,
    employee_client: httpx.AsyncClient,
) -> None:
    """Combined async client fixtures must share one lifespan and never overwrite `app.state`."""
    ws_manager_before = started_app.state.ws_manager
    settings_service_before = started_app.state.store_settings_service

    unauth = await async_client.get("/api/v1/store-settings")
    assert unauth.status_code == 401

    employee_get = await employee_client.get("/api/v1/store-settings")
    assert employee_get.status_code == 200
    assert employee_get.json()["timezone"] == "Europe/Copenhagen"

    employee_put = await employee_client.put(
        "/api/v1/store-settings",
        json={"store_name": "Unauthorized Edit"},
    )
    assert employee_put.status_code == 403
    assert employee_put.json()["code"] == "FORBIDDEN_ROLE"

    manager_put = await manager_client.put(
        "/api/v1/store-settings",
        json={"store_name": "The Body Shop – Frederiksberg Test"},
    )
    assert manager_put.status_code == 200
    assert manager_put.json()["store_name"] == "The Body Shop – Frederiksberg Test"

    # Lifespan was not re-entered or replaced
    assert started_app.state.ws_manager is ws_manager_before
    assert started_app.state.store_settings_service is settings_service_before

    # VAPID keys were auto-provisioned during `started_app` lifespan
    pub, priv = started_app.state.store_settings_service.ensure_vapid_keys()
    assert pub and priv


@pytest.mark.asyncio
async def test_login_as_helper_authenticates_client_via_cookie(
    async_client: httpx.AsyncClient,
    login_as: Callable[..., Any],
) -> None:
    token = await login_as(async_client, "jasmina@bodyshift.dk")
    assert token
    assert async_client.cookies.get(DEFAULT_SESSION_COOKIE_NAME) == token

    response = await async_client.get("/api/v1/store-settings")
    assert response.status_code == 200


def test_sync_client_and_create_employee_session_work_with_websocket(
    sync_client: TestClient,
    create_employee_session: Callable[..., str],
) -> None:
    token = create_employee_session("anna@bodyshift.dk")
    sync_client.cookies.set(DEFAULT_SESSION_COOKIE_NAME, token)
    with sync_client.websocket_connect("/ws") as ws:
        ws.send_text("ping")
        reply = ws.receive_json()
        assert reply["event"] == "pong"

    sync_client.cookies.clear()
    with sync_client.websocket_connect("/ws") as ws:
        msg = ws.receive()
        assert msg["type"] == "websocket.close"
        assert msg["code"] == WS_CLOSE_UNAUTHORIZED


def test_make_schema_bound_url_merges_existing_query_and_options() -> None:
    plain = conftest_mod.make_schema_bound_url(
        "postgresql://user:pw@db:5432/bodyshift",
        "test_bs_abc",
    )
    assert parse_qs(urlsplit(plain).query)["options"] == ["-csearch_path=test_bs_abc"]

    with_existing = conftest_mod.make_schema_bound_url(
        "postgresql://user:pw@db:5432/bodyshift?sslmode=disable&options=-ctimezone%3DUTC+-csearch_path%3Dpublic",
        "test_bs_xyz",
    )
    parsed = parse_qs(urlsplit(with_existing).query)
    assert parsed["sslmode"] == ["disable"]
    assert parsed["options"] == ["-ctimezone=UTC -csearch_path=test_bs_xyz"]


def test_provision_isolated_schema_cleans_up_on_partial_setup_failure(
    test_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If `create_pool(schema_url)` or `apply_schema` fails, schema and pools are still cleaned."""
    real_create_pool = conftest_mod.create_pool
    call_count = 0
    closed_pools: list[Any] = []
    real_close_pool = conftest_mod.close_pool

    def failing_second_pool(*args: Any, **kwargs: Any) -> Any:
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise RuntimeError("Simulated schema pool failure")
        return real_create_pool(*args, **kwargs)

    def tracking_close_pool(pool: Any) -> None:
        if pool is not None:
            closed_pools.append(pool)
        real_close_pool(pool)

    monkeypatch.setattr(conftest_mod, "create_pool", failing_second_pool)
    monkeypatch.setattr(conftest_mod, "close_pool", tracking_close_pool)

    with (
        pytest.raises(RuntimeError, match="Simulated schema pool failure"),
        conftest_mod.provision_isolated_schema(test_database_url, seed=False),
    ):
        pass  # pragma: no cover

    # Admin pool was closed and zero test_bs_* schemas were leaked
    assert len(closed_pools) == 1
    verify_pool = create_pool(test_database_url, min_size=1, max_size=2)
    try:
        with verify_pool.connection() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT schema_name FROM information_schema.schemata "
                "WHERE schema_name LIKE 'test_bs_%'"
            )
            assert cur.fetchall() == []
    finally:
        close_pool(verify_pool)
