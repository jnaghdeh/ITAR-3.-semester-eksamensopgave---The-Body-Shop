"""Shared pytest fixtures for BodyShift integration, contract, and security tests (T020).

All PostgreSQL tests run inside isolated temporary schemas (`CREATE SCHEMA` /
`DROP SCHEMA CASCADE`) so the development `public` schema is never truncated or mutated.
Provides:
- Isolated schema & Frederiksberg Centret seed fixtures (`db_schema`, `empty_db_schema`)
  with fail-safe pool and schema cleanup even on partial setup failure
- Single lifespan-active FastAPI app (`started_app`) shared across `async_client`,
  `manager_client`, and `employee_client` (zero duplicate lifespans or overwritten
  `app.state` services)
- Independent synchronous `TestClient` (`sync_client`) for WebSocket `/ws` tests
- Direct PostgreSQL session and cookie login helpers (`create_employee_session`,
  `login_as`) usable both before and after `/api/v1/auth/login` is implemented.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bodyshift.business.services.session_service import hash_session_token
from bodyshift.config import DEFAULT_SESSION_COOKIE_NAME, Settings
from bodyshift.data.db import apply_schema, close_pool, create_pool
from bodyshift.data.seed import seed_database
from bodyshift.data.uow import UnitOfWorkFactory, make_uow_factory
from bodyshift.main import create_app

DEFAULT_TEST_SEED_PASSWORD = (
    os.getenv("SEED_DEV_PASSWORD", "").strip() or "BodyShiftTestPass2026!"
)

DEMO_EMAILS = {
    "anna": "anna@bodyshift.dk",
    "jasmina": "jasmina@bodyshift.dk",
    "freja": "freja@bodyshift.dk",
    "maja": "maja@bodyshift.dk",
    "sofie": "sofie@bodyshift.dk",
}


@dataclass(frozen=True, slots=True)
class TestDatabaseHandle:
    """Handle to an isolated temporary PostgreSQL schema provisioned for a test."""

    pool: Any
    database_url: str
    schema_name: str
    uow_factory: UnitOfWorkFactory
    seed_password: str


def get_test_database_url() -> str | None:
    """Return a configured PostgreSQL URI from TEST_DATABASE_URL or DATABASE_URL."""
    for env_key in ("TEST_DATABASE_URL", "DATABASE_URL"):
        raw = os.getenv(env_key, "").strip()
        if raw.startswith(("postgresql://", "postgres://")):
            return raw
    return None


def make_schema_bound_url(base_url: str, schema_name: str) -> str:
    """Bind psycopg connections to an isolated PostgreSQL schema via `options=search_path`.

    Safely merges into any existing query parameters or `options` flags without
    emitting duplicate `options=` keys.
    """
    parts = urlsplit(base_url)
    query_pairs = parse_qsl(parts.query, keep_blank_values=True)
    updated_pairs: list[tuple[str, str]] = []
    merged_options = False

    for key, value in query_pairs:
        if key == "options":
            filtered_tokens = [
                tok
                for tok in value.split()
                if not tok.startswith("-csearch_path=")
            ]
            filtered_tokens.append(f"-csearch_path={schema_name}")
            updated_pairs.append(("options", " ".join(filtered_tokens)))
            merged_options = True
        else:
            updated_pairs.append((key, value))

    if not merged_options:
        updated_pairs.append(("options", f"-csearch_path={schema_name}"))

    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(updated_pairs), parts.fragment)
    )


@contextmanager
def provision_isolated_schema(
    base_url: str,
    *,
    seed: bool = True,
    seed_password: str = DEFAULT_TEST_SEED_PASSWORD,
    today: date | None = None,
) -> Iterator[TestDatabaseHandle]:
    """Create a temporary schema, apply 001_schema.sql, optionally seed, and always clean up.

    Guarantees `schema_pool` closure, `DROP SCHEMA IF EXISTS ... CASCADE`, and
    `admin_pool` closure even if pool creation, DDL application, seeding, or the test fails.
    """
    schema_name = f"test_bs_{uuid4().hex[:12]}"
    admin_pool = create_pool(base_url, min_size=1, max_size=2)
    schema_created = False
    schema_pool: Any | None = None

    try:
        with admin_pool.connection() as conn, conn.transaction():
            conn.execute(f"CREATE SCHEMA {schema_name}")
        schema_created = True

        schema_url = make_schema_bound_url(base_url, schema_name)
        schema_pool = create_pool(schema_url, min_size=1, max_size=6)

        apply_schema(schema_pool)
        if seed:
            seed_database(
                schema_pool,
                seed_dev_password=seed_password,
                today=today,
            )

        yield TestDatabaseHandle(
            pool=schema_pool,
            database_url=schema_url,
            schema_name=schema_name,
            uow_factory=make_uow_factory(schema_pool),
            seed_password=seed_password,
        )
    finally:
        close_pool(schema_pool)
        try:
            if schema_created:
                with admin_pool.connection() as conn, conn.transaction():
                    conn.execute(f"DROP SCHEMA IF EXISTS {schema_name} CASCADE")
        finally:
            close_pool(admin_pool)


def create_direct_session_token(
    uow_factory: UnitOfWorkFactory,
    employee_ref: str | UUID,
    *,
    expires_in: timedelta = timedelta(days=7),
    user_agent: str = "pytest-fixture",
) -> str:
    """Insert a server-side session row directly in PostgreSQL and return the raw cookie token.

    Accepts either an employee UUID or a work email address (case-insensitive).
    """
    with uow_factory() as uow:
        if isinstance(employee_ref, UUID):
            employee_id = employee_ref
        else:
            with uow.conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM employees WHERE LOWER(email) = LOWER(%s)",
                    (employee_ref.strip(),),
                )
                row = cur.fetchone()
                if row is None:
                    raise LookupError(f"Seeded/test employee not found: {employee_ref!r}")
                employee_id = row["id"]

        raw_token = secrets.token_urlsafe(32)
        token_hash = hash_session_token(raw_token)
        expires_at = datetime.now(UTC) + expires_in
        uow.sessions.create_session(
            token_hash=token_hash,
            employee_id=employee_id,
            expires_at=expires_at,
            user_agent=user_agent,
        )
    return raw_token


@pytest.fixture(scope="session")
def test_database_url() -> str:
    """Resolve PostgreSQL connection URI for DB-backed tests, or skip cleanly when absent."""
    url = get_test_database_url()
    if url is None:
        pytest.skip("DATABASE_URL / TEST_DATABASE_URL is not configured for PostgreSQL tests.")
    return url


@pytest.fixture(scope="session")
def seed_password() -> str:
    """Return the non-hardcoded test seed password."""
    return DEFAULT_TEST_SEED_PASSWORD


@pytest.fixture
def db_schema(
    test_database_url: str,
    seed_password: str,
) -> Iterator[TestDatabaseHandle]:
    """Provision an isolated PostgreSQL schema with 001_schema.sql and Frederiksberg seed data."""
    with provision_isolated_schema(
        test_database_url,
        seed=True,
        seed_password=seed_password,
    ) as handle:
        yield handle


@pytest.fixture
def empty_db_schema(
    test_database_url: str,
    seed_password: str,
) -> Iterator[TestDatabaseHandle]:
    """Provision an isolated PostgreSQL schema with 001_schema.sql applied and zero seed rows."""
    with provision_isolated_schema(
        test_database_url,
        seed=False,
        seed_password=seed_password,
    ) as handle:
        yield handle


@pytest.fixture
def test_settings(db_schema: TestDatabaseHandle) -> Settings:
    """Build runtime Settings bound to the test's isolated PostgreSQL schema."""
    return Settings(
        database_url=db_schema.database_url,
        session_cookie_name=DEFAULT_SESSION_COOKIE_NAME,
        session_cookie_secure=False,
        session_ttl_days=7,
        seed_dev_password=db_schema.seed_password,
    )


@pytest.fixture
def app(db_schema: TestDatabaseHandle, test_settings: Settings) -> FastAPI:
    """Create an unstarted BodyShift FastAPI app backed by the isolated seeded test pool."""
    return create_app(
        settings=test_settings,
        pool=db_schema.pool,
        init_db=False,
    )


@pytest_asyncio.fixture
async def started_app(app: FastAPI) -> AsyncIterator[FastAPI]:
    """Single lifespan-active FastAPI app shared across all async HTTP client fixtures.

    Prevents duplicate lifespan execution and overwritten `app.state` services when a
    test injects multiple client fixtures (e.g., `async_client` + `manager_client` +
    `employee_client`) together, and mirrors production startup by ensuring VAPID keys exist.
    """
    async with app.router.lifespan_context(app):
        app.state.store_settings_service.ensure_vapid_keys()
        yield app


@pytest_asyncio.fixture
async def async_client(started_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """Unauthenticated `httpx.AsyncClient` bound to the single lifespan-active `started_app`."""
    transport = httpx.ASGITransport(app=started_app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as client:
        yield client


@pytest.fixture
def sync_client(
    db_schema: TestDatabaseHandle,
    test_settings: Settings,
) -> Iterator[TestClient]:
    """Lifespan-aware synchronous `TestClient` (ideal for WebSocket `/ws` tests).

    Uses its own FastAPI app instance over the shared isolated `db_schema.pool` so it
    can never overwrite `started_app.state` if combined with async client fixtures.
    """
    sync_app = create_app(
        settings=test_settings,
        pool=db_schema.pool,
        init_db=False,
    )
    with TestClient(sync_app, base_url="http://testserver") as client:
        sync_app.state.store_settings_service.ensure_vapid_keys()
        yield client


@pytest.fixture
def create_employee_session(
    db_schema: TestDatabaseHandle,
) -> Callable[..., str]:
    """Return a helper that inserts a PostgreSQL session row and returns its raw cookie token."""

    def _create(
        employee_ref: str | UUID,
        *,
        expires_in: timedelta = timedelta(days=7),
        user_agent: str = "pytest-fixture",
    ) -> str:
        return create_direct_session_token(
            db_schema.uow_factory,
            employee_ref,
            expires_in=expires_in,
            user_agent=user_agent,
        )

    return _create


@pytest_asyncio.fixture
async def login_as(
    db_schema: TestDatabaseHandle,
    test_settings: Settings,
) -> Callable[..., Any]:
    """Cookie login helper for `httpx.AsyncClient`.

    Uses `POST /api/v1/auth/login` once available; falls back to direct PostgreSQL
    session creation when running before `/auth/login` is registered or when
    `direct_session=True` is explicitly requested.
    """

    async def _login(
        client: httpx.AsyncClient,
        email: str,
        password: str | None = None,
        *,
        direct_session: bool = False,
    ) -> str:
        cookie_name = test_settings.session_cookie_name
        if not direct_session:
            response = await client.post(
                "/api/v1/auth/login",
                json={
                    "email": email,
                    "password": password if password is not None else db_schema.seed_password,
                },
            )
            if response.status_code == 200:
                token = response.cookies.get(cookie_name) or client.cookies.get(cookie_name)
                assert token, f"Expected '{cookie_name}' cookie from /api/v1/auth/login"
                return token
            if response.status_code != 404:
                raise AssertionError(
                    f"Login failed for {email!r}: HTTP {response.status_code} {response.text}"
                )

        raw_token = create_direct_session_token(db_schema.uow_factory, email)
        client.cookies.set(cookie_name, raw_token)
        return raw_token

    return _login


@pytest_asyncio.fixture
async def manager_client(
    started_app: FastAPI,
    db_schema: TestDatabaseHandle,
    test_settings: Settings,
) -> AsyncIterator[httpx.AsyncClient]:
    """`httpx.AsyncClient` pre-authenticated as Butikschef (`anna@bodyshift.dk`)."""
    token = create_direct_session_token(db_schema.uow_factory, DEMO_EMAILS["anna"])
    transport = httpx.ASGITransport(app=started_app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
        cookies={test_settings.session_cookie_name: token},
    ) as client:
        yield client


@pytest_asyncio.fixture
async def employee_client(
    started_app: FastAPI,
    db_schema: TestDatabaseHandle,
    test_settings: Settings,
) -> AsyncIterator[httpx.AsyncClient]:
    """`httpx.AsyncClient` pre-authenticated as Butiksmedarbejder (`freja@bodyshift.dk`)."""
    token = create_direct_session_token(db_schema.uow_factory, DEMO_EMAILS["freja"])
    transport = httpx.ASGITransport(app=started_app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
        cookies={test_settings.session_cookie_name: token},
    ) as client:
        yield client
