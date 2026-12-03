"""Payroll CSV export REST route (`/api/v1/payroll/export`, T114, US-19, FR-032).

Layer 1 (presentation) ONLY: delegates pre-export gating, `salary.dk` UTF-8 BOM CSV generation,
and immutable `payroll_exports` snapshot persistence to `PayrollService`.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query, Response

from bodyshift.business.models import AuthenticatedUser
from bodyshift.business.services.payroll_service import (
    PAYROLL_SOURCE_APPROVED,
    PayrollService,
)
from bodyshift.presentation.deps import get_payroll_service, require_manager
from bodyshift.presentation.schemas.common import ErrorResponse
from bodyshift.presentation.schemas.time_entries import PayrollExportBlockedError

router = APIRouter(prefix="/payroll", tags=["payroll"])


@router.get(
    "/export",
    summary=(
        "Generate salary.dk UTF-8 BOM CSV for pay period; hard-blocks if open clock-ins "
        "or unapproved deviations exist (Butikschef only, US-19, FR-032)"
    ),
    response_class=Response,
    responses={
        200: {
            "description": "UTF-8 BOM semicolon-delimited CSV file generated in < 3 seconds",
            "content": {"text/csv": {"schema": {"type": "string"}}},
        },
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (Butikschef only)"},
        409: {
            "model": PayrollExportBlockedError,
            "description": (
                "Export blocked because open clock-ins or AFVENTER_GODKENDELSE/AFVIST_RETUR "
                "entries remain in period"
            ),
        },
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def export_payroll_csv(
    period: str = Query(..., description="Pay period in YYYY-MM format, e.g. 2026-12"),
    source: Literal["approved_entries", "schedule_preview"] = Query(
        default=PAYROLL_SOURCE_APPROVED,
        description=(
            "Export source: 'approved_entries' (default, FR-032 locked payroll export) "
            "or 'schedule_preview' (non-locking prototype CSV preview across published shifts)"
        ),
    ),
    current_user: AuthenticatedUser = Depends(require_manager),
    service: PayrollService = Depends(get_payroll_service),
) -> Response:
    export = service.export_period_csv(current_user, period, source=source)
    return Response(
        content=export.csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{export.filename}"',
            "Cache-Control": "no-store, must-revalidate",
            "X-Payroll-SHA256": export.csv_sha256,
        },
    )
