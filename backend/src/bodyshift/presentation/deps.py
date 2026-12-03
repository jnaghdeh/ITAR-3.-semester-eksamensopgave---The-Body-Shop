"""FastAPI dependencies for service injection and two-stage RBAC enforcement.

Layer 1 (presentation) ONLY: strictly depends on bodyshift.business and never imports
bodyshift.data directly.

Two-stage RBAC separation (Constitution Principle VII, R-05):
1. `get_current_user`        -> 401 Unauthorized (missing/invalid/expired/deactivated session)
2. `require_active_password` -> 403 PASSWORD_CHANGE_REQUIRED (temp password not yet changed)
3. `require_manager`         -> 403 FORBIDDEN_ROLE (authenticated user is not BUTIKSCHEF)
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from fastapi import Depends, Request

from bodyshift.business.exceptions import (
    ForbiddenError,
    PasswordChangeRequiredError,
)
from bodyshift.business.models import AuthenticatedUser
from bodyshift.business.services.announcement_service import AnnouncementService
from bodyshift.business.services.auth_service import AuthService
from bodyshift.business.services.auto_schedule_service import AutoScheduleService
from bodyshift.business.services.chat_service import ChatService
from bodyshift.business.services.checklist_service import ChecklistService
from bodyshift.business.services.employee_service import EmployeeService
from bodyshift.business.services.health_service import HealthService
from bodyshift.business.services.notification_service import NotificationService
from bodyshift.business.services.payroll_service import PayrollService
from bodyshift.business.services.planning_service import PlanningService
from bodyshift.business.services.schedule_service import ScheduleService
from bodyshift.business.services.sick_leave_service import SickLeaveService
from bodyshift.business.services.store_settings_service import StoreSettingsService
from bodyshift.business.services.swap_service import SwapService
from bodyshift.business.services.template_service import TemplateService
from bodyshift.business.services.time_tracking_service import TimeTrackingService
from bodyshift.config import DEFAULT_SESSION_COOKIE_NAME, Settings
from bodyshift.presentation.schemas.common import RoleEnum

if TYPE_CHECKING:
    from bodyshift.presentation.ws.manager import ConnectionManager


class SessionValidator(Protocol):
    """Structural contract satisfied by SessionService (and AuthService in T029)."""

    def validate_session(self, raw_token: str | None) -> AuthenticatedUser: ...


def get_app_settings(request: Request) -> Settings:
    """Return runtime Settings stored on FastAPI app.state."""
    return request.app.state.settings  # type: ignore[no-any-return]


def get_health_service(request: Request) -> HealthService:
    """Return HealthService wired in the composition root."""
    return request.app.state.health_service  # type: ignore[no-any-return]


def get_auth_service(request: Request) -> AuthService:
    """Return AuthService wired in the composition root."""
    return request.app.state.auth_service  # type: ignore[no-any-return]


def get_employee_service(request: Request) -> EmployeeService:
    """Return EmployeeService wired in the composition root."""
    return request.app.state.employee_service  # type: ignore[no-any-return]


def get_store_settings_service(request: Request) -> StoreSettingsService:
    """Return StoreSettingsService wired in the composition root."""
    return request.app.state.store_settings_service  # type: ignore[no-any-return]


def get_notification_service(request: Request) -> NotificationService:
    """Return NotificationService wired in the composition root."""
    return request.app.state.notification_service  # type: ignore[no-any-return]


def get_planning_service(request: Request) -> PlanningService:
    """Return PlanningService wired in the composition root."""
    return request.app.state.planning_service  # type: ignore[no-any-return]


def get_schedule_service(request: Request) -> ScheduleService:
    """Return ScheduleService wired in the composition root."""
    return request.app.state.schedule_service  # type: ignore[no-any-return]


def get_auto_schedule_service(request: Request) -> AutoScheduleService:
    """Return AutoScheduleService wired in the composition root."""
    return request.app.state.auto_schedule_service  # type: ignore[no-any-return]


def get_swap_service(request: Request) -> SwapService:
    """Return SwapService wired in the composition root."""
    return request.app.state.swap_service  # type: ignore[no-any-return]


def get_sick_leave_service(request: Request) -> SickLeaveService:
    """Return SickLeaveService wired in the composition root."""
    return request.app.state.sick_leave_service  # type: ignore[no-any-return]


def get_chat_service(request: Request) -> ChatService:
    """Return ChatService wired in the composition root."""
    return request.app.state.chat_service  # type: ignore[no-any-return]


def get_announcement_service(request: Request) -> AnnouncementService:
    """Return AnnouncementService wired in the composition root."""
    return request.app.state.announcement_service  # type: ignore[no-any-return]


def get_time_tracking_service(request: Request) -> TimeTrackingService:
    """Return TimeTrackingService wired in the composition root."""
    return request.app.state.time_tracking_service  # type: ignore[no-any-return]


def get_payroll_service(request: Request) -> PayrollService:
    """Return PayrollService wired in the composition root."""
    return request.app.state.payroll_service  # type: ignore[no-any-return]


def get_template_service(request: Request) -> TemplateService:
    """Return TemplateService wired in the composition root."""
    return request.app.state.template_service  # type: ignore[no-any-return]


def get_checklist_service(request: Request) -> ChecklistService:
    """Return ChecklistService wired in the composition root."""
    return request.app.state.checklist_service  # type: ignore[no-any-return]


def get_session_validator(request: Request) -> SessionValidator:
    """Return the active session validator (AuthService once wired, else SessionService)."""
    auth_service = getattr(request.app.state, "auth_service", None)
    if auth_service is not None:
        return auth_service  # type: ignore[no-any-return]
    return request.app.state.session_service  # type: ignore[no-any-return]


def get_ws_manager(request: Request) -> ConnectionManager:
    """Return the in-memory WebSocket ConnectionManager."""
    return request.app.state.ws_manager  # type: ignore[no-any-return]


def get_current_user(
    request: Request,
    session_validator: SessionValidator = Depends(get_session_validator),
) -> AuthenticatedUser:
    """Stage 1 auth guard: resolves an active employee from the HttpOnly session cookie.

    Raises `UnauthorizedError` (401) if the cookie is missing, invalid, expired, or
    belongs to a deactivated employee. Allows `must_change_password=True` so first-login
    auth endpoints (`/auth/me`, `/auth/change-password`, `/auth/logout`) remain reachable.
    """
    settings = getattr(request.app.state, "settings", None)
    cookie_name = getattr(settings, "session_cookie_name", DEFAULT_SESSION_COOKIE_NAME)
    raw_token = request.cookies.get(cookie_name)
    return session_validator.validate_session(raw_token)


def require_active_password(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> AuthenticatedUser:
    """Stage 2a guard: blocks store access with 403 PASSWORD_CHANGE_REQUIRED until changed."""
    if current_user.must_change_password:
        raise PasswordChangeRequiredError()
    return current_user


def require_manager(
    current_user: AuthenticatedUser = Depends(require_active_password),
) -> AuthenticatedUser:
    """Stage 2b RBAC guard: requires role BUTIKSCHEF or raises 403 FORBIDDEN_ROLE."""
    if current_user.role != RoleEnum.BUTIKSCHEF:
        raise ForbiddenError()
    return current_user
