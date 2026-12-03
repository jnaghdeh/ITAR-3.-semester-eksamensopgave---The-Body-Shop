"""Employee management service: CRUD, temporary passwords, and atomic offboarding (T024).

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Enforces GDPR data minimisation (FR-005), Argon2id password hashing (FR-001),
last-active-Butikschef guard (FR-003), and immediate post-commit WebSocket revocation.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable, Sequence
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from bodyshift.business.exceptions import (
    BodyShiftError,
    ConflictError,
    DatabaseUnavailableError,
    NotFoundError,
    ValidationError,
)
from bodyshift.business.models import (
    ColleagueSummary,
    EmployeeCreatedResult,
    EmployeeDeleteResult,
    EmployeeProfile,
    PasswordResetResult,
)
from bodyshift.data.db import (
    CheckViolationError,
    DataError,
    DataUnavailableError,
    UniqueViolationError,
)
from bodyshift.data.records import EmployeeRecord
from bodyshift.data.uow import UnitOfWorkFactory

VALID_ROLES = frozenset({"BUTIKSCHEF", "BUTIKSMEDARBEJDER"})
VALID_COMPETENCIES = frozenset({"AABNE_LUKKEANSVARLIG", "ERFAREN", "NYANSAT"})

MAX_CONTRACT_WEEKLY_HOURS = Decimal("48.0")
MAX_HOURLY_WAGE_DKK = Decimal("999999.99")

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PASSWORD_HASHER = PasswordHash((Argon2Hasher(),))

# Unambiguous character sets for readable one-time temporary passwords (FR-001)
_UPPER = "ABCDEFGHJKLMNPQRSTUVWXYZ"
_LOWER = "abcdefghijkmnopqrstuvwxyz"
_DIGITS = "23456789"
_SYMBOLS = "!@#%&*?"
_ALL_CHARS = _UPPER + _LOWER + _DIGITS + _SYMBOLS


def generate_temporary_password(length: int = 14) -> str:
    """Generate a high-entropy, non-whitespace one-time temporary password."""
    effective_length = max(length, 12)
    chars = [
        secrets.choice(_UPPER),
        secrets.choice(_LOWER),
        secrets.choice(_DIGITS),
        secrets.choice(_SYMBOLS),
        *[secrets.choice(_ALL_CHARS) for _ in range(effective_length - 4)],
    ]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _PASSWORD_HASHER.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    return _PASSWORD_HASHER.verify(plain_password, password_hash)


def _to_employee_profile(record: EmployeeRecord) -> EmployeeProfile:
    return EmployeeProfile(
        id=record.id,
        full_name=record.full_name,
        email=record.email,
        role=record.role,
        competencies=record.competencies,
        is_active=record.is_active,
        contract_weekly_hours=record.contract_weekly_hours,
        hourly_wage_dkk=record.hourly_wage_dkk,
        must_change_password=record.must_change_password,
        deactivated_at=record.deactivated_at,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _to_colleague_summary(record: EmployeeRecord) -> ColleagueSummary:
    return ColleagueSummary(
        id=record.id,
        full_name=record.full_name,
        role=record.role,
        competencies=record.competencies,
        is_active=record.is_active,
    )


def _validate_full_name(full_name: str) -> str:
    cleaned = full_name.strip()
    if len(cleaned) < 2:
        raise ValidationError("Fulde navn skal indeholde mindst 2 tegn.")
    return cleaned


def _validate_email(email: str) -> str:
    cleaned = email.strip().lower()
    if not _EMAIL_RE.match(cleaned) or len(cleaned) > 254:
        raise ValidationError("Indtast venligst en gyldig arbejds-e-mailadresse.")
    return cleaned


def _validate_role(role: str) -> str:
    if role not in VALID_ROLES:
        raise ValidationError("Ugyldig rolle. Vælg enten Butikschef eller Butiksmedarbejder.")
    return role


def _validate_contract_hours(hours: Decimal) -> Decimal:
    if not hours.is_finite():
        raise ValidationError("Kontraktnorm skal være et gyldigt tal.")
    quantized = hours.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if quantized <= Decimal("0.0") or quantized > MAX_CONTRACT_WEEKLY_HOURS:
        raise ValidationError(
            "Kontraktnorm (timer/uge) skal være større end 0 og højst 48,0 timer."
        )
    return quantized


def _validate_hourly_wage(wage: Decimal) -> Decimal:
    if not wage.is_finite():
        raise ValidationError("Timeløn skal være et gyldigt beløb.")
    quantized = wage.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if quantized < Decimal("0.00") or quantized > MAX_HOURLY_WAGE_DKK:
        raise ValidationError(
            f"Timeløn skal være mellem 0 og {MAX_HOURLY_WAGE_DKK} DKK."
        )
    return quantized


ARCHIVED_EMAIL_DOMAIN = "@archived.bodyshift.local"


def _validate_competencies(competencies: Sequence[str]) -> tuple[str, ...]:
    unique: list[str] = []
    seen: set[str] = set()
    for comp in competencies:
        cleaned = comp.strip()
        if cleaned not in VALID_COMPETENCIES:
            raise ValidationError(f"Ukendt kompetence: '{comp}'.")
        if cleaned not in seen:
            seen.add(cleaned)
            unique.append(cleaned)
    if not unique:
        raise ValidationError("Vælg mindst én kompetence for medarbejderen.")
    return tuple(sorted(unique))


class EmployeeService:
    """Use-case service for staff profiles, temporary passwords, and offboarding (US-01)."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        session_revoker: Callable[[UUID], None] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._session_revoker = session_revoker

    def list_employees_for_manager(self) -> list[EmployeeProfile]:
        """Return full employee profiles (active and deactivated) for Butikschef."""
        try:
            with self._uow_factory() as uow:
                records = uow.employees.list_all_with_competencies()
                return [_to_employee_profile(rec) for rec in records]
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def list_colleagues(self) -> list[ColleagueSummary]:
        """Return GDPR-safe active colleague directory (zero wages, emails, or phones)."""
        try:
            with self._uow_factory() as uow:
                records = uow.employees.list_all_with_competencies()
                return [_to_colleague_summary(rec) for rec in records if rec.is_active]
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def create_employee(
        self,
        *,
        full_name: str,
        email: str,
        role: str,
        contract_weekly_hours: Decimal,
        hourly_wage_dkk: Decimal,
        competencies: Sequence[str],
    ) -> EmployeeCreatedResult:
        """Create an active employee profile with a one-time Argon2id temporary password."""
        clean_name = _validate_full_name(full_name)
        clean_email = _validate_email(email)
        clean_role = _validate_role(role)
        clean_hours = _validate_contract_hours(contract_weekly_hours)
        clean_wage = _validate_hourly_wage(hourly_wage_dkk)
        clean_competencies = _validate_competencies(competencies)

        temp_password = generate_temporary_password()
        password_hash = hash_password(temp_password)

        try:
            with self._uow_factory() as uow:
                existing = uow.employees.get_by_email(clean_email)
                if existing is not None:
                    raise ConflictError(
                        "En medarbejder med denne e-mailadresse findes allerede.",
                        code="DUPLICATE_EMAIL",
                    )

                created = uow.employees.create_employee(
                    full_name=clean_name,
                    email=clean_email,
                    password_hash=password_hash,
                    role=clean_role,
                    contract_weekly_hours=clean_hours,
                    hourly_wage_dkk=clean_wage,
                    competencies=clean_competencies,
                    must_change_password=True,
                )
                return EmployeeCreatedResult(
                    employee=_to_employee_profile(created),
                    temporary_password=temp_password,
                )
        except (ConflictError, ValidationError):
            raise
        except UniqueViolationError as exc:
            raise ConflictError(
                "En medarbejder med denne e-mailadresse findes allerede.",
                code="DUPLICATE_EMAIL",
            ) from exc
        except CheckViolationError as exc:
            raise ValidationError(
                "De indtastede medarbejderoplysninger overholder ikke kravene."
            ) from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def update_employee(
        self,
        employee_id: UUID,
        *,
        full_name: str | None = None,
        email: str | None = None,
        role: str | None = None,
        contract_weekly_hours: Decimal | None = None,
        hourly_wage_dkk: Decimal | None = None,
        competencies: Sequence[str] | None = None,
    ) -> EmployeeProfile:
        """Update an existing employee's details, role, wage, norm, or competencies."""
        clean_name = _validate_full_name(full_name) if full_name is not None else None
        clean_email = _validate_email(email) if email is not None else None
        clean_role = _validate_role(role) if role is not None else None
        clean_hours = (
            _validate_contract_hours(contract_weekly_hours)
            if contract_weekly_hours is not None
            else None
        )
        clean_wage = (
            _validate_hourly_wage(hourly_wage_dkk)
            if hourly_wage_dkk is not None
            else None
        )
        clean_competencies = (
            _validate_competencies(competencies)
            if competencies is not None
            else None
        )

        try:
            with self._uow_factory() as uow:
                existing = uow.employees.get_by_id(employee_id)
                if existing is None:
                    raise NotFoundError("Medarbejderen blev ikke fundet.")

                if (
                    clean_role is not None
                    and existing.is_active
                    and existing.role == "BUTIKSCHEF"
                    and clean_role != "BUTIKSCHEF"
                ):
                    active_managers = uow.employees.count_active_managers(for_update=True)
                    if active_managers <= 1:
                        raise ConflictError(
                            "Kan ikke fjerne rollen Butikschef fra den sidste aktive butikschef. "
                            "Udnævn eller opret en anden butikschef først.",
                            code="LAST_ACTIVE_MANAGER",
                        )

                if clean_email is not None and clean_email != existing.email.lower():
                    conflict = uow.employees.get_by_email(clean_email)
                    if conflict is not None and conflict.id != employee_id:
                        raise ConflictError(
                            "En anden medarbejder bruger allerede denne e-mailadresse.",
                            code="DUPLICATE_EMAIL",
                        )

                updated = uow.employees.update_employee(
                    employee_id,
                    full_name=clean_name,
                    email=clean_email,
                    role=clean_role,
                    contract_weekly_hours=clean_hours,
                    hourly_wage_dkk=clean_wage,
                )
                if updated is None:
                    raise NotFoundError("Medarbejderen blev ikke fundet.")

                if clean_competencies is not None:
                    uow.employees.replace_competencies(employee_id, clean_competencies)
                    updated = uow.employees.get_by_id(employee_id)
                    if updated is None:
                        raise NotFoundError("Medarbejderen blev ikke fundet.")

                return _to_employee_profile(updated)
        except (ConflictError, NotFoundError, ValidationError):
            raise
        except UniqueViolationError as exc:
            raise ConflictError(
                "En anden medarbejder bruger allerede denne e-mailadresse.",
                code="DUPLICATE_EMAIL",
            ) from exc
        except CheckViolationError as exc:
            raise ValidationError(
                "De indtastede medarbejderoplysninger overholder ikke kravene."
            ) from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def reset_password(self, employee_id: UUID) -> PasswordResetResult:
        """Issue a new one-time temporary password for an active employee (FR-001)."""
        temp_password = generate_temporary_password()
        password_hash = hash_password(temp_password)

        try:
            with self._uow_factory() as uow:
                existing = uow.employees.get_by_id(employee_id)
                if existing is None:
                    raise NotFoundError("Medarbejderen blev ikke fundet.")
                if not existing.is_active:
                    raise ConflictError(
                        "Kan ikke nulstille adgangskode for en deaktiveret medarbejderprofil.",
                        code="EMPLOYEE_DEACTIVATED",
                    )

                updated = uow.employees.set_password_hash(
                    employee_id,
                    password_hash,
                    must_change_password=True,
                )
                if updated is None:
                    raise NotFoundError("Medarbejderen blev ikke fundet.")

                return PasswordResetResult(
                    employee_id=updated.id,
                    temporary_password=temp_password,
                )
        except (ConflictError, NotFoundError):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def deactivate_employee(self, employee_id: UUID) -> EmployeeProfile:
        """Atomically deactivate an employee and immediately revoke active sessions & WebSockets.

        Blocks deactivating the last remaining active BUTIKSCHEF with 409 Conflict (FR-003).
        """
        try:
            with self._uow_factory() as uow:
                existing = uow.employees.get_by_id(employee_id)
                if existing is None:
                    raise NotFoundError("Medarbejderen blev ikke fundet.")

                if existing.is_active and existing.role == "BUTIKSCHEF":
                    active_managers = uow.employees.count_active_managers(for_update=True)
                    if active_managers <= 1:
                        raise ConflictError(
                            "Kan ikke deaktivere den sidste aktive butikschef. "
                            "Opret eller udnævn en anden butikschef først.",
                            code="LAST_ACTIVE_MANAGER",
                        )

                deactivated = uow.employees.deactivate_employee(employee_id)
                if deactivated is None:
                    raise NotFoundError("Medarbejderen blev ikke fundet.")
                profile = _to_employee_profile(deactivated)
        except (ConflictError, NotFoundError):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        # Post-commit: terminate live WebSocket connections immediately (SC-005 < 1s)
        if self._session_revoker is not None:
            self._session_revoker(employee_id)

        return profile

    def reactivate_employee(self, employee_id: UUID) -> EmployeeProfile:
        """Reactivate a deactivated employee profile so they can log in again (FR-003)."""
        try:
            with self._uow_factory() as uow:
                existing = uow.employees.get_by_id(employee_id)
                if existing is None:
                    raise NotFoundError("Medarbejderen blev ikke fundet.")
                if existing.is_active:
                    raise ConflictError(
                        "Medarbejderprofilen er allerede aktiv.",
                        code="EMPLOYEE_ALREADY_ACTIVE",
                    )
                if existing.email.lower().endswith(ARCHIVED_EMAIL_DOMAIN):
                    raise ConflictError(
                        "Profilens e-mailadresse er frigivet og arkiveret. "
                        "Opdatér profilen med en gyldig arbejds-e-mail under Redigér, "
                        "før du genaktiverer.",
                        code="EMPLOYEE_EMAIL_ARCHIVED",
                    )
                conflict = uow.employees.get_by_email(existing.email)
                if conflict is not None and conflict.id != employee_id:
                    raise ConflictError(
                        "E-mailadressen bruges allerede af en anden medarbejderprofil.",
                        code="DUPLICATE_EMAIL",
                    )

                reactivated = uow.employees.reactivate_employee(employee_id)
                if reactivated is None:
                    raise NotFoundError("Medarbejderen blev ikke fundet.")
                return _to_employee_profile(reactivated)
        except (ConflictError, NotFoundError):
            raise
        except UniqueViolationError as exc:
            raise ConflictError(
                "E-mailadressen bruges allerede af en anden medarbejderprofil.",
                code="DUPLICATE_EMAIL",
            ) from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def delete_or_archive_employee(self, employee_id: UUID) -> EmployeeDeleteResult:
        """Delete an unused deactivated profile, or archive & release its email (FR-003)."""
        try:
            with self._uow_factory() as uow:
                existing = uow.employees.get_by_id(employee_id)
                if existing is None:
                    raise NotFoundError("Medarbejderen blev ikke fundet.")
                if existing.is_active:
                    raise ConflictError(
                        "Deaktivér medarbejderen først, før profilen slettes "
                        "eller e-mailadressen frigives.",
                        code="EMPLOYEE_STILL_ACTIVE",
                    )

                if not uow.employees.has_historical_references(employee_id):
                    deleted = uow.employees.delete_employee(employee_id)
                    if not deleted:
                        raise NotFoundError("Medarbejderen blev ikke fundet.")
                    return EmployeeDeleteResult(
                        deleted_permanently=True,
                        email_released=True,
                        detail_da=(
                            "Medarbejderprofilen havde ingen historiske data og er slettet "
                            "permanent. E-mailadressen er nu frigivet til genbrug."
                        ),
                        employee=None,
                    )

                archived_email = (
                    existing.email
                    if existing.email.lower().endswith(ARCHIVED_EMAIL_DOMAIN)
                    else f"archived+{employee_id}{ARCHIVED_EMAIL_DOMAIN}"
                )
                archived = uow.employees.archive_and_release_email(
                    employee_id,
                    archived_email,
                )
                if archived is None:
                    raise NotFoundError("Medarbejderen blev ikke fundet.")
                return EmployeeDeleteResult(
                    deleted_permanently=False,
                    email_released=True,
                    detail_da=(
                        "Medarbejderen har historiske data (vagter, timer eller beskeder), "
                        "som bevares. E-mailadressen er frigivet til genbrug, og profilen "
                        "er arkiveret."
                    ),
                    employee=_to_employee_profile(archived),
                )
        except (ConflictError, NotFoundError):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc
