"""FastAPI application bootstrap and composition root for BodyShift.

Composition root ONLY: this is the sole module permitted to wire Layer 1
(presentation), Layer 2 (business), and Layer 3 (data) together while exposing
a genuinely valid OpenAPI 3.0.3 contract per Constitution Principles III and IV.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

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
from bodyshift.business.services.session_service import SessionService
from bodyshift.business.services.sick_leave_service import SickLeaveService
from bodyshift.business.services.store_settings_service import StoreSettingsService
from bodyshift.business.services.swap_service import SwapService
from bodyshift.business.services.template_service import TemplateService
from bodyshift.business.services.time_tracking_service import TimeTrackingService
from bodyshift.config import DEFAULT_SESSION_COOKIE_NAME, Settings, load_settings
from bodyshift.data.db import apply_schema, check_database_health, close_pool, create_pool
from bodyshift.data.seed import seed_database
from bodyshift.data.uow import make_uow_factory
from bodyshift.data.webpush_gateway import send_vapid_web_push
from bodyshift.presentation.api.routes import announcements as announcements_routes
from bodyshift.presentation.api.routes import auth as auth_routes
from bodyshift.presentation.api.routes import calendar as calendar_routes
from bodyshift.presentation.api.routes import chat as chat_routes
from bodyshift.presentation.api.routes import employees as employees_routes
from bodyshift.presentation.api.routes import health as health_routes
from bodyshift.presentation.api.routes import notifications as notifications_routes
from bodyshift.presentation.api.routes import payroll as payroll_routes
from bodyshift.presentation.api.routes import planning_periods as planning_periods_routes
from bodyshift.presentation.api.routes import schedules as schedules_routes
from bodyshift.presentation.api.routes import shifts as shifts_routes
from bodyshift.presentation.api.routes import sick_reports as sick_reports_routes
from bodyshift.presentation.api.routes import store_settings as store_settings_routes
from bodyshift.presentation.api.routes import swaps as swaps_routes
from bodyshift.presentation.api.routes import templates as templates_routes
from bodyshift.presentation.api.routes import time_entries as time_entries_routes
from bodyshift.presentation.api.routes import unavailability as unavailability_routes
from bodyshift.presentation.errors import register_exception_handlers
from bodyshift.presentation.openapi import build_openapi_303_schema
from bodyshift.presentation.ws import router as ws_routes
from bodyshift.presentation.ws.manager import ConnectionManager

API_V1_PREFIX = "/api/v1"


def wire_application_services(
    app: FastAPI,
    *,
    settings: Settings,
    pool: Any,
    ws_manager: ConnectionManager,
) -> None:
    """Instantiate and attach all business services onto `app.state`."""
    uow_factory = make_uow_factory(pool)
    app.state.settings = settings
    app.state.pool = pool
    app.state.uow_factory = uow_factory
    app.state.ws_manager = ws_manager
    app.state.health_service = HealthService(lambda: check_database_health(pool))
    session_service = SessionService(uow_factory)
    app.state.session_service = session_service
    app.state.auth_service = AuthService(
        uow_factory,
        session_ttl_days=settings.session_ttl_days,
        session_service=session_service,
    )
    app.state.employee_service = EmployeeService(
        uow_factory,
        session_revoker=ws_manager.schedule_revoke_employee,
    )
    store_settings_service = StoreSettingsService(
        uow_factory,
        vapid_public_key=settings.vapid_public_key,
        vapid_private_key=settings.vapid_private_key,
        vapid_subject=settings.vapid_subject,
    )
    app.state.store_settings_service = store_settings_service
    notification_service = NotificationService(
        uow_factory,
        event_emitter=ws_manager.schedule_broadcast,
        vapid_credentials_provider=lambda: (
            *store_settings_service.ensure_vapid_keys(),
            store_settings_service.vapid_subject,
        ),
        web_push_sender=send_vapid_web_push,
        store_timezone=settings.store_timezone,
    )
    app.state.notification_service = notification_service
    app.state.planning_service = PlanningService(
        uow_factory,
        notification_service,
        store_timezone=settings.store_timezone,
    )
    schedule_service = ScheduleService(
        uow_factory,
        notification_service=notification_service,
        store_timezone=settings.store_timezone,
    )
    app.state.schedule_service = schedule_service
    app.state.auto_schedule_service = AutoScheduleService(
        uow_factory,
        schedule_service=schedule_service,
        store_timezone=settings.store_timezone,
    )
    app.state.template_service = TemplateService(
        uow_factory,
        schedule_service=schedule_service,
        store_timezone=settings.store_timezone,
    )
    swap_service = SwapService(
        uow_factory,
        notification_service=notification_service,
        store_timezone=settings.store_timezone,
    )
    app.state.swap_service = swap_service
    app.state.sick_leave_service = SickLeaveService(
        uow_factory,
        notification_service=notification_service,
        swap_service=swap_service,
        store_timezone=settings.store_timezone,
    )
    app.state.chat_service = ChatService(
        uow_factory,
        swap_service=swap_service,
        notification_service=notification_service,
        store_timezone=settings.store_timezone,
    )
    app.state.announcement_service = AnnouncementService(
        uow_factory,
        notification_service=notification_service,
    )
    app.state.time_tracking_service = TimeTrackingService(
        uow_factory,
        notification_service=notification_service,
        store_timezone=settings.store_timezone,
    )
    app.state.payroll_service = PayrollService(
        uow_factory,
        store_timezone=settings.store_timezone,
    )
    app.state.checklist_service = ChecklistService(uow_factory)


def create_app(
    settings: Settings | None = None,
    *,
    pool: Any | None = None,
    init_db: bool = True,
) -> FastAPI:
    """Create and configure a BodyShift FastAPI application instance."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        active_settings = settings or load_settings()
        ws_manager = ConnectionManager()
        ws_manager.bind_event_loop(asyncio.get_running_loop())

        owns_pool = pool is None
        active_pool = pool if pool is not None else create_pool(active_settings.database_url)
        try:
            if init_db:
                apply_schema(active_pool)
                seed_database(
                    active_pool,
                    seed_dev_password=active_settings.seed_dev_password,
                    store_timezone=active_settings.store_timezone,
                )

            wire_application_services(
                application,
                settings=active_settings,
                pool=active_pool,
                ws_manager=ws_manager,
            )

            if init_db:
                application.state.store_settings_service.ensure_vapid_keys()

            yield
        finally:
            await ws_manager.close_all()
            if owns_pool:
                close_pool(active_pool)

    application = FastAPI(
        title="BodyShift REST API",
        version="1.0.0",
        description=(
            "Versioned REST/JSON API (`/api/v1`) for BodyShift — internal shift scheduling, "
            "Danish labour-law & competency validation, shift swaps, contextual shift chat, "
            "and statutory time tracking for an independent The Body Shop store."
        ),
        lifespan=lifespan,
    )
    application.openapi_version = "3.0.3"

    cookie_name = (
        settings.session_cookie_name if settings is not None else DEFAULT_SESSION_COOKIE_NAME
    )

    def custom_openapi() -> dict[str, Any]:
        if application.openapi_schema is not None:
            return application.openapi_schema
        active_cookie = getattr(
            getattr(application.state, "settings", None),
            "session_cookie_name",
            cookie_name,
        )
        schema = build_openapi_303_schema(
            application,
            api_prefix=API_V1_PREFIX,
            cookie_name=active_cookie,
        )
        application.openapi_schema = schema
        return schema

    application.openapi = custom_openapi  # type: ignore[method-assign]

    register_exception_handlers(application)

    # REST /api/v1 routers
    application.include_router(health_routes.router, prefix=API_V1_PREFIX)
    application.include_router(auth_routes.router, prefix=API_V1_PREFIX)
    application.include_router(employees_routes.router, prefix=API_V1_PREFIX)
    application.include_router(store_settings_routes.router, prefix=API_V1_PREFIX)
    application.include_router(planning_periods_routes.router, prefix=API_V1_PREFIX)
    application.include_router(unavailability_routes.router, prefix=API_V1_PREFIX)
    application.include_router(schedules_routes.router, prefix=API_V1_PREFIX)
    application.include_router(shifts_routes.router, prefix=API_V1_PREFIX)
    application.include_router(shifts_routes.confirmations_router, prefix=API_V1_PREFIX)
    application.include_router(shifts_routes.shift_types_router, prefix=API_V1_PREFIX)
    application.include_router(swaps_routes.router, prefix=API_V1_PREFIX)
    application.include_router(sick_reports_routes.router, prefix=API_V1_PREFIX)
    application.include_router(chat_routes.router, prefix=API_V1_PREFIX)
    application.include_router(announcements_routes.router, prefix=API_V1_PREFIX)
    application.include_router(notifications_routes.router, prefix=API_V1_PREFIX)
    application.include_router(calendar_routes.router, prefix=API_V1_PREFIX)
    application.include_router(time_entries_routes.router, prefix=API_V1_PREFIX)
    application.include_router(payroll_routes.router, prefix=API_V1_PREFIX)
    application.include_router(templates_routes.router, prefix=API_V1_PREFIX)

    # Real-time WebSocket router (/ws)
    application.include_router(ws_routes.router)

    return application


app = create_app()
