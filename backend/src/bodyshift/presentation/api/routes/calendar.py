"""Private `.ics` calendar token & RFC 5545 subscription feed routes (T062, US-07, FR-015).

Layer 1 (presentation) ONLY:
- `GET /api/v1/calendar/token` — returns caller's personal `.ics` subscription & download URLs
- `POST /api/v1/calendar/token` — rotates caller's secret `.ics` token (revoking old link)
- `GET /api/v1/calendar/{calendar_token}.ics` — unauthenticated token-protected RFC 5545 feed
  (`Content-Type: text/calendar; charset=utf-8`, `Cache-Control: no-store, must-revalidate`)
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from bodyshift.business.models import AuthenticatedUser, CalendarTokenData
from bodyshift.business.services.schedule_service import ScheduleService
from bodyshift.presentation.deps import get_schedule_service, require_active_password
from bodyshift.presentation.schemas.calendar import CalendarTokenResponse
from bodyshift.presentation.schemas.common import ErrorResponse

router = APIRouter(prefix="/calendar", tags=["calendar"])


def _resolve_public_origin(request: Request) -> str:
    """Resolve client-visible origin respecting Nginx `X-Forwarded-Proto` & `Host` headers."""
    forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
    scheme = forwarded_proto or request.url.scheme or "http"
    forwarded_host = request.headers.get("x-forwarded-host", "").split(",")[0].strip()
    host = forwarded_host or request.headers.get("host") or request.url.netloc
    return f"{scheme}://{host}" if host else ""


def _to_token_response(request: Request, data: CalendarTokenData) -> CalendarTokenResponse:
    origin = _resolve_public_origin(request)
    return CalendarTokenResponse(
        calendar_token=data.calendar_token,
        subscription_url=f"{origin}{data.subscription_path}",
        download_url=f"{origin}{data.download_path}",
    )


@router.get(
    "/token",
    response_model=CalendarTokenResponse,
    summary="Return caller's personal .ics subscription URL and download link (US-07)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def get_calendar_token(
    request: Request,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: ScheduleService = Depends(get_schedule_service),
) -> CalendarTokenResponse:
    token_data = service.get_or_init_calendar_token(current_user)
    return _to_token_response(request, token_data)


@router.post(
    "/token",
    response_model=CalendarTokenResponse,
    summary="Rotate caller's secret .ics calendar token (invalidates prior URL immediately, US-07)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def rotate_calendar_token(
    request: Request,
    current_user: AuthenticatedUser = Depends(require_active_password),
    service: ScheduleService = Depends(get_schedule_service),
) -> CalendarTokenResponse:
    token_data = service.rotate_calendar_token(current_user)
    return _to_token_response(request, token_data)


@router.get(
    "/{calendar_token}.ics",
    summary=(
        "Unauthenticated token-protected RFC 5545 iCalendar subscription feed "
        "for Apple/Google Calendar (US-07)"
    ),
    openapi_extra={"security": []},
    response_class=Response,
    responses={
        200: {
            "description": (
                "RFC 5545 VCALENDAR stream including active shifts and "
                "30-day STATUS:CANCELLED tombstones"
            ),
            "content": {"text/calendar": {"schema": {"type": "string"}}},
        },
        404: {"model": ErrorResponse, "description": "Calendar token invalid or revoked"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def get_calendar_ics_feed(
    calendar_token: str,
    service: ScheduleService = Depends(get_schedule_service),
) -> Response:
    ics_payload = service.render_ics_feed_by_token(calendar_token)
    return Response(
        content=ics_payload,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Cache-Control": "no-store, must-revalidate",
        },
    )
