"""Focused regression tests for Batch 2 (T009-T014).

Covers configuration validation, pure domain exceptions, DB error translation,
pool cleanup, UnitOfWork lifecycle/post-exit safety, and live PostgreSQL 17
schema/repository failure cases without prematurely implementing Batch 4 fixtures.
"""

from __future__ import annotations

import ast
import os
from contextlib import contextmanager
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from psycopg_pool import PoolClosed, PoolTimeout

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
from bodyshift.config import load_settings
from bodyshift.data import db as db_module
from bodyshift.data.db import (
    CheckViolationError,
    DataError,
    DataUnavailableError,
    ForeignKeyViolationError,
    UniqueViolationError,
    apply_schema,
    check_database_health,
    close_pool,
    create_pool,
    translate_db_error,
)
from bodyshift.data.records import NewNotificationRecord, StoreOpeningHourRecord
from bodyshift.data.uow import UnitOfWork, make_uow_factory

EXPECTED_TABLES = {
    "store_settings",
    "store_opening_hours",
    "employees",
    "employee_competencies",
    "sessions",
    "shift_types",
    "planning_periods",
    "unavailability_records",
    "schedules",
    "shifts",
    "shift_assignment_tombstones",
    "compliance_overrides",
    "shift_change_confirmations",
    "shift_templates",
    "shift_template_items",
    "swap_requests",
    "sick_reports",
    "chat_threads",
    "chat_thread_members",
    "chat_messages",
    "announcements",
    "announcement_read_receipts",
    "notifications",
    "notification_preferences",
    "push_subscriptions",
    "checklist_templates",
    "checklist_completions",
    "handover_notes",
    "time_entries",
    "time_entry_audit_logs",
    "payroll_exports",
}

REQUIRED_INDEXES = {
    "uq_employees_email_lower",
    "idx_sessions_employee_id",
    "idx_shifts_employee_starts_at",
    "idx_shifts_schedule_date",
    "idx_shifts_open_status",
    "idx_shift_change_confirmations_employee_status",
    "idx_chat_messages_thread_created",
    "uq_time_entries_single_open_clockin",
}


# =============================================================================
# T009: Configuration Validation & Secret Hygiene
# =============================================================================


class TestConfig:
    def _set_base_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost:5432/testdb")
        for var in (
            "SESSION_COOKIE_NAME",
            "SESSION_COOKIE_SECURE",
            "SESSION_TTL_DAYS",
            "VAPID_PUBLIC_KEY",
            "VAPID_PRIVATE_KEY",
            "VAPID_SUBJECT",
            "SEED_DEV_PASSWORD",
            "STORE_TIMEZONE",
        ):
            monkeypatch.delenv(var, raising=False)

    def test_loads_valid_defaults_without_hardcoded_credentials(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._set_base_env(monkeypatch)
        settings = load_settings()
        assert settings.database_url == "postgresql://user:pass@localhost:5432/testdb"
        assert settings.session_cookie_name == "bodyshift_session"
        assert settings.session_cookie_secure is False
        assert settings.session_ttl_days == 7
        assert settings.vapid_public_key == ""
        assert settings.vapid_private_key == ""
        assert settings.vapid_subject == "mailto:admin@bodyshift.local"
        assert settings.seed_dev_password == ""
        assert settings.store_timezone == "Europe/Copenhagen"

    def test_no_hardcoded_credentials_in_config_source(self) -> None:
        config_path = Path(db_module.__file__).resolve().parents[1] / "config.py"
        source = config_path.read_text(encoding="utf-8")
        assert "BodyShiftDev2026!" not in source
        assert "bodyshift_local_dev_only" not in source

    @pytest.mark.parametrize("raw_url", [None, "", "   ", "mysql://localhost/db", "http://db"])
    def test_rejects_missing_or_invalid_database_url(
        self, monkeypatch: pytest.MonkeyPatch, raw_url: str | None
    ) -> None:
        self._set_base_env(monkeypatch)
        if raw_url is None:
            monkeypatch.delenv("DATABASE_URL", raising=False)
        else:
            monkeypatch.setenv("DATABASE_URL", raw_url)
        with pytest.raises(ValueError, match="DATABASE_URL"):
            load_settings()

    @pytest.mark.parametrize(
        ("raw_val", "expected"),
        [
            ("true", True),
            ("TRUE", True),
            ("1", True),
            ("yes", True),
            ("on", True),
            ("false", False),
            ("0", False),
            ("no", False),
            ("off", False),
        ],
    )
    def test_parses_valid_booleans(
        self, monkeypatch: pytest.MonkeyPatch, raw_val: str, expected: bool
    ) -> None:
        self._set_base_env(monkeypatch)
        monkeypatch.setenv("SESSION_COOKIE_SECURE", raw_val)
        assert load_settings().session_cookie_secure is expected

    @pytest.mark.parametrize("bad_bool", ["ture", "flase", "2", "maybe"])
    def test_rejects_invalid_boolean_env_var(
        self, monkeypatch: pytest.MonkeyPatch, bad_bool: str
    ) -> None:
        self._set_base_env(monkeypatch)
        monkeypatch.setenv("SESSION_COOKIE_SECURE", bad_bool)
        with pytest.raises(ValueError, match="SESSION_COOKIE_SECURE"):
            load_settings()

    @pytest.mark.parametrize("bad_name", ["", "   ", "bad name", "bad;name", "bad=name"])
    def test_rejects_empty_or_invalid_cookie_name(
        self, monkeypatch: pytest.MonkeyPatch, bad_name: str
    ) -> None:
        self._set_base_env(monkeypatch)
        monkeypatch.setenv("SESSION_COOKIE_NAME", bad_name)
        with pytest.raises(ValueError, match="SESSION_COOKIE_NAME"):
            load_settings()

    @pytest.mark.parametrize("bad_subject", ["", "   ", "admin@bodyshift.local", "http://local"])
    def test_rejects_empty_or_invalid_vapid_subject(
        self, monkeypatch: pytest.MonkeyPatch, bad_subject: str
    ) -> None:
        self._set_base_env(monkeypatch)
        monkeypatch.setenv("VAPID_SUBJECT", bad_subject)
        with pytest.raises(ValueError, match="VAPID_SUBJECT"):
            load_settings()

    @pytest.mark.parametrize("bad_ttl", ["0", "-3", "abc"])
    def test_rejects_non_positive_or_invalid_session_ttl(
        self, monkeypatch: pytest.MonkeyPatch, bad_ttl: str
    ) -> None:
        self._set_base_env(monkeypatch)
        monkeypatch.setenv("SESSION_TTL_DAYS", bad_ttl)
        with pytest.raises(ValueError, match="SESSION_TTL_DAYS"):
            load_settings()

    @pytest.mark.parametrize("bad_tz", ["", "   ", "Europe/Not_A_Real_Zone"])
    def test_rejects_empty_or_invalid_timezone(
        self, monkeypatch: pytest.MonkeyPatch, bad_tz: str
    ) -> None:
        self._set_base_env(monkeypatch)
        monkeypatch.setenv("STORE_TIMEZONE", bad_tz)
        with pytest.raises(ValueError, match="STORE_TIMEZONE"):
            load_settings()


# =============================================================================
# T012: Pure Domain Exceptions
# =============================================================================


class TestDomainExceptions:
    def test_defaults_and_hierarchy(self) -> None:
        assert UnauthorizedError().code == "UNAUTHORIZED"
        assert PasswordChangeRequiredError().code == "PASSWORD_CHANGE_REQUIRED"
        assert ForbiddenError().code == "FORBIDDEN_ROLE"
        assert NotFoundError().code == "NOT_FOUND"
        assert ConflictError().code == "CONFLICT"
        assert ValidationError().code == "VALIDATION_ERROR"
        assert DatabaseUnavailableError().code == "DATABASE_UNAVAILABLE"

        comp_err = ComplianceViolationError(warnings=[{"rule_code": "REST_11H"}])
        assert isinstance(comp_err, ConflictError)
        assert comp_err.code == "COMPLIANCE_VIOLATION"
        assert comp_err.warnings == [{"rule_code": "REST_11H"}]

    def test_no_http_or_db_imports(self) -> None:
        exc_path = (
            Path(db_module.__file__).resolve().parents[1] / "business" / "exceptions.py"
        )
        tree = ast.parse(exc_path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(("fastapi", "psycopg", "starlette"))
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(("fastapi", "psycopg", "starlette"))


# =============================================================================
# T011: DB Error Translation, Pool Cleanup & UnitOfWork Lifecycle (Unit)
# =============================================================================


class TestDbErrorTranslationAndPoolCleanup:
    @pytest.mark.parametrize(
        "exc",
        [
            PoolTimeout("timeout"),
            PoolClosed("closed"),
            psycopg.OperationalError("connection refused"),
            psycopg.InterfaceError("closed"),
            TimeoutError("timed out"),
            OSError("network unreachable"),
        ],
    )
    def test_connectivity_errors_map_to_data_unavailable(self, exc: Exception) -> None:
        translated = translate_db_error(exc)
        assert isinstance(translated, DataUnavailableError)

    @pytest.mark.parametrize(
        "exc",
        [
            psycopg.errors.NotNullViolation("null value"),
            psycopg.errors.InvalidTextRepresentation("invalid uuid"),
            psycopg.errors.ProgrammingError("syntax error"),
            psycopg.errors.InFailedSqlTransaction("current transaction is aborted"),
        ],
    )
    def test_non_connectivity_psycopg_errors_do_not_map_to_unavailable(
        self, exc: Exception
    ) -> None:
        translated = translate_db_error(exc)
        assert type(translated) is DataError
        assert not isinstance(translated, DataUnavailableError)

    def test_constraint_violations_map_to_specific_subclasses(self) -> None:
        assert isinstance(
            translate_db_error(psycopg.errors.UniqueViolation("dup")),
            UniqueViolationError,
        )
        assert isinstance(
            translate_db_error(psycopg.errors.ForeignKeyViolation("fk")),
            ForeignKeyViolationError,
        )
        assert isinstance(
            translate_db_error(psycopg.errors.CheckViolation("chk")),
            CheckViolationError,
        )

    def test_create_pool_closes_pool_when_wait_fails(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        closed_flag = {"closed": False}

        class FakeFailingPool:
            def __init__(self, **_kwargs: Any) -> None:
                pass

            def wait(self, timeout: float = 5.0) -> None:
                raise PoolTimeout("db down")

            def close(self) -> None:
                closed_flag["closed"] = True

        monkeypatch.setattr(db_module, "ConnectionPool", FakeFailingPool)
        with pytest.raises(DataUnavailableError):
            create_pool("postgresql://user:pass@localhost:5432/testdb", timeout=0.1)
        assert closed_flag["closed"] is True


class TestUnitOfWorkLifecycleUnit:
    def _make_fake_pool(self, *, fail_on_commit: Exception | None = None) -> tuple[Any, dict]:
        state: dict[str, Any] = {
            "acquired": 0,
            "released": 0,
            "committed": 0,
            "rolled_back": 0,
        }

        class FakeCursor:
            def __enter__(self) -> FakeCursor:
                return self

            def __exit__(self, *_args: Any) -> bool:
                return False

            def execute(self, *_args: Any) -> None:
                pass

            def fetchone(self) -> None:
                return None

        class FakeConn:
            @contextmanager
            def transaction(self) -> Any:
                try:
                    yield
                except BaseException:
                    state["rolled_back"] += 1
                    raise
                else:
                    if fail_on_commit is not None:
                        raise fail_on_commit
                    state["committed"] += 1

            def cursor(self) -> FakeCursor:
                return FakeCursor()

        class FakePool:
            @contextmanager
            def connection(self, timeout: float = 5.0) -> Any:
                state["acquired"] += 1
                try:
                    yield FakeConn()
                finally:
                    state["released"] += 1

        return FakePool(), state

    def test_commit_and_rollback_and_reentry_guard(self) -> None:
        pool, state = self._make_fake_pool()
        uow = UnitOfWork(pool)

        with uow, pytest.raises(RuntimeError, match="already active"):
            uow.__enter__()
        assert state == {"acquired": 1, "released": 1, "committed": 1, "rolled_back": 0}

        with pytest.raises(ValueError, match="boom"), UnitOfWork(pool):
            raise ValueError("boom")
        assert state == {"acquired": 2, "released": 2, "committed": 1, "rolled_back": 1}

    def test_blocks_direct_and_retained_repo_access_after_exit(self) -> None:
        pool, _state = self._make_fake_pool()
        uow = UnitOfWork(pool)

        with pytest.raises(RuntimeError):
            _ = uow.conn
        with pytest.raises(RuntimeError):
            _ = uow.sessions

        with uow:
            retained_sessions = uow.sessions
            retained_settings = uow.store_settings
            retained_notifications = uow.notifications
            assert retained_sessions.get_session_with_employee_by_hash("x") is None

        # Direct attribute access blocked after __exit__
        with pytest.raises(RuntimeError):
            _ = uow.conn
        with pytest.raises(RuntimeError):
            _ = uow.sessions
        with pytest.raises(RuntimeError):
            _ = uow.store_settings
        with pytest.raises(RuntimeError):
            _ = uow.notifications

        # Previously retained repository handles are ALSO blocked after __exit__
        with pytest.raises(RuntimeError, match="released"):
            retained_sessions.get_session_with_employee_by_hash("x")
        with pytest.raises(RuntimeError, match="released"):
            retained_settings.get_settings()
        with pytest.raises(RuntimeError, match="released"):
            retained_notifications.count_unread(uuid4())

        # Even if the same UoW is re-entered, old retained repo handle stays dead
        with uow, pytest.raises(RuntimeError, match="released"):
            retained_sessions.get_session_with_employee_by_hash("x")

    def test_commit_errors_translated_accurately(self) -> None:
        pool_net, _ = self._make_fake_pool(fail_on_commit=psycopg.OperationalError("drop"))
        with pytest.raises(DataUnavailableError), UnitOfWork(pool_net):
            pass

        pool_tx, _ = self._make_fake_pool(
            fail_on_commit=psycopg.errors.InFailedSqlTransaction("aborted")
        )
        with pytest.raises(DataError) as exc_info, UnitOfWork(pool_tx):
            pass
        assert not isinstance(exc_info.value, DataUnavailableError)


# =============================================================================
# Live PostgreSQL 17 Verification (runs when DATABASE_URL is configured)
# =============================================================================


def _live_database_url() -> str | None:
    raw = os.getenv("DATABASE_URL", "").strip()
    return raw if raw.startswith(("postgresql://", "postgres://")) else None


@pytest.mark.skipif(
    _live_database_url() is None,
    reason="DATABASE_URL not configured for live PostgreSQL 17 verification",
)
class TestLivePostgresBatch2:
    @pytest.fixture(scope="class")
    @classmethod
    def pool(cls) -> Any:
        url = _live_database_url()
        assert url is not None
        p = create_pool(url)
        try:
            apply_schema(p)
            apply_schema(p)  # Idempotency check
            yield p
        finally:
            close_pool(p)

    def test_schema_tables_gdpr_and_indexes(self, pool: Any) -> None:
        assert check_database_health(pool) is True
        with pool.connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
                """
            )
            actual_tables = {row["table_name"] for row in cur.fetchall()}
            assert actual_tables == EXPECTED_TABLES
            assert len(actual_tables) == 31

            cur.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'employees'
                """
            )
            emp_cols = {row["column_name"] for row in cur.fetchall()}
            assert not any("phone" in col or "tlf" in col for col in emp_cols)

            cur.execute("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
            actual_indexes = {row["indexname"] for row in cur.fetchall()}
            assert REQUIRED_INDEXES.issubset(actual_indexes)

    def test_schema_constraints_reject_invalid_rows(self, pool: Any) -> None:
        with pool.connection() as conn:
            # Singleton store_settings id = 1
            with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                conn.execute("INSERT INTO store_settings (id) VALUES (2)")

            # closes_at > opens_at
            with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                conn.execute(
                    "INSERT INTO store_opening_hours (weekday, is_open, opens_at, closes_at) "
                    "VALUES (0, TRUE, '19:00', '10:00')"
                )

            emp1 = uuid4()
            emp2 = uuid4()
            with conn.transaction():
                conn.execute(
                    """
                    INSERT INTO employees (
                        id, full_name, email, password_hash, role,
                        contract_weekly_hours, hourly_wage_dkk
                    )
                    VALUES (%s, 'Test One', %s, 'h', 'BUTIKSCHEF', 37.0, 180.00)
                    """,
                    (emp1, f"CaseTest-{emp1}@BodyShift.dk"),
                )
                # Case-insensitive unique email index
                with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
                    conn.execute(
                        """
                        INSERT INTO employees (
                            id, full_name, email, password_hash, role,
                            contract_weekly_hours, hourly_wage_dkk
                        )
                        VALUES (%s, 'Test Two', %s, 'h', 'BUTIKSMEDARBEJDER', 15.0, 150.00)
                        """,
                        (emp2, f"casetest-{emp1}@bodyshift.dk"),
                    )
                # contract_weekly_hours <= 48
                with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                    conn.execute(
                        """
                        INSERT INTO employees (
                            id, full_name, email, password_hash, role,
                            contract_weekly_hours, hourly_wage_dkk
                        )
                        VALUES (%s, 'Test Two', %s, 'h', 'BUTIKSMEDARBEJDER', 49.0, 150.00)
                        """,
                        (emp2, f"hours-{emp2}@bodyshift.dk"),
                    )
                # Single open clock-in partial unique index + pay_period regex + ON DELETE RESTRICT
                conn.execute(
                    """
                    INSERT INTO time_entries (employee_id, pay_period, clock_in_at, status)
                    VALUES (%s, '2026-12', NOW(), 'REGISTRERET')
                    """,
                    (emp1,),
                )
                with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
                    conn.execute(
                        """
                        INSERT INTO time_entries (employee_id, pay_period, clock_in_at, status)
                        VALUES (%s, '2026-12', NOW(), 'REGISTRERET')
                        """,
                        (emp1,),
                    )
                with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                    conn.execute(
                        """
                        INSERT INTO time_entries (
                            employee_id, pay_period, clock_in_at, clock_out_at, status
                        )
                        VALUES (%s, '2026-13', NOW() - INTERVAL '1 hour', NOW(), 'REGISTRERET')
                        """,
                        (emp1,),
                    )
                with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
                    conn.execute("DELETE FROM employees WHERE id = %s", (emp1,))
                with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                    conn.execute(
                        """
                        INSERT INTO compliance_overrides (
                            context_type, rule_code, warning_message_da, justification, manager_id
                        )
                        VALUES ('SHIFT_SAVE', 'REST_11H', 'Advarsel', '  abc  ', %s)
                        """,
                        (emp1,),
                    )
                raise psycopg.Rollback()

    def test_uow_and_repositories_happy_and_failure_cases(self, pool: Any) -> None:
        uow_factory = make_uow_factory(pool)
        emp_a = uuid4()
        emp_b = uuid4()
        tok_a = f"tok-a-{uuid4()}"

        # Rollback on exception does not persist data
        with pytest.raises(RuntimeError, match="force rollback"), uow_factory() as uow:
            with uow.conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO employees (
                        id, full_name, email, password_hash, role,
                        contract_weekly_hours, hourly_wage_dkk
                    )
                    VALUES (%s, 'Temp Rollback', %s, 'h', 'BUTIKSMEDARBEJDER', 15.0, 150.00)
                    """,
                    (emp_a, f"rb-{emp_a}@bodyshift.dk"),
                )
            raise RuntimeError("force rollback")

        with uow_factory() as uow, uow.conn.cursor() as cur:
            cur.execute("SELECT id FROM employees WHERE id = %s", (emp_a,))
            assert cur.fetchone() is None

        # CheckViolationError translated cleanly on invalid opening hour weekday
        with pytest.raises(CheckViolationError), uow_factory() as uow:
            uow.store_settings.update_opening_hours(
                [StoreOpeningHourRecord(9, True, time(10, 0), time(19, 0), True)]
            )

        # Full repository round-trip + ownership protection inside a rolled-back UoW
        retained_repo = None
        with pytest.raises(RuntimeError, match="cleanup rollback"), uow_factory() as uow:
            retained_repo = uow.sessions
            for eid, name in ((emp_a, "Anna Test"), (emp_b, "Freja Test")):
                with uow.conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO employees (
                            id, full_name, email, password_hash, role,
                            contract_weekly_hours, hourly_wage_dkk
                        )
                        VALUES (%s, %s, %s, 'h', 'BUTIKSMEDARBEJDER', 20.0, 160.00)
                        """,
                        (eid, name, f"user-{eid}@bodyshift.dk"),
                    )

            # StoreSettingsRepository
            st = uow.store_settings.update_settings(
                store_name="The Body Shop – Test",
                supplement_evening_dkk=Decimal("31.00"),
                weekly_wage_budget_dkk=Decimal("15000.00"),
            )
            assert st.weekly_wage_budget_dkk == Decimal("15000.00")
            st = uow.store_settings.update_settings(weekly_wage_budget_dkk=None)
            assert st.weekly_wage_budget_dkk is None
            st = uow.store_settings.save_vapid_keys("pub-1", "priv-1")
            assert st.vapid_public_key == "pub-1"

            # SessionRepository + SQL injection resistance
            uow.sessions.create_session(tok_a, emp_a, datetime.now(UTC) + timedelta(days=7))
            found = uow.sessions.get_session_with_employee_by_hash(tok_a)
            assert found is not None and found.employee.id == emp_a
            assert (
                uow.sessions.get_session_with_employee_by_hash("'; DROP TABLE employees; --")
                is None
            )
            assert uow.sessions.delete_session(tok_a) is True
            assert uow.sessions.delete_session(tok_a) is False

            # NotificationRepository: get_by_id vs mark_read ownership separation (403 vs 404)
            created = uow.notifications.create_notifications(
                [
                    NewNotificationRecord(
                        recipient_id=emp_a,
                        category="CRITICAL_SHIFT",
                        title_da="Vagt opdateret",
                        body_da="Din vagt er ændret.",
                        link_path="/min-vagtplan",
                    )
                ]
            )
            notif = created[0]
            assert uow.notifications.get_by_id(notif.id) is not None
            assert uow.notifications.get_by_id(uuid4()) is None

            # Cross-employee mark_read MUST return None and NOT mutate is_read
            assert uow.notifications.mark_read(notif.id, emp_b) is None
            still_unread = uow.notifications.get_by_id(notif.id)
            assert still_unread is not None and still_unread.is_read is False
            assert uow.notifications.count_unread(emp_a) == 1

            # Owner mark_read succeeds
            marked = uow.notifications.mark_read(notif.id, emp_a)
            assert marked is not None and marked.is_read is True
            assert uow.notifications.count_unread(emp_a) == 0

            with pytest.raises(ValueError, match="limit"):
                uow.notifications.list_for_employee(emp_a, limit=0)

            # Preferences + push subscription ownership
            prefs = uow.notifications.get_or_create_preferences(emp_a)
            assert prefs.quiet_on_days_off is True
            prefs = uow.notifications.update_preferences(emp_a, mute_group_chat=True)
            assert prefs.mute_group_chat is True

            ep = f"https://push.example/{uuid4()}"
            uow.notifications.save_push_subscription(emp_a, ep, "p256", "auth")
            assert (
                uow.notifications.delete_push_subscription_by_endpoint(ep, employee_id=emp_b)
                is False
            )
            assert (
                uow.notifications.delete_push_subscription_by_endpoint(ep, employee_id=emp_a)
                is True
            )
            assert uow.notifications.delete_push_subscriptions_for_employee(emp_a) == 0

            raise RuntimeError("cleanup rollback")

        # Retained repo reference from rolled-back UoW MUST fail after __exit__
        assert retained_repo is not None
        with pytest.raises(RuntimeError, match="released"):
            retained_repo.get_session_with_employee_by_hash(tok_a)
