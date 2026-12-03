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
class AuthSessionResult:
    """Authenticated user paired with a newly issued opaque 256-bit session token."""

    user: AuthenticatedUser
    session_token: str
    expires_at: datetime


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
class PushSubscriptionItem:
    """Persisted W3C Web Push subscription for an employee device (US-16)."""

    id: UUID
    employee_id: UUID
    endpoint: str
    p256dh_key: str
    auth_key: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class TestPushResult:
    """Outcome summary returned by `NotificationService.send_test_push` (T170)."""

    delivered_count: int
    failed_count: int
    removed_expired_count: int
    web_push_enabled: bool
    subscription_count: int
    detail_da: str
    errors_da: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ComplianceWarningData:
    """Domain representation of a Danish labour-law or competency rule warning."""

    rule_code: str
    severity: str
    message_da: str
    can_override: bool
    employee_id: UUID | None = None
    local_date: date | None = None


@dataclass(frozen=True, slots=True)
class ColleagueSummary:
    """GDPR-safe colleague domain projection (no wages, phone, email, or tokens)."""

    id: UUID
    full_name: str
    role: str
    competencies: tuple[str, ...]
    is_active: bool


@dataclass(frozen=True, slots=True)
class EmployeeProfile:
    """Full employee domain profile for Butikschef administration (no password_hash/phone)."""

    id: UUID
    full_name: str
    email: str
    role: str
    competencies: tuple[str, ...]
    is_active: bool
    contract_weekly_hours: Decimal
    hourly_wage_dkk: Decimal
    must_change_password: bool
    deactivated_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class EmployeeCreatedResult:
    """Result of creating a new employee including the one-time temporary password."""

    employee: EmployeeProfile
    temporary_password: str


@dataclass(frozen=True, slots=True)
class PasswordResetResult:
    """Result of manager-initiated password reset returning a one-time temporary password."""

    employee_id: UUID
    temporary_password: str


@dataclass(frozen=True, slots=True)
class EmployeeDeleteResult:
    """Result of deleting or archiving/releasing email for a deactivated employee (FR-003)."""

    deleted_permanently: bool
    email_released: bool
    detail_da: str
    employee: EmployeeProfile | None = None


@dataclass(frozen=True, slots=True)
class PlanningPeriod:
    """Planning window and unavailability submission deadline (US-03)."""

    id: UUID
    name: str
    start_date: date
    end_date: date
    wish_deadline_at: datetime
    status: str
    created_by: UUID
    created_at: datetime


@dataclass(frozen=True, slots=True)
class UnavailabilityItem:
    """Employee unavailability interval or vacation wish (US-03, US-09)."""

    id: UUID
    employee_id: UUID
    employee_name: str | None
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


@dataclass(frozen=True, slots=True)
class CoverageGap:
    """Uncovered opening-hour, missing-keyholder, or sick-uncovered staffing gap (FR-010)."""

    local_date: date
    gap_start: str
    gap_end: str
    gap_type: str
    reason_da: str


@dataclass(frozen=True, slots=True)
class ScheduleSummaryItem:
    """Schedule header summary returned by list/create/publish operations."""

    id: UUID
    planning_period_id: UUID | None
    name: str
    start_date: date
    end_date: date
    status: str
    published_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ShiftDetail:
    """Enriched shift domain object (GDPR-safe employee & co-worker projections)."""

    id: UUID
    schedule_id: UUID
    shift_type_id: UUID
    shift_type_code: str
    shift_type_name_da: str
    color_hex: str
    employee: ColleagueSummary | None
    local_date: date
    starts_at: datetime
    ends_at: datetime
    break_minutes: int
    open_status: str
    is_sick_reported: bool
    notes: str | None
    co_workers: tuple[ColleagueSummary, ...]
    warnings: tuple[ComplianceWarningData, ...]
    pending_confirmation_id: UUID | None
    version: int


@dataclass(frozen=True, slots=True)
class EmployeeNormSummaryData:
    """Per-employee planned hours vs. contract weekly norm & estimated wage cost (US-08)."""

    employee_id: UUID
    full_name: str
    contract_weekly_hours: Decimal
    planned_net_hours: Decimal
    estimated_base_pay_dkk: Decimal
    estimated_supplements_dkk: Decimal
    estimated_gross_pay_dkk: Decimal


@dataclass(frozen=True, slots=True)
class ScheduleBudgetSummaryData:
    """Aggregate estimated wage cost & norm summary for a schedule (US-08)."""

    total_planned_hours: Decimal
    total_base_pay_dkk: Decimal
    total_supplements_dkk: Decimal
    total_gross_pay_dkk: Decimal
    weekly_wage_budget_dkk: Decimal | None
    employees: tuple[EmployeeNormSummaryData, ...]


@dataclass(frozen=True, slots=True)
class ScheduleDetailData:
    """Complete schedule detail with shifts, coverage gaps, warnings & manager overlays."""

    schedule: ScheduleSummaryItem
    shifts: tuple[ShiftDetail, ...]
    coverage_gaps: tuple[CoverageGap, ...]
    warnings: tuple[ComplianceWarningData, ...]
    unavailability: tuple[UnavailabilityItem, ...] = ()
    budget_summary: ScheduleBudgetSummaryData | None = None


@dataclass(frozen=True, slots=True)
class ScheduleAutoFillResultData:
    """Result of deterministic draft auto-scheduling (`FR-033`, T146)."""

    schedule: ScheduleDetailData
    created_shifts_count: int
    reassigned_shifts_count: int
    unresolved_issues_da: tuple[str, ...]
    summary_da: str


@dataclass(frozen=True, slots=True)
class ShiftTemplateItemData:
    """Domain representation of one shift slot inside a 1/2/4-week shift template (US-08)."""

    id: UUID
    week_offset: int
    weekday: int
    shift_type_id: UUID
    employee_id: UUID | None
    start_time: time
    end_time: time
    break_minutes: int


@dataclass(frozen=True, slots=True)
class ShiftTemplateData:
    """Domain representation of a saved reusable shift template with child items (US-08)."""

    id: UUID
    name: str
    weeks_count: int
    created_by: UUID
    created_at: datetime
    items: tuple[ShiftTemplateItemData, ...]


@dataclass(frozen=True, slots=True)
class ShiftTemplateApplyResultData:
    """Result of applying a saved shift template into a draft schedule (`FR-016`)."""

    created_shifts: tuple[ShiftDetail, ...]
    warnings: tuple[ComplianceWarningData, ...]
    coverage_gaps: tuple[CoverageGap, ...]
    deactivated_assignee_notices_da: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TeamAbsenceCalendarData:
    """Consolidated team absence calendar for Butikschef (`US-09`, FR-017)."""

    unavailability_records: tuple[UnavailabilityItem, ...]
    sick_reports: tuple[SickReportItem, ...]
    keyholder_overlap_dates: tuple[date, ...]


@dataclass(frozen=True, slots=True)
class OverrideRequestData:
    """Manager-only emergency compliance override payload (FR-012)."""

    override_confirmed: bool
    justification: str


@dataclass(frozen=True, slots=True)
class ScheduleValidationResult:
    """Real-time schedule compliance and coverage-gap validation report (US-05)."""

    schedule_id: UUID
    is_valid: bool
    warnings: tuple[ComplianceWarningData, ...]
    coverage_gaps: tuple[CoverageGap, ...]


@dataclass(frozen=True, slots=True)
class ShiftChangeConfirmationItem:
    """Employee accept/decline confirmation request for overrides or <4w edits (FR-012, FR-013)."""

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
class CalendarTokenData:
    """Personal revocable `.ics` calendar subscription token (US-07, FR-015)."""

    calendar_token: str
    subscription_path: str
    download_path: str


@dataclass(frozen=True, slots=True)
class EligibleColleagueItem:
    """Pre-validated colleague suggestion with Danish eligibility reasons (US-10)."""

    employee: ColleagueSummary
    is_eligible: bool
    ineligible_reasons_da: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class OpenShiftItem:
    """Open shift marketplace entry with caller-specific eligibility status (US-10, US-13)."""

    shift: ShiftDetail
    is_eligible: bool
    ineligible_reasons_da: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SwapRequestItem:
    """Domain representation of a shift swap, handover, or open/sick shift claim (US-10, US-11)."""

    id: UUID
    request_type: str
    source_shift_id: UUID
    counter_shift_id: UUID | None
    requester_id: UUID
    target_employee_id: UUID
    status: str
    note: str | None
    expires_at: datetime
    created_at: datetime
    compliance_warnings: tuple[ComplianceWarningData, ...] = ()
    colleague_responded_at: datetime | None = None
    reviewed_by: UUID | None = None
    reviewed_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class SickReportItem:
    """Domain representation of an acute sick-leave report (US-12, US-13).

    `note` is GDPR-private and MUST only be populated when viewed by the
    reporting employee or a Butikschef.
    """

    id: UUID
    shift_id: UUID
    employee_id: UUID
    employee_name: str | None
    status: str
    note: str | None
    reviewed_by: UUID | None
    reviewed_at: datetime | None
    released_as_open_at: datetime | None
    released_by: UUID | None
    reported_at: datetime
    eligible_colleagues_notified: int | None = None


@dataclass(frozen=True, slots=True)
class SickShiftReleaseResult:
    """Result of manager 1-click release of an approved sick shift (US-13, FR-023)."""

    sick_report: SickReportItem
    shift: ShiftDetail
    notified_employee_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class ChatShiftContextData:
    """Embedded shift header context automatically pinned to `SHIFT` chat threads (US-14)."""

    shift_id: UUID
    local_date: date
    starts_at: datetime
    ends_at: datetime
    shift_type_name_da: str
    color_hex: str
    open_status: str


@dataclass(frozen=True, slots=True)
class ChatMessageItem:
    """Domain representation of a persisted chat message."""

    id: UUID
    thread_id: UUID
    sender_id: UUID
    sender_name: str
    body: str
    message_kind: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ChatReadReceiptItem:
    """Per-member last-read timestamp for chat delivery/read receipts (US-16, T155)."""

    employee_id: UUID
    employee_name: str
    last_read_at: datetime


@dataclass(frozen=True, slots=True)
class ChatThreadItem:
    """Domain representation of an accessible chat thread (GDPR-safe members)."""

    id: UUID
    thread_type: str
    title: str | None
    shift_context: ChatShiftContextData | None
    members: tuple[ColleagueSummary, ...]
    created_at: datetime
    last_message: ChatMessageItem | None = None
    read_receipts: tuple[ChatReadReceiptItem, ...] = ()


@dataclass(frozen=True, slots=True)
class AnnouncementReadReceiptItem:
    """Single employee read receipt for an official store announcement (US-15)."""

    employee: ColleagueSummary
    read_at: datetime


@dataclass(frozen=True, slots=True)
class AnnouncementItem:
    """Domain representation of an official operations announcement (US-15, FR-025)."""

    id: UUID
    title: str
    body: str
    target_audience: str
    author_id: UUID
    author_name: str
    is_read_by_me: bool
    read_by: tuple[AnnouncementReadReceiptItem, ...]
    unread_by: tuple[ColleagueSummary, ...]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class TimeEntrySupplementBreakdownData:
    """Supplement & gross-pay breakdown for a single closed time entry (US-19)."""

    normal_hours: Decimal
    evening_hours: Decimal
    saturday_hours: Decimal
    sunday_holiday_hours: Decimal
    total_net_hours: Decimal
    supplements_dkk: Decimal
    gross_pay_dkk: Decimal


@dataclass(frozen=True, slots=True)
class TimeEntryItem:
    """Domain representation of a persisted employee time entry (US-18, US-19)."""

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
    approval_source: str | None
    approved_by: UUID | None
    approved_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class TimeEntryDetailItem:
    """Time entry enriched with planned shift context, employee name & optional supplements."""

    entry: TimeEntryItem
    employee_name: str | None = None
    planned_starts_at: datetime | None = None
    planned_ends_at: datetime | None = None
    planned_break_minutes: int | None = None
    supplements: TimeEntrySupplementBreakdownData | None = None
    break_warning_da: str | None = None


@dataclass(frozen=True, slots=True)
class TimeControlPeriodData:
    """Pay-period time overview for employee self-service or manager time control."""

    pay_period: str
    entries: tuple[TimeEntryDetailItem, ...]
    can_export_payroll: bool
    blocking_count: int


@dataclass(frozen=True, slots=True)
class PayrollExportData:
    """Immutable `salary.dk` CSV export payload & metadata (`US-19`, FR-032)."""

    pay_period: str
    filename: str
    csv_bytes: bytes
    csv_sha256: str
    employee_count: int
    total_gross_dkk: Decimal
    exported_at: datetime
    was_already_exported: bool


@dataclass(frozen=True, slots=True)
class ChecklistTemplateItem:
    """Ordered Danish checklist template item bound to a shift type (`US-17`, FR-028)."""

    id: UUID
    shift_type_id: UUID
    item_text_da: str
    sort_order: int


@dataclass(frozen=True, slots=True)
class ChecklistItemStatus:
    """Shift-level checklist item paired with live completion metadata (`US-17`, FR-028)."""

    checklist_item_id: UUID
    item_text_da: str
    sort_order: int
    is_completed: bool
    completed_by_name: str | None = None
    completed_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class HandoverNoteItem:
    """Timestamped shift handover note for the same day and next open business day (`US-17`)."""

    id: UUID
    shift_id: UUID
    local_date: date
    author_id: UUID
    author_name: str
    note_body: str
    created_at: datetime
