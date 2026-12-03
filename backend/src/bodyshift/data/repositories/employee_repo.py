"""PostgreSQL repository for employee profiles, competencies, and atomic offboarding (T022).

Layer 3 (data) ONLY: zero imports from bodyshift.business or bodyshift.presentation.
GDPR invariant (FR-005): `employees` intentionally has NO phone number column.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg

from bodyshift.data.db import DataError, run_db_operation
from bodyshift.data.records import EmployeeRecord

ConnectionSource = psycopg.Connection[Any] | Callable[[], psycopg.Connection[Any]]

VALID_ROLES = frozenset({"BUTIKSCHEF", "BUTIKSMEDARBEJDER"})
VALID_COMPETENCIES = frozenset({"AABNE_LUKKEANSVARLIG", "ERFAREN", "NYANSAT"})

_SELECT_EMPLOYEE_WITH_COMPETENCIES = """
SELECT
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
    e.created_at,
    e.updated_at,
    COALESCE(
        ARRAY_AGG(ec.competency ORDER BY ec.competency)
        FILTER (WHERE ec.competency IS NOT NULL),
        ARRAY[]::TEXT[]
    ) AS competencies
FROM employees e
LEFT JOIN employee_competencies ec ON ec.employee_id = e.id
"""


def _row_to_employee(row: dict[str, Any]) -> EmployeeRecord:
    return EmployeeRecord(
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
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        competencies=tuple(row["competencies"] or ()),
    )


def _normalize_competencies(competencies: Sequence[str]) -> tuple[str, ...]:
    unique = sorted({comp.strip() for comp in competencies})
    for comp in unique:
        if comp not in VALID_COMPETENCIES:
            raise ValueError(f"Unsupported competency tag: {comp!r}")
    return tuple(unique)


class EmployeeRepository:
    """Parameterised SQL operations on `employees`, `employee_competencies`, and offboarding."""

    def __init__(self, conn: ConnectionSource) -> None:
        self._conn_source = conn

    @property
    def _conn(self) -> psycopg.Connection[Any]:
        return (
            self._conn_source()
            if callable(self._conn_source)
            else self._conn_source
        )

    def list_all_with_competencies(self) -> list[EmployeeRecord]:
        def _exec() -> list[EmployeeRecord]:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    {_SELECT_EMPLOYEE_WITH_COMPETENCIES}
                    GROUP BY e.id
                    ORDER BY e.is_active DESC, LOWER(e.full_name) ASC, e.id ASC
                    """
                )
                return [_row_to_employee(row) for row in cur.fetchall()]

        return run_db_operation(_exec)

    def get_by_id(self, employee_id: UUID) -> EmployeeRecord | None:
        def _exec() -> EmployeeRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    {_SELECT_EMPLOYEE_WITH_COMPETENCIES}
                    WHERE e.id = %s
                    GROUP BY e.id
                    """,
                    (employee_id,),
                )
                row = cur.fetchone()
                return _row_to_employee(row) if row is not None else None

        return run_db_operation(_exec)

    def get_by_email(self, email: str) -> EmployeeRecord | None:
        normalized = email.strip().lower()

        def _exec() -> EmployeeRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    {_SELECT_EMPLOYEE_WITH_COMPETENCIES}
                    WHERE LOWER(e.email) = LOWER(%s)
                    GROUP BY e.id
                    """,
                    (normalized,),
                )
                row = cur.fetchone()
                return _row_to_employee(row) if row is not None else None

        return run_db_operation(_exec)

    def create_employee(
        self,
        *,
        full_name: str,
        email: str,
        password_hash: str,
        role: str,
        contract_weekly_hours: Decimal,
        hourly_wage_dkk: Decimal,
        competencies: Sequence[str] = (),
        must_change_password: bool = True,
    ) -> EmployeeRecord:
        normalized_email = email.strip().lower()
        normalized_name = full_name.strip()
        normalized_competencies = _normalize_competencies(competencies)

        def _exec() -> EmployeeRecord:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO employees (
                        full_name,
                        email,
                        password_hash,
                        role,
                        contract_weekly_hours,
                        hourly_wage_dkk,
                        is_active,
                        must_change_password
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, TRUE, %s)
                    RETURNING
                        id,
                        full_name,
                        email,
                        password_hash,
                        role,
                        contract_weekly_hours,
                        hourly_wage_dkk,
                        is_active,
                        must_change_password,
                        calendar_token,
                        deactivated_at,
                        created_at,
                        updated_at
                    """,
                    (
                        normalized_name,
                        normalized_email,
                        password_hash,
                        role,
                        contract_weekly_hours,
                        hourly_wage_dkk,
                        must_change_password,
                    ),
                )
                row = cur.fetchone()
                if row is None:
                    raise DataError("Failed to create employee record.")

                employee_id: UUID = row["id"]
                if normalized_competencies:
                    cur.executemany(
                        """
                        INSERT INTO employee_competencies (employee_id, competency)
                        VALUES (%s, %s)
                        ON CONFLICT (employee_id, competency) DO NOTHING
                        """,
                        [(employee_id, comp) for comp in normalized_competencies],
                    )

                return EmployeeRecord(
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
                    created_at=row["created_at"],
                    updated_at=row["updated_at"],
                    competencies=normalized_competencies,
                )

        return run_db_operation(_exec)

    def update_employee(
        self,
        employee_id: UUID,
        *,
        full_name: str | None = None,
        email: str | None = None,
        role: str | None = None,
        contract_weekly_hours: Decimal | None = None,
        hourly_wage_dkk: Decimal | None = None,
    ) -> EmployeeRecord | None:
        assignments: list[str] = []
        params: list[Any] = []

        if full_name is not None:
            assignments.append("full_name = %s")
            params.append(full_name.strip())
        if email is not None:
            assignments.append("email = %s")
            params.append(email.strip().lower())
        if role is not None:
            assignments.append("role = %s")
            params.append(role)
        if contract_weekly_hours is not None:
            assignments.append("contract_weekly_hours = %s")
            params.append(contract_weekly_hours)
        if hourly_wage_dkk is not None:
            assignments.append("hourly_wage_dkk = %s")
            params.append(hourly_wage_dkk)

        def _exec() -> EmployeeRecord | None:
            if assignments:
                assignments.append("updated_at = NOW()")
                params.append(employee_id)
                with self._conn.cursor() as cur:
                    cur.execute(
                        f"UPDATE employees SET {', '.join(assignments)} WHERE id = %s RETURNING id",
                        tuple(params),
                    )
                    if cur.fetchone() is None:
                        return None
            return self.get_by_id(employee_id)

        return run_db_operation(_exec)

    def replace_competencies(
        self,
        employee_id: UUID,
        competencies: Sequence[str],
    ) -> tuple[str, ...]:
        normalized = _normalize_competencies(competencies)

        def _exec() -> tuple[str, ...]:
            with self._conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM employee_competencies WHERE employee_id = %s",
                    (employee_id,),
                )
                if normalized:
                    cur.executemany(
                        """
                        INSERT INTO employee_competencies (employee_id, competency)
                        VALUES (%s, %s)
                        ON CONFLICT (employee_id, competency) DO NOTHING
                        """,
                        [(employee_id, comp) for comp in normalized],
                    )
                cur.execute(
                    "UPDATE employees SET updated_at = NOW() WHERE id = %s",
                    (employee_id,),
                )
            return normalized

        return run_db_operation(_exec)

    def set_password_hash(
        self,
        employee_id: UUID,
        password_hash: str,
        *,
        must_change_password: bool,
    ) -> EmployeeRecord | None:
        def _exec() -> EmployeeRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE employees
                    SET password_hash = %s,
                        must_change_password = %s,
                        updated_at = NOW()
                    WHERE id = %s
                    RETURNING id
                    """,
                    (password_hash, must_change_password, employee_id),
                )
                if cur.fetchone() is None:
                    return None
            return self.get_by_id(employee_id)

        return run_db_operation(_exec)

    def count_active_managers(self, *, for_update: bool = False) -> int:
        """Count currently active BUTIKSCHEF accounts, optionally locking rows to prevent races."""

        def _exec() -> int:
            with self._conn.cursor() as cur:
                if for_update:
                    cur.execute(
                        """
                        SELECT id
                        FROM employees
                        WHERE role = 'BUTIKSCHEF' AND is_active = TRUE
                        FOR UPDATE
                        """
                    )
                    return len(cur.fetchall())
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM employees
                    WHERE role = 'BUTIKSCHEF' AND is_active = TRUE
                    """
                )
                row = cur.fetchone()
                return int(row["cnt"]) if row is not None else 0

        return run_db_operation(_exec)

    def deactivate_employee(self, employee_id: UUID) -> EmployeeRecord | None:
        """Atomically deactivate employee and revoke sessions, push, .ics, swaps, and future shifts.

        Preserves all historical shifts (starts_at <= NOW()), time_entries, and audit logs
        per FR-003 and data-model.md.
        """

        def _exec() -> EmployeeRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE employees
                    SET is_active = FALSE,
                        deactivated_at = COALESCE(deactivated_at, NOW()),
                        calendar_token = NULL,
                        updated_at = NOW()
                    WHERE id = %s
                    RETURNING id
                    """,
                    (employee_id,),
                )
                if cur.fetchone() is None:
                    return None

                # Immediately revoke all active HTTP sessions
                cur.execute(
                    "DELETE FROM sessions WHERE employee_id = %s",
                    (employee_id,),
                )

                # Remove registered W3C Web Push device subscriptions
                cur.execute(
                    "DELETE FROM push_subscriptions WHERE employee_id = %s",
                    (employee_id,),
                )

                # Cancel all pending swap/claim requests involving this employee
                # or their unassigned future shifts
                cur.execute(
                    """
                    UPDATE swap_requests
                    SET status = 'ANNULLERET'
                    WHERE status IN ('AFVENTER_KOLLEGA', 'AFVENTER_CHEF')
                      AND (
                          requester_id = %s
                          OR target_employee_id = %s
                          OR source_shift_id IN (
                              SELECT id FROM shifts WHERE employee_id = %s AND starts_at > NOW()
                          )
                          OR counter_shift_id IN (
                              SELECT id FROM shifts WHERE employee_id = %s AND starts_at > NOW()
                          )
                      )
                    """,
                    (employee_id, employee_id, employee_id, employee_id),
                )

                # Unassign future shifts so they surface as uncovered ("Ikke dækket"),
                # while strictly preserving historical shifts (starts_at <= NOW()).
                cur.execute(
                    """
                    UPDATE shifts
                    SET employee_id = NULL,
                        open_status = 'NONE',
                        is_sick_reported = FALSE,
                        version = version + 1,
                        updated_at = NOW()
                    WHERE employee_id = %s
                      AND starts_at > NOW()
                    """,
                    (employee_id,),
                )

            return self.get_by_id(employee_id)

        return run_db_operation(_exec)

    def reactivate_employee(self, employee_id: UUID) -> EmployeeRecord | None:
        """Reactivate a previously deactivated employee profile."""

        def _exec() -> EmployeeRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE employees
                    SET is_active = TRUE,
                        deactivated_at = NULL,
                        updated_at = NOW()
                    WHERE id = %s
                    RETURNING id
                    """,
                    (employee_id,),
                )
                if cur.fetchone() is None:
                    return None
            return self.get_by_id(employee_id)

        return run_db_operation(_exec)

    def has_historical_references(self, employee_id: UUID) -> bool:
        """Return True if any RESTRICT-constrained historical table references `employee_id`."""

        def _exec() -> bool:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT (
                        EXISTS (SELECT 1 FROM shifts WHERE employee_id = %s)
                        OR EXISTS (
                            SELECT 1 FROM time_entries
                            WHERE employee_id = %s OR approved_by = %s
                        )
                        OR EXISTS (
                            SELECT 1 FROM time_entry_audit_logs WHERE actor_id = %s
                        )
                        OR EXISTS (
                            SELECT 1 FROM compliance_overrides WHERE manager_id = %s
                        )
                        OR EXISTS (
                            SELECT 1 FROM shift_change_confirmations WHERE employee_id = %s
                        )
                        OR EXISTS (
                            SELECT 1 FROM swap_requests
                            WHERE requester_id = %s
                               OR target_employee_id = %s
                               OR reviewed_by = %s
                        )
                        OR EXISTS (
                            SELECT 1 FROM sick_reports
                            WHERE employee_id = %s
                               OR reviewed_by = %s
                               OR released_by = %s
                        )
                        OR EXISTS (SELECT 1 FROM chat_messages WHERE sender_id = %s)
                        OR EXISTS (SELECT 1 FROM announcements WHERE author_id = %s)
                        OR EXISTS (
                            SELECT 1 FROM announcement_read_receipts WHERE employee_id = %s
                        )
                        OR EXISTS (
                            SELECT 1 FROM checklist_completions WHERE completed_by = %s
                        )
                        OR EXISTS (SELECT 1 FROM handover_notes WHERE author_id = %s)
                        OR EXISTS (SELECT 1 FROM planning_periods WHERE created_by = %s)
                        OR EXISTS (
                            SELECT 1 FROM unavailability_records
                            WHERE employee_id = %s
                               OR recorded_by = %s
                               OR reviewed_by = %s
                        )
                        OR EXISTS (SELECT 1 FROM schedules WHERE published_by = %s)
                        OR EXISTS (SELECT 1 FROM shift_templates WHERE created_by = %s)
                        OR EXISTS (SELECT 1 FROM payroll_exports WHERE exported_by = %s)
                    ) AS has_refs
                    """,
                    (employee_id,) * 24,
                )
                row = cur.fetchone()
                return bool(row["has_refs"]) if row is not None else False

        return run_db_operation(_exec)

    def delete_employee(self, employee_id: UUID) -> bool:
        """Permanently delete an unused employee record with zero historical references."""

        def _exec() -> bool:
            with self._conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM employees WHERE id = %s RETURNING id",
                    (employee_id,),
                )
                return cur.fetchone() is not None

        return run_db_operation(_exec)

    def archive_and_release_email(
        self,
        employee_id: UUID,
        archived_email: str,
    ) -> EmployeeRecord | None:
        """Replace a deactivated employee's email with an archived placeholder to free reuse."""

        def _exec() -> EmployeeRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE employees
                    SET email = %s,
                        is_active = FALSE,
                        deactivated_at = COALESCE(deactivated_at, NOW()),
                        calendar_token = NULL,
                        updated_at = NOW()
                    WHERE id = %s
                    RETURNING id
                    """,
                    (archived_email, employee_id),
                )
                if cur.fetchone() is None:
                    return None
            return self.get_by_id(employee_id)

        return run_db_operation(_exec)

    def get_by_calendar_token(self, calendar_token: str) -> EmployeeRecord | None:
        """Look up an active employee by their private `.ics` calendar token."""
        token = calendar_token.strip()
        if not token:
            return None

        def _exec() -> EmployeeRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    f"""
                    {_SELECT_EMPLOYEE_WITH_COMPETENCIES}
                    WHERE e.calendar_token = %s AND e.is_active = TRUE
                    GROUP BY e.id
                    """,
                    (token,),
                )
                row = cur.fetchone()
                return _row_to_employee(row) if row is not None else None

        return run_db_operation(_exec)

    def update_calendar_token(
        self,
        employee_id: UUID,
        calendar_token: str | None,
    ) -> EmployeeRecord | None:
        def _exec() -> EmployeeRecord | None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE employees
                    SET calendar_token = %s,
                        updated_at = NOW()
                    WHERE id = %s
                    RETURNING id
                    """,
                    (calendar_token, employee_id),
                )
                if cur.fetchone() is None:
                    return None
            return self.get_by_id(employee_id)

        return run_db_operation(_exec)
