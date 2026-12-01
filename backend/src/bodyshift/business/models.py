"""Pure-Python domain models exposed by the business layer.

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Presentation imports these types rather than importing bodyshift.data directly,
preserving strict downward 3-layer boundaries (presentation -> business -> data).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID


@dataclass(frozen=True, slots=True)
class HealthStatus:
    """Result of a backend + PostgreSQL connectivity health probe."""

    status: str
    database: str


@dataclass(frozen=True, slots=True)
class AuthenticatedUser:
    """Authenticated active employee context resolved from a server-side session."""

    id: UUID
    full_name: str
    email: str
    role: str
    contract_weekly_hours: Decimal
    hourly_wage_dkk: Decimal
    is_active: bool
    must_change_password: bool
    calendar_token: str | None
    deactivated_at: datetime | None
    created_at: datetime
    updated_at: datetime
    competencies: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class StoreOpeningHour:
    """Opening-hour configuration for a single ISO weekday (0=Mon .. 6=Sun)."""

    weekday: int
    is_open: bool
    opens_at: time
    closes_at: time
    closed_on_public_holidays: bool


@dataclass(frozen=True, slots=True)
class ShiftType:
    """Configured colour-coded shift type (e.g., Åbnevagt, Lukkevagt)."""

    id: UUID
    code: str
    name_da: str
    color_hex: str
    sort_order: int


@dataclass(frozen=True, slots=True)
class StoreSettingsSnapshot:
    """Complete store configuration snapshot returned by StoreSettingsService."""

    store_name: str
    timezone: str
    supplement_evening_dkk: Decimal
    supplement_saturday_dkk: Decimal
    supplement_sunday_holiday_dkk: Decimal
    weekly_wage_budget_dkk: Decimal | None
    opening_hours: tuple[StoreOpeningHour, ...]
    shift_types: tuple[ShiftType, ...]


@dataclass(frozen=True, slots=True)
class NotificationInput:
    """Business-layer input for creating a persistent in-app notification."""

    recipient_id: UUID
    category: str
    title_da: str
    body_da: str
    link_path: str | None = None


@dataclass(frozen=True, slots=True)
class NotificationItem:
    """Persisted in-app notification returned by NotificationService."""

    id: UUID
    recipient_id: UUID
    category: str
    title_da: str
    body_da: str
    link_path: str | None
    is_read: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class NotificationPreferences:
    """Per-employee quiet-mode and Web Push preferences."""

    employee_id: UUID
    mute_group_chat: bool
    quiet_on_days_off: bool
    receive_critical_shift_alerts: bool
    web_push_enabled: bool
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ComplianceWarningData:
    """Domain representation of a Danish labour-law or competency rule warning."""

    rule_code: str
    severity: str
    message_da: str
    can_override: bool
    employee_id: UUID | None = None
    local_date: date | None = None
