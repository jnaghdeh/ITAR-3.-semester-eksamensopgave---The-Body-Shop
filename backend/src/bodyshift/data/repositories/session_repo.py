"""PostgreSQL repository for server-side HttpOnly sessions."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg

from bodyshift.data.db import DataError, run_db_operation
from bodyshift.data.records import (
    EmployeeRecord,
    SessionRecord,
    SessionWithEmployeeRecord,
)

ConnectionSource = psycopg.Connection[Any] | Callable[[], psycopg.Connection[Any]]


def _row_to_session(row: dict[str, Any]) -> SessionRecord:
    return SessionRecord(
        token_hash=row["token_hash"],
        employee_id=row["employee_id"],
        created_at=row["created_at"],
        expires_at=row["expires_at"],
        user_agent=row["user_agent"],
    )


class SessionRepository:
    """Parameterised SQL operations on the `sessions` table."""

    def __init__(self, conn: ConnectionSource) -> None:
        self._conn_source = conn

    @property
    def _conn(self) -> psycopg.Connection[Any]:
        return (
            self._conn_source()
            if callable(self._conn_source)
            else self._conn_source
        )

    def create_session(
        self,
        token_hash: str,
        employee_id: UUID,
        expires_at: datetime,
        user_agent: str | None = None,
    ) -> SessionRecord:
        def _exec() -> SessionRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO sessions (token_hash, employee_id, expires_at, user_agent)
                    VALUES (%s, %s, %s, %s)
                    RETURNING token_hash, employee_id, created_at, expires_at, user_agent
                    """,
                    (token_hash, employee_id, expires_at, user_agent),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to create session record.")
                return _row_to_session(row)

        return run_db_operation(_exec)

    def get_session_with_employee_by_hash(
        self,
        token_hash: str,
    ) -> SessionWithEmployeeRecord | None:
        def _exec() -> SessionWithEmployeeRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        s.token_hash,
                        s.employee_id,
                        s.created_at AS session_created_at,
                        s.expires_at,
                        s.user_agent,
                        e.id,
                        e.full_name,
                        e.email,
                        e.password_hash,
                        e.role,
                        e.contract_weekly_hours,
                        e.hourly_wage_dkk,
                        e.is_active,
                        e.must_change_password,
                        e.calendar_token,
                        e.deactivated_at,
                        e.created_at AS employee_created_at,
                        e.updated_at AS employee_updated_at,
                        COALESCE(
                            ARRAY_AGG(ec.competency ORDER BY ec.competency)
                            FILTER (WHERE ec.competency IS NOT NULL),
                            ARRAY[]::TEXT[]
                        ) AS competencies
                    FROM sessions s
                    JOIN employees e ON e.id = s.employee_id
                    LEFT JOIN employee_competencies ec ON ec.employee_id = e.id
                    WHERE s.token_hash = %s
                    GROUP BY s.token_hash, e.id
                    """,
                    (token_hash,),
                )
                row = cur.fetchone()
                if row is None:
                    return None
                session = SessionRecord(
                    token_hash=row["token_hash"],
                    employee_id=row["employee_id"],
                    created_at=row["session_created_at"],
                    expires_at=row["expires_at"],
                    user_agent=row["user_agent"],
                )
                employee = EmployeeRecord(
                    id=row["id"],
                    full_name=row["full_name"],
                    email=row["email"],
                    password_hash=row["password_hash"],
                    role=row["role"],
                    contract_weekly_hours=row["contract_weekly_hours"],
                    hourly_wage_dkk=row["hourly_wage_dkk"],
                    is_active=row["is_active"],
                    must_change_password=row["must_change_password"],
                    calendar_token=row["calendar_token"],
                    deactivated_at=row["deactivated_at"],
                    created_at=row["employee_created_at"],
                    updated_at=row["employee_updated_at"],
                    competencies=tuple(row["competencies"] or ()),
                )
                return SessionWithEmployeeRecord(session=session, employee=employee)

        return run_db_operation(_exec)

    def delete_session(self, token_hash: str) -> bool:
        def _exec() -> bool:
            with self._conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM sessions WHERE token_hash = %s",
                    (token_hash,),
                )
                return cur.rowcount > 0

        return run_db_operation(_exec)

    def delete_sessions_for_employee(self, employee_id: UUID) -> int:
        def _exec() -> int:
            with self._conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM sessions WHERE employee_id = %s",
                    (employee_id,),
                )
                return cur.rowcount

        return run_db_operation(_exec)
