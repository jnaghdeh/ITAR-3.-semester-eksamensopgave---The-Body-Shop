"""Automated regression and adversarial security tests for Batch 3 (T015-T019).

All live PostgreSQL 17 tests run inside isolated temporary schemas (`CREATE SCHEMA` /
`DROP SCHEMA CASCADE`) and NEVER truncate, reset, or mutate the `public` schema.
"""

from __future__ import annotations

import ast
import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from py_vapid import Vapid
from pydantic import ValidationError as PydanticValidationError
from starlette.websockets import WebSocketDisconnect

from bodyshift.business.exceptions import (
    ComplianceViolationError,
    ConflictError,
    DatabaseUnavailableError,
    ForbiddenError,
    NotFoundError,
    PasswordChangeRequiredError,
    UnauthorizedError,
    ValidationError,
)
from bodyshift.business.models import (
    ComplianceWarningData,
    NotificationInput,
    StoreOpeningHour,
)
from bodyshift.business.services.health_service import HealthService
from bodyshift.business.services.notification_service import NotificationService
from bodyshift.business.services.session_service import (
    SessionService,
    hash_session_token,
)
from bodyshift.business.services.store_settings_service import (
    StoreSettingsService,
    generate_vapid_keypair,
    normalize_vapid_subject,
    validate_vapid_keypair,
)
from bodyshift.config import Settings
from bodyshift.data.db import (
    DataUnavailableError,
    apply_schema,
    close_pool,
    create_pool,
)
from bodyshift.data.records import (
    EmployeeRecord,
    NewNotificationRecord,
    NotificationPreferencesRecord,
    NotificationRecord,
    SessionRecord,
    SessionWithEmployeeRecord,
    ShiftTypeRecord,
    StoreOpeningHourRecord,
    StoreSettingsRecord,
)
from bodyshift.data.seed import (
    _is_closed_danish_holiday,
    _is_new_years_eve,
    seed_database,
)
from bodyshift.data.uow import make_uow_factory
from bodyshift.main import create_app
from bodyshift.presentation.api.routes import health as health_routes
from bodyshift.presentation.api.routes import store_settings as store_settings_routes
from bodyshift.presentation.errors import register_exception_handlers
from bodyshift.presentation.openapi import build_openapi_303_schema
from bodyshift.presentation.schemas.common import OverrideInput
from bodyshift.presentation.ws import router as ws_routes
from bodyshift.presentation.ws.manager import (
    WS_CLOSE_PASSWORD_CHANGE_REQUIRED,
    WS_CLOSE_UNAUTHORIZED,
    WS_CLOSE_UNSUPPORTED_DATA,
    ConnectionManager,
)
from bodyshift.presentation.ws.router import is_valid_websocket_origin

SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "bodyshift"
OPENAPI_CONTRACT_PATH = (
    Path(__file__).resolve().parents[2]
    / "specs"
    / "001-bodyshift-mvp"
    / "contracts"
    / "openapi.yaml"
)


# =============================================================================
# In-Memory Fakes for Pure Unit Tests (Zero DB required)
# =============================================================================


class FakeStoreSettingsRepo:
    def __init__(self) -> None:
        self.settings: StoreSettingsRecord | None = StoreSettingsRecord(
            id=1,
            store_name="The Body Shop – Frederiksberg Centret",
            timezone="Europe/Copenhagen",
            supplement_evening_dkk=Decimal("29.00"),
            supplement_saturday_dkk=Decimal("52.00"),
            supplement_sunday_holiday_dkk=Decimal("58.00"),
            weekly_wage_budget_dkk=Decimal("28500.00"),
            vapid_public_key=None,
            vapid_private_key=None,
            updated_at=datetime.now(UTC),
        )
        self.hours: list[StoreOpeningHourRecord] = [
            StoreOpeningHourRecord(0, True, time(10, 0), time(19, 0), True),
            StoreOpeningHourRecord(5, True, time(10, 0), time(16, 30), True),
        ]
        self.shift_types: list[ShiftTypeRecord] = [
            ShiftTypeRecord(uuid4(), "AABNEVAGT", "Åbnevagt", "#1B5E20", 1),
        ]

    def get_settings(self) -> StoreSettingsRecord | None:
        return self.settings

    def update_settings(self, **kwargs: Any) -> StoreSettingsRecord:
        assert self.settings is not None
        current = self.settings
        self.settings = StoreSettingsRecord(
            id=1,
            store_name=kwargs.get("store_name", current.store_name),
            timezone=current.timezone,
            supplement_evening_dkk=kwargs.get(
                "supplement_evening_dkk", current.supplement_evening_dkk
            ),
            supplement_saturday_dkk=kwargs.get(
                "supplement_saturday_dkk", current.supplement_saturday_dkk
            ),
            supplement_sunday_holiday_dkk=kwargs.get(
                "supplement_sunday_holiday_dkk", current.supplement_sunday_holiday_dkk
            ),
            weekly_wage_budget_dkk=kwargs.get(
                "weekly_wage_budget_dkk", current.weekly_wage_budget_dkk
            ),
            vapid_public_key=current.vapid_public_key,
            vapid_private_key=current.vapid_private_key,
            updated_at=datetime.now(UTC),
        )
        return self.settings

    def save_vapid_keys(self, pub: str, priv: str) -> StoreSettingsRecord:
        assert self.settings is not None
        current = self.settings
        self.settings = StoreSettingsRecord(
            id=1,
            store_name=current.store_name,
            timezone=current.timezone,
            supplement_evening_dkk=current.supplement_evening_dkk,
            supplement_saturday_dkk=current.supplement_saturday_dkk,
            supplement_sunday_holiday_dkk=current.supplement_sunday_holiday_dkk,
            weekly_wage_budget_dkk=current.weekly_wage_budget_dkk,
            vapid_public_key=pub,
            vapid_private_key=priv,
            updated_at=datetime.now(UTC),
        )
        return self.settings

    def save_vapid_keys_if_missing(self, pub: str, priv: str) -> StoreSettingsRecord:
        assert self.settings is not None
        if self.settings.vapid_public_key is None and self.settings.vapid_private_key is None:
            return self.save_vapid_keys(pub, priv)
        return self.settings

    def get_opening_hours(self) -> list[StoreOpeningHourRecord]:
        return list(self.hours)

    def update_opening_hours(
        self, hours: Sequence[StoreOpeningHourRecord]
    ) -> list[StoreOpeningHourRecord]:
        by_day = {h.weekday: h for h in self.hours}
        for item in hours:
            by_day[item.weekday] = item
        self.hours = [by_day[day] for day in sorted(by_day)]
        return list(self.hours)

    def list_shift_types(self) -> list[ShiftTypeRecord]:
        return list(self.shift_types)


class FakeNotificationRepo:
    def __init__(self) -> None:
        self.items: dict[UUID, NotificationRecord] = {}
        self.prefs: dict[UUID, NotificationPreferencesRecord] = {}

    def create_notifications(
        self, items: Sequence[NewNotificationRecord]
    ) -> list[NotificationRecord]:
        created: list[NotificationRecord] = []
        now = datetime.now(UTC)
        for item in items:
            rec = NotificationRecord(
                id=uuid4(),
                recipient_id=item.recipient_id,
                category=item.category,
                title_da=item.title_da,
                body_da=item.body_da,
                link_path=item.link_path,
                is_read=False,
                created_at=now,
            )
            self.items[rec.id] = rec
            created.append(rec)
        return created

    def get_by_id(self, notification_id: UUID) -> NotificationRecord | None:
        return self.items.get(notification_id)

    def list_for_employee(
        self, employee_id: UUID, *, limit: int = 50, unread_only: bool = False
    ) -> list[NotificationRecord]:
        rows = [
            n
            for n in self.items.values()
            if n.recipient_id == employee_id and (not unread_only or not n.is_read)
        ]
        return rows[:limit]

    def count_unread(self, employee_id: UUID) -> int:
        return sum(
            1
            for n in self.items.values()
            if n.recipient_id == employee_id and not n.is_read
        )

    def mark_read(self, notification_id: UUID, employee_id: UUID) -> NotificationRecord | None:
        existing = self.items.get(notification_id)
        if existing is None or existing.recipient_id != employee_id:
            return None
        updated = NotificationRecord(
            id=existing.id,
            recipient_id=existing.recipient_id,
            category=existing.category,
            title_da=existing.title_da,
            body_da=existing.body_da,
            link_path=existing.link_path,
            is_read=True,
            created_at=existing.created_at,
        )
        self.items[notification_id] = updated
        return updated

    def get_or_create_preferences(self, employee_id: UUID) -> NotificationPreferencesRecord:
        if employee_id not in self.prefs:
            self.prefs[employee_id] = NotificationPreferencesRecord(
                employee_id=employee_id,
                mute_group_chat=False,
                quiet_on_days_off=True,
                receive_critical_shift_alerts=True,
                web_push_enabled=True,
                updated_at=datetime.now(UTC),
            )
        return self.prefs[employee_id]

    def update_preferences(
        self, employee_id: UUID, **kwargs: Any
    ) -> NotificationPreferencesRecord:
        cur = self.get_or_create_preferences(employee_id)
        updated = NotificationPreferencesRecord(
            employee_id=employee_id,
            mute_group_chat=(
                kwargs["mute_group_chat"]
                if kwargs.get("mute_group_chat") is not None
                else cur.mute_group_chat
            ),
            quiet_on_days_off=(
                kwargs["quiet_on_days_off"]
                if kwargs.get("quiet_on_days_off") is not None
                else cur.quiet_on_days_off
            ),
            receive_critical_shift_alerts=(
                kwargs["receive_critical_shift_alerts"]
                if kwargs.get("receive_critical_shift_alerts") is not None
                else cur.receive_critical_shift_alerts
            ),
            web_push_enabled=(
                kwargs["web_push_enabled"]
                if kwargs.get("web_push_enabled") is not None
                else cur.web_push_enabled
            ),
            updated_at=datetime.now(UTC),
        )
        self.prefs[employee_id] = updated
        return updated


class FakeSessionRepo:
    def __init__(self) -> None:
        self.records: dict[str, SessionWithEmployeeRecord] = {}
        self.deleted_hashes: list[str] = []

    def get_session_with_employee_by_hash(
        self, token_hash: str
    ) -> SessionWithEmployeeRecord | None:
        return self.records.get(token_hash)

    def delete_session(self, token_hash: str) -> bool:
        self.deleted_hashes.append(token_hash)
        return self.records.pop(token_hash, None) is not None


class FakeUoW:
    def __init__(
        self,
        *,
        sessions: FakeSessionRepo | None = None,
        store_settings: FakeStoreSettingsRepo | None = None,
        notifications: FakeNotificationRepo | None = None,
    ) -> None:
        self.sessions = sessions or FakeSessionRepo()
        self.store_settings = store_settings or FakeStoreSettingsRepo()
        self.notifications = notifications or FakeNotificationRepo()

    def __enter__(self) -> FakeUoW:
        return self

    def __exit__(self, *_args: Any) -> bool:
        return False


def _make_employee(
    *,
    role: str = "BUTIKSMEDARBEJDER",
    is_active: bool = True,
    must_change_password: bool = False,
) -> EmployeeRecord:
    now = datetime.now(UTC)
    return EmployeeRecord(
        id=uuid4(),
        full_name="Test Medarbejder",
        email=f"user-{uuid4()}@bodyshift.dk",
        password_hash="hashed",
        role=role,
        contract_weekly_hours=Decimal("20.0"),
        hourly_wage_dkk=Decimal("160.00"),
        is_active=is_active,
        must_change_password=must_change_password,
        calendar_token=None,
        deactivated_at=None if is_active else now,
        created_at=now,
        updated_at=now,
        competencies=("ERFAREN",),
    )


def _make_unit_app(
    *,
    session_repo: FakeSessionRepo | None = None,
    store_repo: FakeStoreSettingsRepo | None = None,
    notif_repo: FakeNotificationRepo | None = None,
    db_healthy: bool = True,
    cookie_secure: bool = False,
) -> tuple[FastAPI, ConnectionManager]:
    s_repo = session_repo or FakeSessionRepo()
    st_repo = store_repo or FakeStoreSettingsRepo()
    n_repo = notif_repo or FakeNotificationRepo()
    uow = FakeUoW(sessions=s_repo, store_settings=st_repo, notifications=n_repo)

    app = FastAPI(title="BodyShift REST API", version="1.0.0")
    app.openapi_version = "3.0.3"
    register_exception_handlers(app)
    ws_manager = ConnectionManager()
    app.state.settings = Settings(
        database_url="postgresql://u:p@localhost:5432/db",
        session_cookie_name="bodyshift_session",
        session_cookie_secure=cookie_secure,
    )
    app.state.ws_manager = ws_manager
    app.state.session_service = SessionService(lambda: uow)  # type: ignore[arg-type]
    app.state.store_settings_service = StoreSettingsService(lambda: uow)  # type: ignore[arg-type]
    app.state.notification_service = NotificationService(
        lambda: uow,  # type: ignore[arg-type]
        event_emitter=ws_manager.schedule_broadcast,
    )

    def _unhealthy_probe() -> bool:
        raise DataUnavailableError("db down")

    app.state.health_service = HealthService((lambda: True) if db_healthy else _unhealthy_probe)
    app.include_router(health_routes.router, prefix="/api/v1")
    app.include_router(store_settings_routes.router, prefix="/api/v1")
    app.include_router(ws_routes.router)
    app.openapi = lambda: build_openapi_303_schema(app)  # type: ignore[method-assign]
    return app, ws_manager


def _assert_valid_openapi_303(doc: dict[str, Any]) -> None:
    """Strictly verify OpenAPI 3.0.3 validity (zero OpenAPI 3.1 / JSON Schema 2020-12 leakage)."""
    assert doc.get("openapi") == "3.0.3"
    assert isinstance(doc.get("info"), dict)
    assert isinstance(doc.get("paths"), dict)
    assert isinstance(doc.get("servers"), list) and len(doc["servers"]) >= 1
    assert doc["servers"][0]["url"] == "http://localhost:8080/api/v1"

    sec_schemes = doc.get("components", {}).get("securitySchemes", {})
    assert "cookieAuth" in sec_schemes
    assert sec_schemes["cookieAuth"]["type"] == "apiKey"
    assert sec_schemes["cookieAuth"]["in"] == "cookie"
    assert doc.get("security") == [{"cookieAuth": []}]

    schemas = doc.get("components", {}).get("schemas", {})

    def _walk_schema(node: Any, path: str) -> None:
        if isinstance(node, list):
            for idx, item in enumerate(node):
                _walk_schema(item, f"{path}[{idx}]")
            return
        if not isinstance(node, dict):
            return

        if "$ref" in node:
            assert set(node.keys()) == {"$ref"}, f"Sibling keys alongside $ref at {path}: {node}"
            ref = node["$ref"]
            assert ref.startswith("#/components/schemas/"), f"Unexpected $ref at {path}: {ref}"
            target = ref.removeprefix("#/components/schemas/")
            assert target in schemas, f"Unresolved $ref {ref} at {path}"

        if "type" in node:
            assert isinstance(node["type"], str), f"Non-string type at {path}: {node['type']}"
            assert node["type"] != "null", f"OpenAPI 3.1 type=null at {path}"
            assert node["type"] in {
                "string",
                "number",
                "integer",
                "boolean",
                "array",
                "object",
            }, f"Invalid OpenAPI 3.0.3 type at {path}: {node['type']}"

        assert "const" not in node, f"OpenAPI 3.1 keyword 'const' at {path}"
        assert "prefixItems" not in node, f"OpenAPI 3.1 keyword 'prefixItems' at {path}"
        assert "$schema" not in node, f"Forbidden '$schema' at {path}"
        assert "x-non-nullable" not in node, f"Unstripped x-non-nullable hint at {path}"

        if "examples" in node:
            assert not isinstance(node["examples"], list), (
                f"OpenAPI 3.1 list 'examples' on Schema Object at {path}"
            )
        if "exclusiveMinimum" in node:
            assert isinstance(node["exclusiveMinimum"], bool), (
                f"OpenAPI 3.1 numeric exclusiveMinimum at {path}"
            )
        if "exclusiveMaximum" in node:
            assert isinstance(node["exclusiveMaximum"], bool), (
                f"OpenAPI 3.1 numeric exclusiveMaximum at {path}"
            )

        for key, val in node.items():
            _walk_schema(val, f"{path}.{key}")

    for name, schema_obj in schemas.items():
        _walk_schema(schema_obj, f"components.schemas.{name}")

    for route_path, path_item in doc["paths"].items():
        for method, op in path_item.items():
            if not isinstance(op, dict):
                continue
            for resp_code, resp in op.get("responses", {}).items():
                for media_type, media in resp.get("content", {}).items():
                    if "schema" in media:
                        _walk_schema(
                            media["schema"],
                            f"paths.{route_path}.{method}.responses.{resp_code}.{media_type}",
                        )
            req_body = op.get("requestBody", {})
            for media_type, media in req_body.get("content", {}).items():
                if "schema" in media:
                    _walk_schema(
                        media["schema"],
                        f"paths.{route_path}.{method}.requestBody.{media_type}",
                    )


# =============================================================================
# Layer Boundary & Secrets Hygiene Check
# =============================================================================


class TestBatch3LayerHygiene:
    def _imports_in_file(self, path: Path) -> list[str]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.append(node.module)
        return found

    def test_strict_downward_boundaries_on_batch3_modules(self) -> None:
        for py_file in (SRC_ROOT / "presentation").rglob("*.py"):
            for mod in self._imports_in_file(py_file):
                assert not mod.startswith(("bodyshift.data", "psycopg")), (
                    f"Presentation file {py_file} must not import {mod}"
                )

        for py_file in (SRC_ROOT / "business").rglob("*.py"):
            for mod in self._imports_in_file(py_file):
                assert not mod.startswith(
                    (
                        "fastapi",
                        "starlette",
                        "psycopg",
                        "pywebpush",
                        "requests",
                        "httpx",
                        "urllib.request",
                        "bodyshift.presentation",
                    )
                ), f"Business file {py_file} must not import {mod}"

        for py_file in (SRC_ROOT / "data").rglob("*.py"):
            for mod in self._imports_in_file(py_file):
                assert not mod.startswith(("bodyshift.business", "bodyshift.presentation")), (
                    f"Data file {py_file} must not import {mod}"
                )

    def test_seed_contains_no_hardcoded_password(self) -> None:
        seed_source = (SRC_ROOT / "data" / "seed.py").read_text(encoding="utf-8")
        assert "BodyShiftDev2026!" not in seed_source


# =============================================================================
# T015: Core Business Services
# =============================================================================


class TestCoreServices:
    def test_health_service_ok_and_503_translation(self) -> None:
        res = HealthService(lambda: True).check_health()
        assert res.status == "ok" and res.database == "connected"

        with pytest.raises(DatabaseUnavailableError):
            HealthService(lambda: False).check_health()

        def _boom() -> bool:
            raise DataUnavailableError("connection refused")

        with pytest.raises(DatabaseUnavailableError):
            HealthService(_boom).check_health()

    def test_vapid_keypair_generation_and_strict_validation(self) -> None:
        pub1, priv1 = generate_vapid_keypair()
        pub2, priv2 = generate_vapid_keypair()
        assert len(pub1) == 87
        assert len(priv1) == 43
        assert validate_vapid_keypair(pub1, priv1) == (pub1, priv1)
        assert Vapid.from_raw(priv1.encode("ascii")).private_key is not None

        # Mismatched public/private pair must be rejected
        with pytest.raises(ValidationError, match="stemmer ikke overens"):
            validate_vapid_keypair(pub1, priv2)

        # Malformed base64 / wrong lengths / invalid curve points must be rejected
        with pytest.raises(ValidationError):
            validate_vapid_keypair("not-a-key", "also-not-a-key")
        with pytest.raises(ValidationError):
            validate_vapid_keypair(pub1[:10], priv1)
        with pytest.raises(ValidationError):
            validate_vapid_keypair(pub1, priv1[:10])

    def test_store_settings_vapid_partial_invalid_and_valid_env(self) -> None:
        st_repo = FakeStoreSettingsRepo()
        uow = FakeUoW(store_settings=st_repo)
        valid_pub, valid_priv = generate_vapid_keypair()

        # Partial env config must fail loudly (never fall back silently)
        svc_pub_only = StoreSettingsService(
            lambda: uow,  # type: ignore[arg-type]
            vapid_public_key=valid_pub,
            vapid_private_key="",
        )
        with pytest.raises(ValidationError, match="konfigureres sammen"):
            svc_pub_only.ensure_vapid_keys()

        svc_priv_only = StoreSettingsService(
            lambda: uow,  # type: ignore[arg-type]
            vapid_public_key="",
            vapid_private_key=valid_priv,
        )
        with pytest.raises(ValidationError, match="konfigureres sammen"):
            svc_priv_only.ensure_vapid_keys()

        # Malformed env pair must fail loudly
        svc_bad = StoreSettingsService(
            lambda: uow,  # type: ignore[arg-type]
            vapid_public_key="bad-pub",
            vapid_private_key="bad-priv",
        )
        with pytest.raises(ValidationError):
            svc_bad.ensure_vapid_keys()

        # Valid env pair takes priority without touching DB
        svc_env = StoreSettingsService(
            lambda: uow,  # type: ignore[arg-type]
            vapid_public_key=valid_pub,
            vapid_private_key=valid_priv,
        )
        assert svc_env.ensure_vapid_keys() == (valid_pub, valid_priv)
        assert st_repo.settings is not None and st_repo.settings.vapid_public_key is None

        # Blank env auto-generates once and reuses without overwriting
        svc_auto = StoreSettingsService(lambda: uow)  # type: ignore[arg-type]
        gen_pub1, gen_priv1 = svc_auto.ensure_vapid_keys()
        gen_pub2, gen_priv2 = svc_auto.ensure_vapid_keys()
        assert (gen_pub1, gen_priv1) == (gen_pub2, gen_priv2)

    def test_vapid_subject_normalization_rejects_local_tld_for_mobile_push(self) -> None:
        assert normalize_vapid_subject("mailto:drift@bodyshift.dk") == "mailto:drift@bodyshift.dk"
        assert (
            normalize_vapid_subject("https://bodyshift.example.com")
            == "https://bodyshift.example.com"
        )
        # Apple APNs & Google FCM reject `.local` domains in VAPID JWT sub claims
        assert (
            normalize_vapid_subject("mailto:admin@bodyshift.local")
            == "mailto:drift@bodyshift.dk"
        )
        assert normalize_vapid_subject("https://localhost:8080") == "mailto:drift@bodyshift.dk"
        assert normalize_vapid_subject("") == "mailto:drift@bodyshift.dk"

        uow = FakeUoW()
        svc_local = StoreSettingsService(
            lambda: uow,  # type: ignore[arg-type]
            vapid_subject="mailto:admin@bodyshift.local",
        )
        assert svc_local.vapid_subject == "mailto:drift@bodyshift.dk"

    def test_store_settings_validation_bounds_and_finite_checks(self) -> None:
        uow = FakeUoW()
        svc = StoreSettingsService(lambda: uow)  # type: ignore[arg-type]

        with pytest.raises(ValidationError, match="Butiksnavn"):
            svc.update_store_settings(store_name="A")
        with pytest.raises(ValidationError, match="negativt"):
            svc.update_store_settings(supplement_evening_dkk=Decimal("-1"))
        with pytest.raises(ValidationError, match="højst"):
            svc.update_store_settings(supplement_evening_dkk=Decimal("1000000.00"))
        with pytest.raises(ValidationError, match="højst"):
            svc.update_store_settings(weekly_wage_budget_dkk=Decimal("100000000.00"))
        with pytest.raises(ValidationError, match="endeligt"):
            svc.update_store_settings(supplement_evening_dkk=Decimal("NaN"))
        with pytest.raises(ValidationError, match="endeligt"):
            svc.update_store_settings(supplement_evening_dkk=Decimal("Infinity"))
        with pytest.raises(ValidationError, match="Lukketid"):
            svc.update_store_settings(
                opening_hours=[StoreOpeningHour(0, True, time(19, 0), time(10, 0), True)]
            )

        updated = svc.update_store_settings(weekly_wage_budget_dkk=None)
        assert updated.weekly_wage_budget_dkk is None

    def test_notification_service_persistence_event_hook_and_ownership(self) -> None:
        n_repo = FakeNotificationRepo()
        uow = FakeUoW(notifications=n_repo)
        emitted: list[tuple[str, Sequence[UUID] | None, dict[str, Any]]] = []
        svc = NotificationService(
            lambda: uow,  # type: ignore[arg-type]
            event_emitter=lambda event, recips, data: emitted.append((event, recips, data)),
        )

        emp_a = uuid4()
        emp_b = uuid4()
        created = svc.create_and_dispatch(
            [
                NotificationInput(
                    recipient_id=emp_a,
                    category="CRITICAL_SHIFT",
                    title_da="Vagtplan udgivet",
                    body_da="December 2026 er nu klar.",
                    link_path="/min-vagtplan",
                )
            ]
        )
        assert len(created) == 1
        assert len(emitted) == 1
        assert emitted[0][0] == "notification.created"
        assert emitted[0][1] == [emp_a]

        with pytest.raises(NotFoundError):
            svc.mark_read(uuid4(), emp_a)
        with pytest.raises(ForbiddenError) as exc_info:
            svc.mark_read(created[0].id, emp_b)
        assert exc_info.value.code == "FORBIDDEN_OWNERSHIP"

        marked = svc.mark_read(created[0].id, emp_a)
        assert marked.is_read is True


# =============================================================================
# T016 & T018: Error Mapper, DTOs, Two-Stage RBAC, Routes & Genuine OpenAPI 3.0.3
# =============================================================================


class TestErrorsRbacRoutesAndOpenAPI:
    def test_override_input_rejects_whitespace_and_extra_fields(self) -> None:
        with pytest.raises(PydanticValidationError):
            OverrideInput(override_confirmed=True, justification="     ")
        with pytest.raises(PydanticValidationError):
            OverrideInput(
                override_confirmed=True,
                justification="Gyldig begrundelse",
                extra_field="nope",  # type: ignore[call-arg]
            )
        ok = OverrideInput(
            override_confirmed=True,
            justification="  Akut sygdom dækket efter aftale  ",
        )
        assert ok.justification == "Akut sygdom dækket efter aftale"

    def test_error_handlers_including_safe_500_fallback(self) -> None:
        app, _ = _make_unit_app()

        @app.get("/err/401")
        def _e401() -> None:
            raise UnauthorizedError()

        @app.get("/err/403-pwd")
        def _e403_pwd() -> None:
            raise PasswordChangeRequiredError()

        @app.get("/err/403-role")
        def _e403_role() -> None:
            raise ForbiddenError()

        @app.get("/err/404")
        def _e404() -> None:
            raise NotFoundError()

        @app.get("/err/409-compliance")
        def _e409_comp() -> None:
            raise ComplianceViolationError(
                warnings=[
                    ComplianceWarningData(
                        rule_code="REST_11H",
                        severity="BLOCKING",
                        employee_id=uuid4(),
                        local_date=date(2026, 12, 5),
                        message_da="Brud på 11-timers reglen.",
                        can_override=True,
                    )
                ]
            )

        @app.get("/err/409-conflict")
        def _e409_conf() -> None:
            raise ConflictError("E-mailadressen er allerede i brug.")

        @app.get("/err/422")
        def _e422() -> None:
            raise ValidationError("Ugyldig periode.")

        @app.get("/err/503")
        def _e503() -> None:
            raise DatabaseUnavailableError()

        @app.get("/err/500-raw")
        def _e500_raw() -> None:
            raise RuntimeError("SECRET_INTERNAL_SQL_CONNECTION_STRING")

        client = TestClient(app, raise_server_exceptions=False)

        client.cookies.set("bodyshift_session", "stale")
        r401 = client.get("/err/401")
        assert r401.status_code == 401
        assert r401.json() == {
            "code": "UNAUTHORIZED",
            "detail": "Du skal være logget ind med en aktiv konto for at fortsætte.",
        }
        assert "bodyshift_session=" in r401.headers.get("set-cookie", "")
        client.cookies.clear()

        assert client.get("/err/403-pwd").json()["code"] == "PASSWORD_CHANGE_REQUIRED"
        assert client.get("/err/403-role").json() == {
            "code": "FORBIDDEN_ROLE",
            "detail": "Du har ikke rettigheder til denne handling (kræver rollen Butikschef).",
        }
        assert client.get("/err/404").status_code == 404
        assert client.get("/err/409-compliance").json()["code"] == "COMPLIANCE_VIOLATION"
        assert client.get("/err/409-conflict").status_code == 409
        assert client.get("/err/422").status_code == 422

        r503 = client.get("/err/503")
        assert r503.status_code == 503
        assert r503.json()["code"] == "DATABASE_UNAVAILABLE"

        # Safe fallback 500 returns Danish JSON and never leaks internal exception text
        r500 = client.get("/err/500-raw")
        assert r500.status_code == 500
        assert r500.json() == {
            "code": "INTERNAL_ERROR",
            "detail": "Der opstod en uventet fejl. Prøv igen om et øjeblik.",
        }
        assert "SECRET_INTERNAL" not in r500.text

    def test_store_settings_rbac_null_rejection_bounds_and_extra_forbid(self) -> None:
        s_repo = FakeSessionRepo()
        app, _ = _make_unit_app(session_repo=s_repo)

        def _add_session(tok: str, emp: EmployeeRecord) -> None:
            h = hash_session_token(tok)
            s_repo.records[h] = SessionWithEmployeeRecord(
                session=SessionRecord(
                    token_hash=h,
                    employee_id=emp.id,
                    created_at=datetime.now(UTC),
                    expires_at=datetime.now(UTC) + timedelta(days=1),
                    user_agent=None,
                ),
                employee=emp,
            )

        _add_session("mgr-tok", _make_employee(role="BUTIKSCHEF"))
        _add_session("emp-tok", _make_employee(role="BUTIKSMEDARBEJDER"))
        _add_session("temp-tok", _make_employee(role="BUTIKSCHEF", must_change_password=True))

        client = TestClient(app)

        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/store-settings").status_code == 401
        assert client.put("/api/v1/store-settings", json={"store_name": "Ny"}).status_code == 401

        client.cookies.set("bodyshift_session", "temp-tok")
        assert client.get("/api/v1/store-settings").status_code == 403
        assert client.get("/api/v1/store-settings").json()["code"] == "PASSWORD_CHANGE_REQUIRED"

        client.cookies.set("bodyshift_session", "emp-tok")
        assert client.get("/api/v1/store-settings").status_code == 200
        r_emp_put = client.put("/api/v1/store-settings", json={"supplement_evening_dkk": 35.0})
        assert r_emp_put.status_code == 403
        assert r_emp_put.json()["code"] == "FORBIDDEN_ROLE"

        client.cookies.set("bodyshift_session", "mgr-tok")
        # Numeric overflow -> 422 Danish ErrorResponse (NOT 500!)
        r_ovf = client.put("/api/v1/store-settings", json={"supplement_evening_dkk": 999999999.99})
        assert r_ovf.status_code == 422
        assert r_ovf.json()["code"] == "VALIDATION_ERROR"
        assert set(r_ovf.json().keys()) == {"code", "detail"}

        # Explicit null on non-nullable fields -> 422
        for field in (
            "store_name",
            "supplement_evening_dkk",
            "supplement_saturday_dkk",
            "supplement_sunday_holiday_dkk",
            "opening_hours",
        ):
            r_null = client.put("/api/v1/store-settings", json={field: None})
            assert r_null.status_code == 422, f"Expected 422 for explicit null on {field}"

        # Unknown fields -> 422 (extra="forbid")
        r_extra = client.put("/api/v1/store-settings", json={"vapid_private_key": "hacked"})
        assert r_extra.status_code == 422

        # Explicit null on weekly_wage_budget_dkk -> 200 and clears value
        r_clear = client.put("/api/v1/store-settings", json={"weekly_wage_budget_dkk": None})
        assert r_clear.status_code == 200
        assert r_clear.json()["weekly_wage_budget_dkk"] is None

        # Omitting weekly_wage_budget_dkk preserves existing value
        r_set = client.put("/api/v1/store-settings", json={"weekly_wage_budget_dkk": 15000.0})
        assert r_set.status_code == 200 and r_set.json()["weekly_wage_budget_dkk"] == 15000.0
        r_keep = client.put("/api/v1/store-settings", json={"supplement_evening_dkk": 31.0})
        assert r_keep.status_code == 200 and r_keep.json()["weekly_wage_budget_dkk"] == 15000.0

    def test_generated_openapi_is_genuinely_valid_303_and_matches_contract(self) -> None:
        app = create_app()
        live = app.openapi()
        _assert_valid_openapi_303(live)

        # Paths match contracts/openapi.yaml (without duplicate /api/v1 prefix)
        assert "/health" in live["paths"]
        assert "/store-settings" in live["paths"]
        assert live["paths"]["/health"]["get"]["security"] == []

        # StoreSettingsUpdate nullability matches contract strictly
        upd_props = live["components"]["schemas"]["StoreSettingsUpdate"]["properties"]
        assert upd_props["weekly_wage_budget_dkk"].get("nullable") is True
        for non_null_field in (
            "store_name",
            "supplement_evening_dkk",
            "supplement_saturday_dkk",
            "supplement_sunday_holiday_dkk",
            "opening_hours",
        ):
            assert upd_props[non_null_field].get("nullable") is not True

        # Cross-check against committed contracts/openapi.yaml when mounted/present
        if OPENAPI_CONTRACT_PATH.exists():
            contract = yaml.safe_load(OPENAPI_CONTRACT_PATH.read_text(encoding="utf-8"))
            assert live["openapi"] == contract["openapi"]
            assert live["servers"][0]["url"] == contract["servers"][0]["url"]
            assert (
                live["components"]["securitySchemes"]["cookieAuth"]["name"]
                == contract["components"]["securitySchemes"]["cookieAuth"]["name"]
            )
            assert set(live["components"]["schemas"]["StoreSettingsRead"]["required"]) == set(
                contract["components"]["schemas"]["StoreSettingsRead"]["required"]
            )


# =============================================================================
# T017: WebSocket Origin Security, Query Rejection, Frames & Revocation Race
# =============================================================================


class TestWebSocketSecurityAndLifecycle:
    def _add_valid_session(
        self, s_repo: FakeSessionRepo, token: str, emp: EmployeeRecord
    ) -> None:
        h = hash_session_token(token)
        s_repo.records[h] = SessionWithEmployeeRecord(
            session=SessionRecord(
                token_hash=h,
                employee_id=emp.id,
                created_at=datetime.now(UTC),
                expires_at=datetime.now(UTC) + timedelta(days=1),
                user_agent=None,
            ),
            employee=emp,
        )

    def test_origin_validator_proxy_trust_boundaries(self) -> None:
        def _fake_ws(
            *,
            headers: dict[str, str],
            client_host: str | None,
            scheme: str = "ws",
        ) -> Any:
            return SimpleNamespace(
                headers={k.lower(): v for k, v in headers.items()},
                client=SimpleNamespace(host=client_host) if client_host else None,
                url=SimpleNamespace(scheme=scheme),
            )

        # Nginx private IP forwarding HTTPS from cloudflared tunnel -> ACCEPTED
        assert (
            is_valid_websocket_origin(
                _fake_ws(
                    headers={
                        "host": "demo.trycloudflare.com",
                        "origin": "https://demo.trycloudflare.com",
                        "x-forwarded-proto": "https",
                    },
                    client_host="172.18.0.4",
                ),
                cookie_secure=False,
            )
            is True
        )

        # Untrusted public IP spoofing X-Forwarded-Proto: https -> REJECTED
        assert (
            is_valid_websocket_origin(
                _fake_ws(
                    headers={
                        "host": "demo.trycloudflare.com",
                        "origin": "https://demo.trycloudflare.com",
                        "x-forwarded-proto": "https",
                    },
                    client_host="203.0.113.10",
                ),
                cookie_secure=False,
            )
            is False
        )

        # Spoofed X-Forwarded-Host ignored; Origin must match authoritative Host
        assert (
            is_valid_websocket_origin(
                _fake_ws(
                    headers={
                        "host": "localhost:8080",
                        "x-forwarded-host": "evil.example",
                        "origin": "http://evil.example",
                    },
                    client_host="172.18.0.4",
                ),
                cookie_secure=False,
            )
            is False
        )

        # cookie_secure=True rejects http Origin even if proxy sent http
        assert (
            is_valid_websocket_origin(
                _fake_ws(
                    headers={
                        "host": "bodyshift.dk",
                        "origin": "http://bodyshift.dk",
                        "x-forwarded-proto": "http",
                    },
                    client_host="172.18.0.4",
                ),
                cookie_secure=True,
            )
            is False
        )

        # Explicit empty or null Origin rejected
        for bad_origin in ("", "null", "https://evil.example", "http://localhost:8080.evil.com"):
            assert (
                is_valid_websocket_origin(
                    _fake_ws(
                        headers={"host": "localhost:8080", "origin": bad_origin},
                        client_host="127.0.0.1",
                    ),
                    cookie_secure=False,
                )
                is False
            )

    def test_ws_rejects_evil_origin_all_query_params_and_handles_binary_frames(self) -> None:
        s_repo = FakeSessionRepo()
        app, manager = _make_unit_app(session_repo=s_repo)
        emp = _make_employee()
        self._add_valid_session(s_repo, "active-tok", emp)

        client = TestClient(app)
        client.cookies.set("bodyshift_session", "active-tok")

        # Evil Origin -> 4401 (CSWSH blocked)
        for bad_origin in (
            "https://evil.example",
            "http://testserver.evil.example",
            "null",
            "",
        ):
            with (
                pytest.raises(WebSocketDisconnect) as exc_origin,
                client.websocket_connect("/ws", headers={"origin": bad_origin}) as ws,
            ):
                ws.receive_text()
            assert exc_origin.value.code == WS_CLOSE_UNAUTHORIZED

        # Spoofed X-Forwarded-Proto from non-proxy TestClient rejected
        with (
            pytest.raises(WebSocketDisconnect) as exc_proto,
            client.websocket_connect(
                "/ws",
                headers={
                    "origin": "https://testserver",
                    "x-forwarded-proto": "https",
                },
            ) as ws,
        ):
            ws.receive_text()
        assert exc_proto.value.code == WS_CLOSE_UNAUTHORIZED

        # ALL query params rejected with 4401 (not just ?token=)
        for qs in ("?token=abc", "?jwt=secret", "?foo=bar"):
            with (
                pytest.raises(WebSocketDisconnect) as exc_qs,
                client.websocket_connect(f"/ws{qs}") as ws,
            ):
                ws.receive_text()
            assert exc_qs.value.code == WS_CLOSE_UNAUTHORIZED

        # Matching same-origin accepted & binary frame closes cleanly with 1003 (no KeyError!)
        with client.websocket_connect("/ws", headers={"origin": "http://testserver"}) as ws:
            ws.send_text("ping")
            assert ws.receive_json()["event"] == "pong"
            ws.send_bytes(b"\x00\x01\x02")
            with pytest.raises(WebSocketDisconnect) as exc_bin:
                ws.receive_text()
            assert exc_bin.value.code == WS_CLOSE_UNSUPPORTED_DATA

        assert manager.active_connection_count(emp.id) == 0

    def test_ws_closes_handshake_vs_revocation_race_window(self) -> None:
        s_repo = FakeSessionRepo()
        app, manager = _make_unit_app(session_repo=s_repo)
        emp = _make_employee()
        self._add_valid_session(s_repo, "race-tok", emp)

        real_validator = app.state.session_service
        calls = {"count": 0}

        class RaceValidator:
            def validate_session(self, raw_token: str | None) -> Any:
                calls["count"] += 1
                if calls["count"] == 1:
                    return real_validator.validate_session(raw_token)
                # Simulate deactivation committing right as socket registered
                raise UnauthorizedError("Din konto er deaktiveret.")

        app.state.session_service = RaceValidator()
        client = TestClient(app)
        client.cookies.set("bodyshift_session", "race-tok")

        with client.websocket_connect("/ws") as ws:
            msg = ws.receive_json()
            assert msg["event"] == "session.revoked"
            with pytest.raises(WebSocketDisconnect) as exc_race:
                ws.receive_text()
            assert exc_race.value.code == WS_CLOSE_UNAUTHORIZED

        assert calls["count"] == 2
        assert manager.active_connection_count(emp.id) == 0

    def test_ws_temp_password_4403_and_employee_isolation_and_revocation_4401(self) -> None:
        s_repo = FakeSessionRepo()
        app, manager = _make_unit_app(session_repo=s_repo)
        emp_a = _make_employee()
        emp_b = _make_employee()
        temp_emp = _make_employee(must_change_password=True)
        self._add_valid_session(s_repo, "tok-a", emp_a)
        self._add_valid_session(s_repo, "tok-b", emp_b)
        self._add_valid_session(s_repo, "tok-temp", temp_emp)

        client = TestClient(app)
        client.cookies.set("bodyshift_session", "tok-temp")
        with (
            pytest.raises(WebSocketDisconnect) as exc_pwd,
            client.websocket_connect("/ws") as ws,
        ):
            ws.receive_text()
        assert exc_pwd.value.code == WS_CLOSE_PASSWORD_CHANGE_REQUIRED

        client_a = TestClient(app)
        client_b = TestClient(app)
        client_a.cookies.set("bodyshift_session", "tok-a")
        client_b.cookies.set("bodyshift_session", "tok-b")
        with client_a.websocket_connect("/ws") as ws_a, client_b.websocket_connect("/ws") as ws_b:
            # Targeted event to emp_a MUST NOT leak to emp_b
            manager.schedule_broadcast("notification.created", [emp_a.id], {"only": "a"})
            assert ws_a.receive_json()["data"] == {"only": "a"}
            ws_b.send_text("ping")
            assert ws_b.receive_json()["event"] == "pong"

            # Revoking emp_a closes emp_a with 4401 while emp_b stays connected
            manager.schedule_revoke_employee(emp_a.id)
            assert ws_a.receive_json()["event"] == "session.revoked"
            with pytest.raises(WebSocketDisconnect) as exc_rev:
                ws_a.receive_text()
            assert exc_rev.value.code == WS_CLOSE_UNAUTHORIZED

            ws_b.send_text("ping")
            assert ws_b.receive_json()["event"] == "pong"

        assert manager.active_connection_count() == 0


# =============================================================================
# Live PostgreSQL 17 Verification Using Isolated Temporary Schemas (ZERO writes to public!)
# =============================================================================


def _live_database_url() -> str | None:
    raw = os.getenv("DATABASE_URL", "").strip()
    return raw if raw.startswith(("postgresql://", "postgres://")) else None


def _schema_bound_url(base_url: str, schema_name: str) -> str:
    sep = "&" if "?" in base_url else "?"
    return f"{base_url}{sep}options=-csearch_path%3D{schema_name}"


@contextmanager
def isolated_postgres_schema(base_url: str) -> Iterator[tuple[Any, str]]:
    """Provision an isolated temporary schema, apply 001_schema.sql, and drop it on exit."""
    schema_name = f"test_batch3_{uuid4().hex[:12]}"
    admin_pool = create_pool(base_url, min_size=1, max_size=2)
    with admin_pool.connection() as conn, conn.transaction():
        conn.execute(f"CREATE SCHEMA {schema_name}")

    schema_url = _schema_bound_url(base_url, schema_name)
    schema_pool = create_pool(schema_url, min_size=1, max_size=4)
    try:
        apply_schema(schema_pool)
        yield schema_pool, schema_url
    finally:
        close_pool(schema_pool)
        try:
            with admin_pool.connection() as conn, conn.transaction():
                conn.execute(f"DROP SCHEMA IF EXISTS {schema_name} CASCADE")
        finally:
            close_pool(admin_pool)


def _snapshot_public_state(base_url: str) -> dict[str, Any]:
    """Read-only snapshot of public schema row counts to prove zero dev-data damage."""
    pool = create_pool(base_url, min_size=1, max_size=2)
    try:
        with pool.connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
                ORDER BY table_name
                """
            )
            tables = [r["table_name"] for r in cur.fetchall()]
            counts: dict[str, int] = {}
            for tbl in tables:
                cur.execute(f'SELECT COUNT(*) AS cnt FROM public."{tbl}"')
                counts[tbl] = int(cur.fetchone()["cnt"])
            return counts
    finally:
        close_pool(pool)


@pytest.mark.skipif(
    _live_database_url() is None,
    reason="DATABASE_URL not configured for live PostgreSQL 17 verification",
)
class TestLivePostgresBatch3Isolated:
    def test_expired_and_deactivated_session_deletion_commits_in_postgres(self) -> None:
        base_url = _live_database_url()
        assert base_url is not None
        seed_pwd = os.getenv("SEED_DEV_PASSWORD", "IsolatedTestPass2026!")

        with isolated_postgres_schema(base_url) as (pool, _schema_url):
            assert seed_database(pool, seed_dev_password=seed_pwd) is True
            uow_factory = make_uow_factory(pool)
            svc = SessionService(uow_factory)

            with uow_factory() as uow:
                with uow.conn.cursor() as cur:
                    cur.execute("SELECT id FROM employees WHERE email = 'anna@bodyshift.dk'")
                    anna_id = cur.fetchone()["id"]
                    cur.execute("SELECT id FROM employees WHERE email = 'sofie@bodyshift.dk'")
                    sofie_id = cur.fetchone()["id"]
                    cur.execute("UPDATE employees SET is_active = FALSE WHERE id = %s", (sofie_id,))

                exp_tok = f"exp-{uuid4()}"
                exp_hash = hash_session_token(exp_tok)
                uow.sessions.create_session(
                    exp_hash, anna_id, datetime.now(UTC) - timedelta(seconds=10)
                )
                deact_tok = f"deact-{uuid4()}"
                deact_hash = hash_session_token(deact_tok)
                uow.sessions.create_session(
                    deact_hash, sofie_id, datetime.now(UTC) + timedelta(hours=1)
                )

            # Expired session must raise UnauthorizedError AND commit row deletion
            with pytest.raises(UnauthorizedError, match="udløbet"):
                svc.validate_session(exp_tok)
            with uow_factory() as uow:
                assert uow.sessions.get_session_with_employee_by_hash(exp_hash) is None

            # Deactivated user session must raise UnauthorizedError AND commit row deletion
            with pytest.raises(UnauthorizedError, match="deaktiveret"):
                svc.validate_session(deact_tok)
            with uow_factory() as uow:
                assert uow.sessions.get_session_with_employee_by_hash(deact_hash) is None

    def test_vapid_concurrency_safe_no_overwrite_and_notification_fk_translation(self) -> None:
        base_url = _live_database_url()
        assert base_url is not None

        with isolated_postgres_schema(base_url) as (pool, _schema_url):
            uow_factory = make_uow_factory(pool)
            pub1, priv1 = generate_vapid_keypair()
            pub2, priv2 = generate_vapid_keypair()

            # Atomic save_vapid_keys_if_missing preserves first writer's keys
            with uow_factory() as uow:
                first = uow.store_settings.save_vapid_keys_if_missing(pub1, priv1)
                second = uow.store_settings.save_vapid_keys_if_missing(pub2, priv2)
                assert (first.vapid_public_key, first.vapid_private_key) == (pub1, priv1)
                assert (second.vapid_public_key, second.vapid_private_key) == (pub1, priv1)

            # NotificationService translates unknown employee FK violation to NotFoundError
            notif_svc = NotificationService(uow_factory)
            unknown_emp = uuid4()
            with pytest.raises(NotFoundError):
                notif_svc.create_and_dispatch(
                    [NotificationInput(unknown_emp, "CRITICAL_SHIFT", "Titel", "Besked")]
                )
            with pytest.raises(NotFoundError):
                notif_svc.get_preferences(unknown_emp)
            with pytest.raises(NotFoundError):
                notif_svc.update_preferences(unknown_emp, mute_group_chat=True)

    def test_seed_empty_password_idempotency_and_user_edits_preserved(self) -> None:
        base_url = _live_database_url()
        assert base_url is not None
        seed_pwd = os.getenv("SEED_DEV_PASSWORD", "IsolatedTestPass2026!")

        # 1. Fresh DB with empty SEED_DEV_PASSWORD succeeds cleanly with 0 demo employees
        with isolated_postgres_schema(base_url) as (pool, schema_url):
            app = create_app(Settings(database_url=schema_url, seed_dev_password=""))
            with TestClient(app) as client:
                assert client.get("/api/v1/health").status_code == 200
                pub_key = app.state.store_settings_service.get_vapid_public_key()
                assert len(pub_key) == 87

            with pool.connection() as conn, conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS cnt FROM employees")
                assert cur.fetchone()["cnt"] == 0
                cur.execute("SELECT COUNT(*) AS cnt FROM store_opening_hours")
                assert cur.fetchone()["cnt"] == 7
                cur.execute("SELECT COUNT(*) AS cnt FROM shift_types")
                assert cur.fetchone()["cnt"] == 4
                cur.execute("SELECT COUNT(*) AS cnt FROM checklist_templates")
                assert cur.fetchone()["cnt"] == 8

        # 2. Seeded dev DB preserves manager-deleted checklists and edited settings on re-seed
        with isolated_postgres_schema(base_url) as (pool, _schema_url):
            assert seed_database(pool, seed_dev_password=seed_pwd) is True
            assert seed_database(pool, seed_dev_password=seed_pwd) is False

            with pool.connection() as conn, conn.transaction():
                conn.execute("DELETE FROM checklist_templates")
                conn.execute(
                    "UPDATE store_settings SET store_name = 'Custom Body Shop' WHERE id = 1"
                )

            assert seed_database(pool, seed_dev_password=seed_pwd) is False
            with pool.connection() as conn, conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS cnt FROM checklist_templates")
                assert cur.fetchone()["cnt"] == 0
                cur.execute("SELECT store_name FROM store_settings WHERE id = 1")
                assert cur.fetchone()["store_name"] == "Custom Body Shop"

    @pytest.mark.parametrize(
        "anchor_day",
        [
            date(2026, 12, 1),  # Day 1 of month
            date(2026, 12, 24),  # Juleaftensdag (closed holiday)
            date(2026, 12, 28),  # Year-end near Jan 1 holiday
            date(2026, 12, 31),  # Nytårsaftensdag (10:00-14:00 reduced hours)
            date(2027, 1, 1),  # Nytårsdag (closed holiday, day 1 of year)
            date(2026, 8, 1),  # Saturday day 1 of month
            date(2026, 2, 28),  # Feb month-end before Sunday Mar 1
        ],
    )
    def test_seed_respects_holidays_opening_hours_and_temporal_validity(
        self, anchor_day: date
    ) -> None:
        base_url = _live_database_url()
        assert base_url is not None
        seed_pwd = os.getenv("SEED_DEV_PASSWORD", "IsolatedTestPass2026!")
        tz = ZoneInfo("Europe/Copenhagen")
        anchor_now_utc = datetime.combine(anchor_day, time(12, 0), tzinfo=tz).astimezone(UTC)

        with isolated_postgres_schema(base_url) as (pool, _schema_url):
            assert seed_database(pool, seed_dev_password=seed_pwd, today=anchor_day) is True

            with pool.connection() as conn, conn.cursor() as cur:
                # Verify 9 demo accounts (1 Butikschef + 8 Butiksmedarbejdere) & Argon2id hashes
                cur.execute(
                    """
                    SELECT email, role, contract_weekly_hours, password_hash, must_change_password
                    FROM employees
                    ORDER BY email
                    """
                )
                emps = cur.fetchall()
                assert [e["email"] for e in emps] == [
                    "anna@bodyshift.dk",
                    "camilla@bodyshift.dk",
                    "emilie@bodyshift.dk",
                    "freja@bodyshift.dk",
                    "jasmina@bodyshift.dk",
                    "laura@bodyshift.dk",
                    "maja@bodyshift.dk",
                    "nadia@bodyshift.dk",
                    "sofie@bodyshift.dk",
                ]
                staff_hours = sorted(
                    float(e["contract_weekly_hours"])
                    for e in emps
                    if e["role"] == "BUTIKSMEDARBEJDER"
                )
                assert staff_hours == [12.0, 15.0, 15.0, 15.0, 20.0, 20.0, 37.0, 37.0]
                hasher = PasswordHash((Argon2Hasher(),))
                assert all(
                    (not e["must_change_password"]) and hasher.verify(seed_pwd, e["password_hash"])
                    for e in emps
                )

                # Zero shifts on closed Danish public holidays & valid store hours
                cur.execute(
                    """
                    SELECT s.local_date, s.starts_at, s.ends_at, st.code, sc.status
                    FROM shifts s
                    JOIN shift_types st ON st.id = s.shift_type_id
                    JOIN schedules sc ON sc.id = s.schedule_id
                    """
                )
                published_counts_by_day: dict[date, int] = {}
                for row in cur.fetchall():
                    d = row["local_date"]
                    assert not _is_closed_danish_holiday(d), f"Shift on closed holiday {d}"
                    end_local = row["ends_at"].astimezone(tz).time()
                    if _is_new_years_eve(d):
                        assert end_local <= time(14, 15), f"Shift past NYE hours on {d}"
                    elif d.weekday() >= 5:
                        assert end_local <= time(16, 45), f"Shift past weekend hours on {d}"
                    if row["status"] == "UDGIVET":
                        published_counts_by_day[d] = published_counts_by_day.get(d, 0) + 1

                # Every open non-holiday day in the current month has >= 2 published shifts (T165)
                cur.execute(
                    "SELECT start_date, end_date FROM schedules WHERE status = 'UDGIVET'"
                )
                pub_sched = cur.fetchone()
                day_cursor = pub_sched["start_date"]
                while day_cursor <= pub_sched["end_date"]:
                    if not _is_closed_danish_holiday(day_cursor):
                        assert published_counts_by_day.get(day_cursor, 0) >= 2, (
                            f"Expected >= 2 published shifts on open day {day_cursor}"
                        )
                    day_cursor += timedelta(days=1)

                # Open planning period deadline strictly before next month start & >= anchor now
                cur.execute(
                    """
                    SELECT start_date, wish_deadline_at
                    FROM planning_periods
                    WHERE status = 'OPEN_FOR_WISHES'
                    """
                )
                pp = cur.fetchone()
                next_start_utc = datetime.combine(
                    pp["start_date"], time(0, 0), tzinfo=tz
                ).astimezone(UTC)
                assert pp["wish_deadline_at"] < next_start_utc
                assert pp["wish_deadline_at"] >= anchor_now_utc

                # Pending swap expires strictly in the future
                cur.execute("SELECT status, expires_at FROM swap_requests")
                swap = cur.fetchone()
                assert swap["status"] == "AFVENTER_CHEF"
                assert swap["expires_at"] > anchor_now_utc

                # Time entries are strictly in the past with matching pay_period & shift owner
                cur.execute(
                    """
                    SELECT te.employee_id AS te_emp, te.shift_id, te.pay_period,
                           te.clock_in_at, te.clock_out_at, te.status,
                           s.employee_id AS shift_emp
                    FROM time_entries te
                    LEFT JOIN shifts s ON s.id = te.shift_id
                    ORDER BY te.status
                    """
                )
                entries = cur.fetchall()
                statuses = {e["status"] for e in entries}
                assert statuses == {"AFVENTER_GODKENDELSE", "GODKENDT"}
                if anchor_day.day >= 4 and anchor_day != date(2026, 12, 24):
                    # T180: multiple distinct floor employees & multiple pending deviation dates
                    distinct_emps = {e["te_emp"] for e in entries}
                    assert len(distinct_emps) >= 4
                for entry in entries:
                    assert entry["clock_out_at"] < anchor_now_utc
                    local_in = entry["clock_in_at"].astimezone(tz)
                    assert entry["pay_period"] == f"{local_in.year:04d}-{local_in.month:02d}"
                    if entry["shift_id"] is not None:
                        assert entry["te_emp"] == entry["shift_emp"]

    def test_full_lifespan_and_proof_public_dev_data_untouched(self) -> None:
        base_url = _live_database_url()
        assert base_url is not None
        seed_pwd = os.getenv("SEED_DEV_PASSWORD", "IsolatedTestPass2026!")

        before_public = _snapshot_public_state(base_url)

        with isolated_postgres_schema(base_url) as (_pool, schema_url):
            app = create_app(Settings(database_url=schema_url, seed_dev_password=seed_pwd))
            with TestClient(app) as client:
                health_res = client.get("/api/v1/health")
                assert health_res.status_code == 200
                assert health_res.json() == {"status": "ok", "database": "connected"}

                with app.state.uow_factory() as uow:
                    with uow.conn.cursor() as cur:
                        cur.execute("SELECT id FROM employees WHERE email = 'anna@bodyshift.dk'")
                        anna_id = cur.fetchone()["id"]
                    raw_tok = f"live-anna-{uuid4()}"
                    uow.sessions.create_session(
                        hash_session_token(raw_tok),
                        anna_id,
                        datetime.now(UTC) + timedelta(days=1),
                    )

                client.cookies.set("bodyshift_session", raw_tok)
                settings_res = client.get("/api/v1/store-settings")
                assert settings_res.status_code == 200
                assert (
                    settings_res.json()["store_name"] == "The Body Shop – Frederiksberg Centret"
                )
                assert len(settings_res.json()["opening_hours"]) == 7
                assert len(settings_res.json()["shift_types"]) == 4

                with client.websocket_connect("/ws", headers={"origin": "http://testserver"}) as ws:
                    ws.send_text("ping")
                    assert ws.receive_json()["event"] == "pong"

        after_public = _snapshot_public_state(base_url)
        assert after_public == before_public
