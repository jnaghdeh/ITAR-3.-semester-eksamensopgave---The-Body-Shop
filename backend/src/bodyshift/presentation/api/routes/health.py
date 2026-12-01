"""Health-check REST route (`GET /api/v1/health`).

Layer 1 (presentation) ONLY: delegates to HealthService instead of calling data/db.py.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from bodyshift.business.services.health_service import HealthService
from bodyshift.presentation.deps import get_health_service
from bodyshift.presentation.schemas.common import ErrorResponse, HealthResponse

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Liveness and PostgreSQL connectivity check",
    openapi_extra={"security": []},
    responses={
        503: {
            "model": ErrorResponse,
            "description": "PostgreSQL or backend dependency temporarily unreachable.",
        }
    },
)
def get_health(
    health_service: HealthService = Depends(get_health_service),
) -> HealthResponse:
    result = health_service.check_health()
    return HealthResponse(status=result.status, database=result.database)
