"""Authentication & session lifecycle REST routes (`/api/v1/auth/*`, T030, US-02).

Layer 1 (presentation) ONLY: delegates credential verification, password changes, and
PostgreSQL session persistence to AuthService while managing the HttpOnly session cookie.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status

from bodyshift.business.models import AuthenticatedUser
from bodyshift.business.services.auth_service import AuthService
from bodyshift.config import Settings
from bodyshift.presentation.deps import (
    get_app_settings,
    get_auth_service,
    get_current_user,
)
from bodyshift.presentation.schemas.auth import (
    ChangePasswordRequest,
    CurrentUserResponse,
    LoginRequest,
)
from bodyshift.presentation.schemas.common import CompetencyEnum, ErrorResponse, RoleEnum

router = APIRouter(prefix="/auth", tags=["auth"])


def _to_current_user_dto(user: AuthenticatedUser) -> CurrentUserResponse:
    return CurrentUserResponse(
        id=user.id,
        full_name=user.full_name,
        role=RoleEnum(user.role),
        competencies=[CompetencyEnum(comp) for comp in user.competencies],
        is_active=user.is_active,
        email=user.email,
        contract_weekly_hours=float(user.contract_weekly_hours),
        hourly_wage_dkk=float(user.hourly_wage_dkk),
        must_change_password=user.must_change_password,
        deactivated_at=user.deactivated_at,
        created_at=user.created_at,
    )


@router.post(
    "/login",
    response_model=CurrentUserResponse,
    summary="Sign in with work email and password; sets HttpOnly session cookie (US-02)",
    openapi_extra={"security": []},
    responses={
        401: {"model": ErrorResponse, "description": "Invalid credentials or deactivated account"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_app_settings),
    auth_service: AuthService = Depends(get_auth_service),
) -> CurrentUserResponse:
    result = auth_service.authenticate(
        email=payload.email,
        password=payload.password,
        user_agent=request.headers.get("user-agent"),
    )
    response.set_cookie(
        key=settings.session_cookie_name,
        value=result.session_token,
        max_age=settings.session_ttl_days * 24 * 60 * 60,
        expires=result.expires_at,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.session_cookie_secure,
    )
    return _to_current_user_dto(result.user)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete current server-side session and clear cookie",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
    },
)
def logout(
    request: Request,
    _current_user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    auth_service: AuthService = Depends(get_auth_service),
) -> Response:
    raw_token = request.cookies.get(settings.session_cookie_name)
    auth_service.logout(raw_token)
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    resp.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.session_cookie_secure,
    )
    return resp


@router.get(
    "/me",
    response_model=CurrentUserResponse,
    summary="Return authenticated user's own profile (including own contract & wage)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
    },
)
def get_me(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> CurrentUserResponse:
    return _to_current_user_dto(current_user)


@router.post(
    "/change-password",
    response_model=CurrentUserResponse,
    summary=(
        "Set new personal password "
        "(mandatory on first login after temporary password, FR-002)"
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized or invalid current password"},
        422: {
            "model": ErrorResponse,
            "description": (
                "New password does not meet complexity rules "
                "(min 8 non-whitespace characters and distinct from current password, FR-002)"
            ),
        },
    },
)
def change_password(
    payload: ChangePasswordRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    auth_service: AuthService = Depends(get_auth_service),
) -> CurrentUserResponse:
    updated = auth_service.change_password(
        employee_id=current_user.id,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
    return _to_current_user_dto(updated)
