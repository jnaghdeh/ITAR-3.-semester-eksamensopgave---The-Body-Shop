"""Pydantic v2 DTOs for /api/v1/store-settings matching contracts/openapi.yaml."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_SUPPLEMENT_DKK = 999999.99
MAX_WEEKLY_WAGE_BUDGET_DKK = 99999999.99


class StoreOpeningHour(BaseModel):
    """Opening-hour configuration for one weekday (0=Mon .. 6=Sun)."""

    model_config = ConfigDict(extra="forbid")

    weekday: int = Field(ge=0, le=6)
    is_open: bool
    opens_at: str = Field(examples=["10:00"])
    closes_at: str = Field(examples=["19:00"])
    closed_on_public_holidays: bool


class ShiftTypeRead(BaseModel):
    """Configured colour-coded shift type."""

    id: UUID
    code: str = Field(examples=["AABNEVAGT"])
    name_da: str = Field(examples=["Åbnevagt"])
    color_hex: str = Field(examples=["#1B5E20"])
    sort_order: int


class StoreSettingsRead(BaseModel):
    """Store opening hours, shift types, supplement rates, and wage budget."""

    store_name: str
    timezone: str = Field(examples=["Europe/Copenhagen"])
    supplement_evening_dkk: float = Field(examples=[29.0])
    supplement_saturday_dkk: float = Field(examples=[52.0])
    supplement_sunday_holiday_dkk: float = Field(examples=[58.0])
    weekly_wage_budget_dkk: float | None = None
    opening_hours: list[StoreOpeningHour]
    shift_types: list[ShiftTypeRead]


class StoreSettingsUpdate(BaseModel):
    """Partial update payload for PUT /api/v1/store-settings (Butikschef only)."""

    model_config = ConfigDict(extra="forbid")

    store_name: str | None = Field(
        default=None,
        min_length=2,
        json_schema_extra={"x-non-nullable": True},
    )
    supplement_evening_dkk: float | None = Field(
        default=None,
        ge=0,
        le=MAX_SUPPLEMENT_DKK,
        allow_inf_nan=False,
        json_schema_extra={"x-non-nullable": True},
    )
    supplement_saturday_dkk: float | None = Field(
        default=None,
        ge=0,
        le=MAX_SUPPLEMENT_DKK,
        allow_inf_nan=False,
        json_schema_extra={"x-non-nullable": True},
    )
    supplement_sunday_holiday_dkk: float | None = Field(
        default=None,
        ge=0,
        le=MAX_SUPPLEMENT_DKK,
        allow_inf_nan=False,
        json_schema_extra={"x-non-nullable": True},
    )
    weekly_wage_budget_dkk: float | None = Field(
        default=None,
        ge=0,
        le=MAX_WEEKLY_WAGE_BUDGET_DKK,
        allow_inf_nan=False,
    )
    opening_hours: list[StoreOpeningHour] | None = Field(
        default=None,
        json_schema_extra={"x-non-nullable": True},
    )

    @model_validator(mode="after")
    def _reject_explicit_null_on_non_nullable_fields(self) -> StoreSettingsUpdate:
        """Reject explicit `null` for non-nullable fields while allowing budget clearing."""
        non_nullable = (
            "store_name",
            "supplement_evening_dkk",
            "supplement_saturday_dkk",
            "supplement_sunday_holiday_dkk",
            "opening_hours",
        )
        for field_name in non_nullable:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"Feltet '{field_name}' må ikke være null.")
        return self
