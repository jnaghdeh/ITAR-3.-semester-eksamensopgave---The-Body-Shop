"""Session validation service for HttpOnly PostgreSQL sessions.

Layer 2 (business) ONLY: validates opaque session cookies via SessionRepository
without exposing data-layer imports to presentation.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from bodyshift.business.exceptions import (
    BodyShiftError,
    DatabaseUnavailableError,
    UnauthorizedError,
)
from bodyshift.business.models import AuthenticatedUser
from bodyshift.data.db import DataError, DataUnavailableError
from bodyshift.data.records import EmployeeRecord
from bodyshift.data.uow import UnitOfWorkFactory


def hash_session_token(raw_token: str) -> str:
    """Return the canonical SHA-256 hex digest stored in `sessions.token_hash`."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _employee_to_authenticated_user(record: EmployeeRecord) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=record.id,
        full_name=record.full_name,
        email=record.email,
        role=record.role,
        contract_weekly_hours=record.contract_weekly_hours,
        hourly_wage_dkk=record.hourly_wage_dkk,
        is_active=record.is_active,
        must_change_password=record.must_change_password,
        calendar_token=record.calendar_token,
        deactivated_at=record.deactivated_at,
        created_at=record.created_at,
        updated_at=record.updated_at,
        competencies=record.competencies,
    )


class SessionService:
    """Validates server-side session cookies against PostgreSQL."""

    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    def validate_session(self, raw_token: str | None) -> AuthenticatedUser:
        """Resolve an active employee from a raw cookie token or raise UnauthorizedError.

        Expired or deactivated session rows are deleted inside the UnitOfWork and
        committed BEFORE raising UnauthorizedError so cleanup is never rolled back.
        """
        if raw_token is None or not raw_token.strip():
            raise UnauthorizedError()

        token_hash = hash_session_token(raw_token.strip())
        now = datetime.now(UTC)

        expired = False
        deactivated = False
        user: AuthenticatedUser | None = None

        try:
            with self._uow_factory() as uow:
                found = uow.sessions.get_session_with_employee_by_hash(token_hash)
                if found is not None:
                    if found.session.expires_at <= now:
                        uow.sessions.delete_session(token_hash)
                        expired = True
                    elif not found.employee.is_active:
                        uow.sessions.delete_session(token_hash)
                        deactivated = True
                    else:
                        user = _employee_to_authenticated_user(found.employee)
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        if expired:
            raise UnauthorizedError("Din session er udløbet. Log venligst ind igen.")
        if deactivated:
            raise UnauthorizedError("Din konto er deaktiveret. Kontakt Butikschefen.")
        if user is None:
            raise UnauthorizedError()
        return user
