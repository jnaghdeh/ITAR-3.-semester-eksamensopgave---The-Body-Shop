"""Danish domain-exception to HTTP JSON mappers for FastAPI.

Layer 1 (presentation) ONLY: translates pure bodyshift.business.exceptions into
HTTP status codes (401, 403, 404, 409, 422, 500, 503) matching contracts/openapi.yaml
without exposing internal stack traces, SQL errors, or sensitive fields.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, is_dataclass
from datetime import date
from typing import Any
from uuid import UUID

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from bodyshift.business.exceptions import (
    BodyShiftError,
    ComplianceViolationError,
    ConflictError,
    DatabaseUnavailableError,
    ForbiddenError,
    NotFoundError,
    PasswordChangeRequiredError,
    UnauthorizedError,
    VacationShiftConflictError,
    ValidationError,
)
from bodyshift.config import DEFAULT_SESSION_COOKIE_NAME
from bodyshift.presentation.schemas.common import ComplianceWarning, ErrorResponse

logger = logging.getLogger(__name__)


def _serialize_warning(item: Any) -> dict[str, Any]:
    if isinstance(item, ComplianceWarning):
        return item.model_dump(mode="json")
    if is_dataclass(item) and not isinstance(item, type):
        raw = asdict(item)
    elif isinstance(item, dict):
        raw = dict(item)
    else:
        raw = {
            "rule_code": getattr(item, "rule_code", "SHIFT_CONFLICT"),
            "severity": getattr(item, "severity", "BLOCKING"),
            "employee_id": getattr(item, "employee_id", None),
            "local_date": getattr(item, "local_date", None),
            "message_da": getattr(item, "message_da", str(item)),
            "can_override": bool(getattr(item, "can_override", False)),
        }

    # Normalize UUID and date objects to JSON-safe strings
    if isinstance(raw.get("employee_id"), UUID):
        raw["employee_id"] = str(raw["employee_id"])
    if isinstance(raw.get("local_date"), date):
        raw["local_date"] = raw["local_date"].isoformat()
    return raw


def _error_response(
    status_code: int,
    *,
    code: str,
    detail: str,
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    payload: dict[str, Any] = ErrorResponse(code=code, detail=detail).model_dump()
    if extra:
        payload.update(extra)
    return JSONResponse(status_code=status_code, content=payload)


async def handle_unauthorized(request: Request, exc: UnauthorizedError) -> JSONResponse:
    response = _error_response(
        status.HTTP_401_UNAUTHORIZED,
        code=exc.code,
        detail=exc.detail,
    )
    settings = getattr(request.app.state, "settings", None)
    cookie_name = getattr(settings, "session_cookie_name", DEFAULT_SESSION_COOKIE_NAME)
    cookie_secure = bool(getattr(settings, "session_cookie_secure", False))
    if request.cookies.get(cookie_name) and exc.code != "INVALID_CREDENTIALS":
        response.delete_cookie(
            key=cookie_name,
            path="/",
            httponly=True,
            samesite="lax",
            secure=cookie_secure,
        )
    return response


async def handle_password_change_required(
    _request: Request,
    exc: PasswordChangeRequiredError,
) -> JSONResponse:
    return _error_response(
        status.HTTP_403_FORBIDDEN,
        code=exc.code,
        detail=exc.detail,
    )


async def handle_forbidden(_request: Request, exc: ForbiddenError) -> JSONResponse:
    return _error_response(
        status.HTTP_403_FORBIDDEN,
        code=exc.code,
        detail=exc.detail,
    )


async def handle_not_found(_request: Request, exc: NotFoundError) -> JSONResponse:
    return _error_response(
        status.HTTP_404_NOT_FOUND,
        code=exc.code,
        detail=exc.detail,
    )


async def handle_compliance_violation(
    _request: Request,
    exc: ComplianceViolationError,
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "code": exc.code,
            "detail": exc.detail,
            "warnings": [_serialize_warning(w) for w in exc.warnings],
        },
    )


async def handle_vacation_shift_conflict(
    _request: Request,
    exc: VacationShiftConflictError,
) -> JSONResponse:
    from bodyshift.presentation.api.routes.schedules import to_shift_dto

    serialized_shifts = [
        to_shift_dto(shift).model_dump(mode="json")
        for shift in exc.conflicting_shifts
    ]
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "code": exc.code,
            "detail": exc.detail,
            "conflicting_shifts": serialized_shifts,
        },
    )


async def handle_conflict(_request: Request, exc: ConflictError) -> JSONResponse:
    return _error_response(
        status.HTTP_409_CONFLICT,
        code=exc.code,
        detail=exc.detail,
        extra=exc.extra,
    )


async def handle_validation_error(_request: Request, exc: ValidationError) -> JSONResponse:
    return _error_response(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        code=exc.code,
        detail=exc.detail,
        extra=exc.extra,
    )


async def handle_request_validation_error(
    _request: Request,
    _exc: RequestValidationError,
) -> JSONResponse:
    """Return a clean Danish ErrorResponse without leaking Pydantic internals or input values."""
    return _error_response(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        code="VALIDATION_ERROR",
        detail=(
            "De indtastede oplysninger er ugyldige. "
            "Kontrollér venligst felterne og prøv igen."
        ),
    )


async def handle_database_unavailable(
    _request: Request,
    exc: DatabaseUnavailableError,
) -> JSONResponse:
    return _error_response(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        code=exc.code,
        detail=exc.detail,
    )


async def handle_bodyshift_fallback(_request: Request, exc: BodyShiftError) -> JSONResponse:
    logger.error("Unhandled BodyShiftError (%s)", exc.code, exc_info=exc)
    return _error_response(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        code="INTERNAL_ERROR",
        detail="Der opstod en uventet fejl. Prøv igen om et øjeblik.",
    )


async def handle_unexpected_exception(request: Request, exc: Exception) -> JSONResponse:
    """Safe catch-all 500 handler: logs server-side and returns a generic Danish ErrorResponse."""
    logger.exception(
        "Unhandled exception on %s %s",
        request.method,
        request.url.path,
        exc_info=exc,
    )
    return _error_response(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        code="INTERNAL_ERROR",
        detail="Der opstod en uventet fejl. Prøv igen om et øjeblik.",
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register all domain, validation, and safe fallback exception handlers."""
    app.add_exception_handler(UnauthorizedError, handle_unauthorized)  # type: ignore[arg-type]
    app.add_exception_handler(
        PasswordChangeRequiredError,
        handle_password_change_required,  # type: ignore[arg-type]
    )
    app.add_exception_handler(ForbiddenError, handle_forbidden)  # type: ignore[arg-type]
    app.add_exception_handler(NotFoundError, handle_not_found)  # type: ignore[arg-type]
    app.add_exception_handler(
        ComplianceViolationError,
        handle_compliance_violation,  # type: ignore[arg-type]
    )
    app.add_exception_handler(
        VacationShiftConflictError,
        handle_vacation_shift_conflict,  # type: ignore[arg-type]
    )
    app.add_exception_handler(ConflictError, handle_conflict)  # type: ignore[arg-type]
    app.add_exception_handler(ValidationError, handle_validation_error)  # type: ignore[arg-type]
    app.add_exception_handler(
        RequestValidationError,
        handle_request_validation_error,  # type: ignore[arg-type]
    )
    app.add_exception_handler(
        DatabaseUnavailableError,
        handle_database_unavailable,  # type: ignore[arg-type]
    )
    app.add_exception_handler(BodyShiftError, handle_bodyshift_fallback)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, handle_unexpected_exception)
