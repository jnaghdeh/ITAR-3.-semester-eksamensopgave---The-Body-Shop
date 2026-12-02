"""Plain-Python persistence dataclasses for BodyShift data layer.

Zero upward imports (no business/presentation imports) and zero framework/DB driver imports.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class StoreSettingsRecord:
    id: int
    store_name: str
    timezone: str
    supplement_evening_dkk: Decimal
    supplement_saturday_dkk: Decimal
    supplement_sunday_holiday_dkk: Decimal
    weekly_wage_budget_dkk: Decimal | None
    vapid_public_key: str | None
    vapid_private_key: str | None
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class StoreOpeningHourRecord:
    weekday: int
    is_open: bool
    opens_at: time
    closes_at: time
    closed_on_public_holidays: bool


@dataclass(frozen=True, slots=True)
class ShiftTypeRecord:
    id: UUID
    code: str
    name_da: str
    color_hex: str
    sort_order: int


@dataclass(frozen=True, slots=True)
class EmployeeRecord:
    """Persistence record for employees (GDPR: intentionally omits private phone number)."""

    id: UUID
    full_name: str
    email: str
    password_hash: str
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
class SessionRecord:
    token_hash: str
    employee_id: UUID
    created_at: datetime
    expires_at: datetime
    user_agent: str | None


@dataclass(frozen=True, slots=True)
class SessionWithEmployeeRecord:
    session: SessionRecord
    employee: EmployeeRecord


@dataclass(frozen=True, slots=True)
class PlanningPeriodRecord:
    id: UUID
    name: str
    start_date: date
    end_date: date
    wish_deadline_at: datetime
    status: str
    created_by: UUID
    created_at: datetime


@dataclass(frozen=True, slots=True)
class UnavailabilityRecord:
    id: UUID
    employee_id: UUID
    planning_period_id: UUID | None
    record_type: str
    starts_at: datetime
    ends_at: datetime
    status: str
    note: str | None
    recorded_by: UUID
    reviewed_by: UUID | None
    reviewed_at: datetime | None
    created_at: datetime
    employee_name: str | None = None


@dataclass(frozen=True, slots=True)
class ScheduleRecord:
    id: UUID
    planning_period_id: UUID | None
    name: str
    start_date: date
    end_date: date
    status: str
    published_at: datetime | None
    published_by: UUID | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ShiftRecord:
    id: UUID
    schedule_id: UUID
    shift_type_id: UUID
    employee_id: UUID | None
    local_date: date
    starts_at: datetime
    ends_at: datetime
    break_minutes: int
    open_status: str
    is_sick_reported: bool
    version: int
    notes: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ShiftAssignmentTombstoneRecord:
    id: UUID
    shift_id: UUID
    employee_id: UUID
    starts_at: datetime
    ends_at: datetime
    sequence: int
    cancelled_at: datetime


@dataclass(frozen=True, slots=True)
class ComplianceOverrideRecord:
    id: UUID
    context_type: str
    schedule_id: UUID | None
    shift_id: UUID | None
    swap_request_id: UUID | None
    rule_code: str
    warning_message_da: str
    justification: str
    manager_id: UUID
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ShiftChangeConfirmationRecord:
    id: UUID
    shift_id: UUID
    employee_id: UUID
    reason_type: str
    override_id: UUID | None
    previous_starts_at: datetime | None
    previous_ends_at: datetime | None
    new_starts_at: datetime
    new_ends_at: datetime
    status: str
    employee_note: str | None
    responded_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ShiftTemplateRecord:
    id: UUID
    name: str
    weeks_count: int
    created_by: UUID
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ShiftTemplateItemRecord:
    id: UUID
    template_id: UUID
    week_offset: int
    weekday: int
    shift_type_id: UUID
    employee_id: UUID | None
    start_time: time
    end_time: time
    break_minutes: int


@dataclass(frozen=True, slots=True)
class SwapRequestRecord:
    id: UUID
    request_type: str
    source_shift_id: UUID
    counter_shift_id: UUID | None
    requester_id: UUID
    target_employee_id: UUID
    status: str
    initiated_from_chat_message_id: UUID | None
    note: str | None
    expires_at: datetime
    colleague_responded_at: datetime | None
    reviewed_by: UUID | None
    reviewed_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SickReportRecord:
    id: UUID
    shift_id: UUID
    employee_id: UUID
    note: str | None
    status: str
    reviewed_by: UUID | None
    reviewed_at: datetime | None
    released_as_open_at: datetime | None
    released_by: UUID | None
    reported_at: datetime
    employee_name: str | None = None


@dataclass(frozen=True, slots=True)
class ChatThreadRecord:
    id: UUID
    thread_type: str
    shift_id: UUID | None
    direct_pair_key: str | None
    title: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ChatThreadMemberRecord:
    thread_id: UUID
    employee_id: UUID
    last_read_at: datetime | None


@dataclass(frozen=True, slots=True)
class ChatMessageRecord:
    id: UUID
    thread_id: UUID
    sender_id: UUID
    body: str
    message_kind: str
    created_at: datetime
    sender_name: str | None = None


@dataclass(frozen=True, slots=True)
class AnnouncementRecord:
    id: UUID
    title: str
    body: str
    target_audience: str
    author_id: UUID
    created_at: datetime
    author_name: str | None = None


@dataclass(frozen=True, slots=True)
class AnnouncementReadReceiptRecord:
    announcement_id: UUID
    employee_id: UUID
    read_at: datetime


@dataclass(frozen=True, slots=True)
class NewNotificationRecord:
    """Input payload for persisting a new in-app notification row."""

    recipient_id: UUID
    category: str
    title_da: str
    body_da: str
    link_path: str | None = None


@dataclass(frozen=True, slots=True)
class NotificationRecord:
    id: UUID
    recipient_id: UUID
    category: str
    title_da: str
    body_da: str
    link_path: str | None
    is_read: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class NotificationPreferencesRecord:
    employee_id: UUID
    mute_group_chat: bool
    quiet_on_days_off: bool
    receive_critical_shift_alerts: bool
    web_push_enabled: bool
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class PushSubscriptionRecord:
    id: UUID
    employee_id: UUID
    endpoint: str
    p256dh_key: str
    auth_key: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ChecklistTemplateItemRecord:
    id: UUID
    shift_type_id: UUID
    item_text_da: str
    sort_order: int


@dataclass(frozen=True, slots=True)
class ChecklistCompletionRecord:
    shift_id: UUID
    checklist_item_id: UUID
    completed_by: UUID
    completed_at: datetime
    completed_by_name: str | None = None


@dataclass(frozen=True, slots=True)
class HandoverNoteRecord:
    id: UUID
    shift_id: UUID
    local_date: date
    author_id: UUID
    note_body: str
    created_at: datetime
    author_name: str | None = None


@dataclass(frozen=True, slots=True)
class TimeEntryRecord:
    id: UUID
    employee_id: UUID
    shift_id: UUID | None
    pay_period: str
    clock_in_at: datetime
    clock_out_at: datetime | None
    break_minutes: int
    requested_clock_in_at: datetime | None
    requested_clock_out_at: datetime | None
    deviation_comment: str | None
    manager_note: str | None
    status: str
    approved_by: UUID | None
    approval_source: str | None
    approved_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class TimeEntryAuditLogRecord:
    id: UUID
    time_entry_id: UUID
    actor_id: UUID | None
    action: str
    previous_snapshot: dict[str, Any] | None
    new_snapshot: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class PayrollExportRecord:
    id: UUID
    pay_period: str
    exported_by: UUID
    employee_count: int
    total_gross_dkk: Decimal
    csv_content: str
    csv_sha256: str
    exported_at: datetime
