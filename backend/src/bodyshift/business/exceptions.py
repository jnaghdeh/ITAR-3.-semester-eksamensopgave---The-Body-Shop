"""Pure domain exceptions for BodyShift business layer (zero HTTP/DB dependencies)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


class BodyShiftError(Exception):
    """Base domain error carrying a machine-readable code and Danish user message."""

    default_code: str = "INTERNAL_ERROR"
    default_detail: str = "Der opstod en uventet fejl. Prøv igen om et øjeblik."

    def __init__(
        self,
        detail: str | None = None,
        *,
        code: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        self.code = code or self.default_code
        self.detail = detail or self.default_detail
        self.extra = extra
        super().__init__(self.detail)


class UnauthorizedError(BodyShiftError):
    """Raised when authentication fails or a session is missing, expired, or revoked (401)."""

    default_code = "UNAUTHORIZED"
    default_detail = "Du skal være logget ind med en aktiv konto for at fortsætte."


class PasswordChangeRequiredError(BodyShiftError):
    """Raised when an authenticated user still has must_change_password=True (403)."""

    default_code = "PASSWORD_CHANGE_REQUIRED"
    default_detail = (
        "Du skal skifte din midlertidige adgangskode, før du kan bruge BodyShift."
    )


class ForbiddenError(BodyShiftError):
    """Raised when an authenticated user lacks role or resource ownership (403)."""

    default_code = "FORBIDDEN_ROLE"
    default_detail = (
        "Du har ikke rettigheder til denne handling (kræver rollen Butikschef)."
    )


class NotFoundError(BodyShiftError):
    """Raised when a requested domain entity does not exist (404)."""

    default_code = "NOT_FOUND"
    default_detail = "Den ønskede ressource blev ikke fundet."


class ConflictError(BodyShiftError):
    """Raised on domain state conflicts such as duplicate emails or locked records (409)."""

    default_code = "CONFLICT"
    default_detail = "Handlingen kunne ikke gennemføres på grund af en konflikt."


def _format_compliance_detail(warnings: Sequence[Any]) -> str | None:
    """Build a concrete Danish summary listing the violated compliance rule(s)."""
    blocking_msgs: list[str] = []
    all_msgs: list[str] = []
    for item in warnings:
        msg = (
            item.get("message_da")
            if isinstance(item, dict)
            else getattr(item, "message_da", None)
        )
        if not isinstance(msg, str) or not msg.strip():
            continue
        cleaned = msg.strip()
        all_msgs.append(cleaned)
        severity = (
            item.get("severity")
            if isinstance(item, dict)
            else getattr(item, "severity", None)
        )
        if severity == "BLOCKING":
            blocking_msgs.append(cleaned)

    chosen = blocking_msgs or all_msgs
    if not chosen:
        return None
    if len(chosen) == 1:
        return f"Blokeret pga. regelbrud: {chosen[0]}"
    if len(chosen) <= 3:
        joined = " | ".join(chosen)
        return f"Blokeret pga. {len(chosen)} regelbrud: {joined}"
    head = " | ".join(chosen[:2])
    return (
        f"Blokeret pga. {len(chosen)} regelbrud: {head} "
        f"(+{len(chosen) - 2} flere – se detaljer)."
    )


class ComplianceViolationError(ConflictError):
    """Raised when one or more Danish labour-law or competency rules block an action (409)."""

    default_code = "COMPLIANCE_VIOLATION"
    default_detail = "Handlingen blev blokeret pga. regel- eller kompetencebrud."

    def __init__(
        self,
        warnings: Sequence[Any],
        detail: str | None = None,
        *,
        code: str | None = None,
    ) -> None:
        self.warnings = list(warnings)
        resolved_detail = detail or _format_compliance_detail(self.warnings)
        super().__init__(detail=resolved_detail, code=code)


class VacationShiftConflictError(ConflictError):
    """Raised when approving a vacation wish overlaps existing assigned shifts (409, FR-017)."""

    default_code = "VACATION_SHIFT_CONFLICT"
    default_detail = (
        "Ferieønsket overlapper eksisterende vagter. "
        "Bekræft for at fjerne tildelingen på disse vagter."
    )

    def __init__(
        self,
        conflicting_shifts: Sequence[Any],
        detail: str | None = None,
        *,
        code: str | None = None,
    ) -> None:
        self.conflicting_shifts = list(conflicting_shifts)
        super().__init__(detail=detail, code=code)


class ValidationError(BodyShiftError):
    """Raised when business input fails domain validation rules (422)."""

    default_code = "VALIDATION_ERROR"
    default_detail = "De indtastede oplysninger er ugyldige."


class DatabaseUnavailableError(BodyShiftError):
    """Raised when PostgreSQL cannot be reached or times out (503)."""

    default_code = "DATABASE_UNAVAILABLE"
    default_detail = (
        "Tjenesten kan midlertidigt ikke kontakte databasen. "
        "Dine ikke-gemte ændringer er bevaret – prøv igen om et øjeblik."
    )
