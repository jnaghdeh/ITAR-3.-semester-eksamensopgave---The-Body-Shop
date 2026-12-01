"""PostgreSQL connection pool, schema runner, health probe, and DB error translation.

Layer 3 (data) ONLY: zero imports from bodyshift.business or bodyshift.presentation.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
from psycopg import errors as pg_errors
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolClosed, PoolTimeout

SCHEMA_SQL_PATH = Path(__file__).resolve().parent / "sql" / "001_schema.sql"


class DataError(Exception):
    """Base persistence-layer exception decoupling callers from psycopg."""


class DataUnavailableError(DataError):
    """Raised when PostgreSQL is unreachable, times out, or drops a connection."""


class UniqueViolationError(DataError):
    """Raised on PostgreSQL UNIQUE constraint or unique index violation."""

    def __init__(self, message: str, *, constraint_name: str | None = None) -> None:
        self.constraint_name = constraint_name
        super().__init__(message)


class ForeignKeyViolationError(DataError):
    """Raised on PostgreSQL FOREIGN KEY / ON DELETE RESTRICT violation."""

    def __init__(self, message: str, *, constraint_name: str | None = None) -> None:
        self.constraint_name = constraint_name
        super().__init__(message)


class CheckViolationError(DataError):
    """Raised on PostgreSQL CHECK constraint violation."""

    def __init__(self, message: str, *, constraint_name: str | None = None) -> None:
        self.constraint_name = constraint_name
        super().__init__(message)


def translate_db_error(exc: Exception) -> DataError:
    """Translate psycopg and pool exceptions into pure data-layer exceptions.

    Only genuine connectivity, timeout, and pool-availability failures map to
    DataUnavailableError (HTTP 503). SQL/integrity/transaction errors map to
    specific constraint subclasses or base DataError.
    """
    if isinstance(exc, DataError):
        return exc
    if isinstance(
        exc,
        (
            PoolTimeout,
            PoolClosed,
            psycopg.OperationalError,
            psycopg.InterfaceError,
            TimeoutError,
            OSError,
        ),
    ):
        return DataUnavailableError(str(exc))
    if isinstance(exc, pg_errors.UniqueViolation):
        return UniqueViolationError(
            str(exc),
            constraint_name=getattr(exc.diag, "constraint_name", None),
        )
    if isinstance(exc, pg_errors.ForeignKeyViolation):
        return ForeignKeyViolationError(
            str(exc),
            constraint_name=getattr(exc.diag, "constraint_name", None),
        )
    if isinstance(exc, pg_errors.CheckViolation):
        return CheckViolationError(
            str(exc),
            constraint_name=getattr(exc.diag, "constraint_name", None),
        )
    return DataError(str(exc))


def run_db_operation[T](fn: Callable[[], T]) -> T:
    """Execute a DB callable and translate any psycopg/pool errors."""
    try:
        return fn()
    except DataError:
        raise
    except (psycopg.Error, PoolTimeout, PoolClosed, TimeoutError, OSError) as exc:
        raise translate_db_error(exc) from exc


def create_pool(
    database_url: str,
    *,
    min_size: int = 1,
    max_size: int = 10,
    timeout: float = 5.0,
    open_pool: bool = True,
) -> ConnectionPool[Any]:
    """Create and optionally open a psycopg_pool ConnectionPool using dict_row."""

    def _build() -> ConnectionPool[Any]:
        pool: ConnectionPool[Any] = ConnectionPool(
            conninfo=database_url,
            min_size=min_size,
            max_size=max_size,
            timeout=timeout,
            open=open_pool,
            kwargs={"row_factory": dict_row, "autocommit": False},
        )
        if open_pool:
            try:
                pool.wait(timeout=timeout)
            except Exception:
                pool.close()
                raise
        return pool

    return run_db_operation(_build)


def close_pool(pool: ConnectionPool[Any] | None) -> None:
    """Gracefully close an open connection pool."""
    if pool is not None:
        pool.close()


def apply_schema(
    pool: ConnectionPool[Any],
    schema_path: Path | None = None,
) -> None:
    """Apply the idempotent PostgreSQL 17 DDL script inside a transaction."""
    sql_file = schema_path or SCHEMA_SQL_PATH
    ddl = sql_file.read_text(encoding="utf-8")

    def _exec() -> None:
        with pool.connection(timeout=10.0) as conn, conn.transaction():
            conn.execute(ddl)

    run_db_operation(_exec)


def check_database_health(pool: ConnectionPool[Any], *, timeout: float = 2.0) -> bool:
    """Probe PostgreSQL connectivity; returns True when healthy or raises DataUnavailableError."""

    def _probe() -> bool:
        with pool.connection(timeout=timeout) as conn, conn.cursor() as cur:
            cur.execute("SELECT 1 AS ok")
            row = cur.fetchone()
            return bool(row and row.get("ok") == 1)

    return run_db_operation(_probe)
