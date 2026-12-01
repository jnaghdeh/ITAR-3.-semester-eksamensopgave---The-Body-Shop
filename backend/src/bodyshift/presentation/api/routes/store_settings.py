"""Store configuration REST routes (`GET`/`PUT /api/v1/store-settings`).

Layer 1 (presentation) ONLY: delegates validation and persistence to StoreSettingsService.
"""

from __future__ import annotations

import re
from datetime import time
from decimal import Decimal

from fastapi import APIRouter, Depends

from bodyshift.business.exceptions import ValidationError
from bodyshift.business.models import (
    AuthenticatedUser,
    StoreSettingsSnapshot,
)
from bodyshift.business.models import (
    StoreOpeningHour as DomainOpeningHour,
)
from bodyshift.business.services.store_settings_service import (
    _UNSET,
    StoreSettingsService,
)
from bodyshift.presentation.deps import (
    get_store_settings_service,
    require_active_password,
    require_manager,
)
from bodyshift.presentation.schemas.common import ErrorResponse
from bodyshift.presentation.schemas.store_settings import (
    ShiftTypeRead,
    StoreOpeningHour,
    StoreSettingsRead,
    StoreSettingsUpdate,
)

router = APIRouter(prefix="/store-settings", tags=["store-settings"])

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?$")


def _parse_hhmm(raw: str, *, field_label: str) -> time:
    match = _TIME_RE.match(raw.strip())
    if not match:
        raise ValidationError(
            f"Ugyldigt klokkeslæt for {field_label}: '{raw}'. Brug formatet TT:MM (f.eks. 10:00)."
        )
    hour = int(match.group(1))
    minute = int(match.group(2))
    second = int(match.group(3)) if match.group(3) is not None else 0
    return time(hour=hour, minute=minute, second=second)


def _to_settings_read(snapshot: StoreSettingsSnapshot) -> StoreSettingsRead:
    return StoreSettingsRead(
        store_name=snapshot.store_name,
        timezone=snapshot.timezone,
        supplement_evening_dkk=float(snapshot.supplement_evening_dkk),
        supplement_saturday_dkk=float(snapshot.supplement_saturday_dkk),
        supplement_sunday_holiday_dkk=float(snapshot.supplement_sunday_holiday_dkk),
        weekly_wage_budget_dkk=(
            float(snapshot.weekly_wage_budget_dkk)
            if snapshot.weekly_wage_budget_dkk is not None
            else None
        ),
        opening_hours=[
            StoreOpeningHour(
                weekday=item.weekday,
                is_open=item.is_open,
                opens_at=item.opens_at.strftime("%H:%M"),
                closes_at=item.closes_at.strftime("%H:%M"),
                closed_on_public_holidays=item.closed_on_public_holidays,
            )
            for item in snapshot.opening_hours
        ],
        shift_types=[
            ShiftTypeRead(
                id=st.id,
                code=st.code,
                name_da=st.name_da,
                color_hex=st.color_hex,
                sort_order=st.sort_order,
            )
            for st in snapshot.shift_types
        ],
    )


@router.get(
    "",
    response_model=StoreSettingsRead,
    summary="Read store opening hours, shift types, and supplement settings",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Password change required"},
    },
)
def get_store_settings(
    _current_user: AuthenticatedUser = Depends(require_active_password),
    service: StoreSettingsService = Depends(get_store_settings_service),
) -> StoreSettingsRead:
    snapshot = service.get_store_settings()
    return _to_settings_read(snapshot)


@router.put(
    "",
    response_model=StoreSettingsRead,
    summary="Update opening hours, supplement rates, or wage budget (Butikschef only)",
    responses={
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "Forbidden (requires Butikschef)"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
def update_store_settings(
    payload: StoreSettingsUpdate,
    _manager: AuthenticatedUser = Depends(require_manager),
    service: StoreSettingsService = Depends(get_store_settings_service),
) -> StoreSettingsRead:
    opening_hours: list[DomainOpeningHour] | None = None
    if payload.opening_hours is not None:
        opening_hours = [
            DomainOpeningHour(
                weekday=item.weekday,
                is_open=item.is_open,
                opens_at=_parse_hhmm(item.opens_at, field_label="åbningstid"),
                closes_at=_parse_hhmm(item.closes_at, field_label="lukketid"),
                closed_on_public_holidays=item.closed_on_public_holidays,
            )
            for item in payload.opening_hours
        ]

    weekly_budget = (
        (
            Decimal(str(payload.weekly_wage_budget_dkk))
            if payload.weekly_wage_budget_dkk is not None
            else None
        )
        if "weekly_wage_budget_dkk" in payload.model_fields_set
        else _UNSET
    )

    snapshot = service.update_store_settings(
        store_name=payload.store_name,
        supplement_evening_dkk=(
            Decimal(str(payload.supplement_evening_dkk))
            if payload.supplement_evening_dkk is not None
            else None
        ),
        supplement_saturday_dkk=(
            Decimal(str(payload.supplement_saturday_dkk))
            if payload.supplement_saturday_dkk is not None
            else None
        ),
        supplement_sunday_holiday_dkk=(
            Decimal(str(payload.supplement_sunday_holiday_dkk))
            if payload.supplement_sunday_holiday_dkk is not None
            else None
        ),
        weekly_wage_budget_dkk=weekly_budget,
        opening_hours=opening_hours,
    )
    return _to_settings_read(snapshot)
