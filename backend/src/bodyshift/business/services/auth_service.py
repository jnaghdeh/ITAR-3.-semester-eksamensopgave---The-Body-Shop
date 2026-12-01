"""Authentication & server-side session lifecycle service (T029, US-02).

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Enforces:
- Argon2id credential verification via `pwdlib[argon2]`
- Opaque 256-bit session tokens stored strictly as SHA-256 hashes in PostgreSQL (`sessions`)
- Active account check (`is_active=TRUE`) with clear Danish 401 errors
- Mandatory first-login password policy (`>= 8` non-whitespace chars, distinct from current)
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from bodyshift.business.exceptions import (
    BodyShiftError,
    DatabaseUnavailableError,
    UnauthorizedError,
    ValidationError,
)
from bodyshift.business.models import AuthenticatedUser, AuthSessionResult
from bodyshift.business.services.employee_service import hash_password, verify_password
from bodyshift.business.services.session_service import (
    SessionService,
    _employee_to_authenticated_user,
    hash_session_token,
)
from bodyshift.data.db import DataError, DataUnavailableError
from bodyshift.data.uow import UnitOfWorkFactory

# Precomputed dummy Argon2id hash to equalize timing when email does not exist
_DUMMY_PASSWORD_HASH = hash_password("bodyshift-timing-equalizer-sentinel")

INVALID_CREDENTIALS_MSG_DA = "Forkert arbejds-e-mail eller adgangskode."
DEACTIVATED_ACCOUNT_MSG_DA = "Din konto er deaktiveret. Kontakt butikschefen."


def _validate_new_password(current_password: str, new_password: str) -> None:
    non_ws_count = sum(1 for ch in new_password if not ch.isspace())
    if len(new_password) < 8 or non_ws_count < 8:
        raise ValidationError(
            "Den nye adgangskode skal indeholde mindst 8 tegn ud over mellemrum."
        )
    if new_password == current_password:
        raise ValidationError(
            "Den nye adgangskode skal være forskellig fra din nuværende adgangskode."
        )


class AuthService:
    """Manages cookie-backed login, session validation, password change, and logout."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        session_ttl_days: int = 7,
        session_service: SessionService | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._session_ttl_days = max(session_ttl_days, 1)
        self._session_service = session_service or SessionService(uow_factory)

    def authenticate(
        self,
        *,
        email: str,
        password: str,
        user_agent: str | None = None,
    ) -> AuthSessionResult:
        """Verify credentials and active status, then persist a new PostgreSQL session."""
        clean_email = email.strip().lower()
        if not clean_email or not password:
            raise UnauthorizedError(INVALID_CREDENTIALS_MSG_DA, code="INVALID_CREDENTIALS")

        try:
            with self._uow_factory() as uow:
                employee = uow.employees.get_by_email(clean_email)
                if employee is None:
                    # Equalize Argon2id work factor even for unknown emails
                    verify_password(password, _DUMMY_PASSWORD_HASH)
                    raise UnauthorizedError(
                        INVALID_CREDENTIALS_MSG_DA,
                        code="INVALID_CREDENTIALS",
                    )

                if not verify_password(password, employee.password_hash):
                    raise UnauthorizedError(
                        INVALID_CREDENTIALS_MSG_DA,
                        code="INVALID_CREDENTIALS",
                    )

                if not employee.is_active:
                    raise UnauthorizedError(
                        DEACTIVATED_ACCOUNT_MSG_DA,
                        code="ACCOUNT_DEACTIVATED",
                    )

                raw_token = secrets.token_urlsafe(32)
                token_hash = hash_session_token(raw_token)
                expires_at = datetime.now(UTC) + timedelta(days=self._session_ttl_days)
                trimmed_ua = user_agent[:512] if user_agent else None

                uow.sessions.create_session(
                    token_hash=token_hash,
                    employee_id=employee.id,
                    expires_at=expires_at,
                    user_agent=trimmed_ua,
                )

                return AuthSessionResult(
                    user=_employee_to_authenticated_user(employee),
                    session_token=raw_token,
                    expires_at=expires_at,
                )
        except UnauthorizedError:
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def validate_session(self, raw_token: str | None) -> AuthenticatedUser:
        """Validate an opaque session cookie token via PostgreSQL."""
        return self._session_service.validate_session(raw_token)

    def change_password(
        self,
        *,
        employee_id: UUID,
        current_password: str,
        new_password: str,
    ) -> AuthenticatedUser:
        """Verify current password, enforce FR-002 policy, update hash, and clear flag."""
        _validate_new_password(current_password, new_password)
        new_hash = hash_password(new_password)

        try:
            with self._uow_factory() as uow:
                employee = uow.employees.get_by_id(employee_id)
                if employee is None or not employee.is_active:
                    raise UnauthorizedError(
                        DEACTIVATED_ACCOUNT_MSG_DA,
                        code="ACCOUNT_DEACTIVATED",
                    )

                if not verify_password(current_password, employee.password_hash):
                    raise UnauthorizedError(
                        "Den nuværende adgangskode er forkert.",
                        code="INVALID_CREDENTIALS",
                    )

                if verify_password(new_password, employee.password_hash):
                    raise ValidationError(
                        "Den nye adgangskode skal være forskellig fra din nuværende adgangskode."
                    )

                updated = uow.employees.set_password_hash(
                    employee_id,
                    new_hash,
                    must_change_password=False,
                )
                if updated is None:
                    raise UnauthorizedError()

                return _employee_to_authenticated_user(updated)
        except (UnauthorizedError, ValidationError):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def logout(self, raw_token: str | None) -> None:
        """Delete the current server-side session row from PostgreSQL."""
        if raw_token is None or not raw_token.strip():
            return
        token_hash = hash_session_token(raw_token.strip())
        try:
            with self._uow_factory() as uow:
                uow.sessions.delete_session(token_hash)
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc
