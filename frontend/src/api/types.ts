/**
 * Shared TypeScript API and WebSocket types mirroring `specs/001-bodyshift-mvp/contracts/openapi.yaml`
 * and `contracts/realtime-and-external-interfaces.md`.
 */

export type Role = "BUTIKSCHEF" | "BUTIKSMEDARBEJDER";

export type Competency = "AABNE_LUKKEANSVARLIG" | "ERFAREN" | "NYANSAT";

export type ComplianceRuleCode =
  | "REST_11H"
  | "WEEKLY_DAY_OFF"
  | "MAX_48H_AVG"
  | "MANDATORY_BREAK_6H"
  | "SHIFT_CONFLICT"
  | "KEYHOLDER_COVERAGE"
  | "NYANSAT_SUPERVISION"
  | "MIN_STAFFING_2"
  | "SHIFT_TYPE_HOURS";

export type ComplianceSeverity = "BLOCKING" | "WARNING";

export interface ComplianceWarning {
  rule_code: ComplianceRuleCode;
  severity: ComplianceSeverity;
  employee_id: string | null;
  local_date: string | null;
  message_da: string;
  can_override: boolean;
}

export interface ErrorResponse {
  code: string;
  detail: string;
}

export interface ComplianceConflictResponse extends ErrorResponse {
  warnings: ComplianceWarning[];
}

export interface OverrideInput {
  override_confirmed: boolean;
  justification: string;
}

export interface HealthResponse {
  status: string;
  database: string;
}

export interface EmployeeColleagueSummary {
  id: string;
  full_name: string;
  role: Role;
  competencies: Competency[];
  is_active: boolean;
}

export interface EmployeeManagerDetail extends EmployeeColleagueSummary {
  email: string;
  contract_weekly_hours: number;
  hourly_wage_dkk: number;
  must_change_password: boolean;
  deactivated_at: string | null;
  created_at: string;
}

export interface EmployeeCreateRequest {
  full_name: string;
  email: string;
  role: Role;
  contract_weekly_hours: number;
  hourly_wage_dkk: number;
  competencies: Competency[];
}

export interface EmployeeUpdateRequest {
  full_name?: string;
  email?: string;
  role?: Role;
  contract_weekly_hours?: number;
  hourly_wage_dkk?: number;
  competencies?: Competency[];
}

export interface EmployeeCreateResponse {
  employee: EmployeeManagerDetail;
  temporary_password: string;
}

export interface PasswordResetResponse {
  employee_id: string;
  temporary_password: string;
}

export interface EmployeeDeleteResponse {
  deleted_permanently: boolean;
  email_released: boolean;
  detail_da: string;
  employee: EmployeeManagerDetail | null;
}

export type CurrentUser = EmployeeManagerDetail;

export interface LoginRequest {
  email: string;
  password: string;
}

export interface ChangePasswordRequest {
  current_password: string;
  new_password: string;
}

export interface StoreOpeningHour {
  weekday: number;
  is_open: boolean;
  opens_at: string;
  closes_at: string;
  closed_on_public_holidays: boolean;
}

export interface ShiftTypeRead {
  id: string;
  code: string;
  name_da: string;
  color_hex: string;
  sort_order: number;
}

export interface StoreSettingsRead {
  store_name: string;
  timezone: string;
  supplement_evening_dkk: number;
  supplement_saturday_dkk: number;
  supplement_sunday_holiday_dkk: number;
  weekly_wage_budget_dkk: number | null;
  opening_hours: StoreOpeningHour[];
  shift_types: ShiftTypeRead[];
}

export interface StoreSettingsUpdate {
  store_name?: string;
  supplement_evening_dkk?: number;
  supplement_saturday_dkk?: number;
  supplement_sunday_holiday_dkk?: number;
  weekly_wage_budget_dkk?: number | null;
  opening_hours?: StoreOpeningHour[];
}

export type PlanningPeriodStatus = "OPEN_FOR_WISHES" | "LOCKED" | "PUBLISHED";

export interface PlanningPeriodCreate {
  name: string;
  start_date: string;
  end_date: string;
  wish_deadline_at: string;
}

export interface PlanningPeriodRead {
  id: string;
  name: string;
  start_date: string;
  end_date: string;
  wish_deadline_at: string;
  status: PlanningPeriodStatus;
  created_by: string;
  created_at: string;
}

export type UnavailabilityType = "UTILGAENGELIGHED" | "FERIEOENSKE";

export type UnavailabilityStatus =
  | "REGISTRERET"
  | "AFVENTER"
  | "GODKENDT"
  | "AFVIST";

export interface UnavailabilityCreate {
  employee_id?: string | null;
  planning_period_id?: string | null;
  record_type: UnavailabilityType;
  starts_at: string;
  ends_at: string;
  note?: string | null;
}

export interface UnavailabilityUpdate {
  record_type?: UnavailabilityType;
  starts_at?: string;
  ends_at?: string;
  note?: string | null;
}

export interface UnavailabilityRead {
  id: string;
  employee_id: string;
  employee_name: string | null;
  planning_period_id: string | null;
  record_type: UnavailabilityType;
  starts_at: string;
  ends_at: string;
  status: UnavailabilityStatus;
  note: string | null;
  recorded_by: string;
  reviewed_by: string | null;
  reviewed_at: string | null;
  created_at: string;
}

export type UnavailabilityReviewDecision = "GODKEND" | "AFVIS";

export interface UnavailabilityReviewRequest {
  decision: UnavailabilityReviewDecision;
  note?: string | null;
  confirm_unassign_conflicting_shifts?: boolean;
}

export interface TeamAbsenceCalendarResponse {
  unavailability_records: UnavailabilityRead[];
  sick_reports: SickReportRead[];
  keyholder_overlap_dates: string[];
}

export type ScheduleStatus = "KLADDE" | "UDGIVET";

export type CoverageGapType =
  | "ZERO_COVERAGE"
  | "MISSING_KEYHOLDER"
  | "SICK_UNCOVERED";

export type ShiftOpenStatus = "NONE" | "LEDIG_VAGT" | "LEDIG_GRUNDET_SYGDOM";

export interface ScheduleCreate {
  planning_period_id?: string | null;
  name: string;
  start_date: string;
  end_date: string;
}

export interface ScheduleSummary {
  id: string;
  planning_period_id: string | null;
  name: string;
  start_date: string;
  end_date: string;
  status: ScheduleStatus;
  published_at: string | null;
  created_at: string;
}

export interface CoverageGapRead {
  local_date: string;
  gap_start: string;
  gap_end: string;
  gap_type: CoverageGapType;
  reason_da: string;
}

export interface ShiftRead {
  id: string;
  schedule_id: string;
  shift_type_id: string;
  shift_type_code: string;
  shift_type_name_da: string;
  color_hex: string;
  employee: EmployeeColleagueSummary | null;
  local_date: string;
  starts_at: string;
  ends_at: string;
  break_minutes: number;
  open_status: ShiftOpenStatus;
  is_sick_reported: boolean;
  notes: string | null;
  co_workers: EmployeeColleagueSummary[];
  warnings: ComplianceWarning[];
  pending_confirmation_id: string | null;
  version: number;
}

export interface EmployeeNormSummary {
  employee_id: string;
  full_name: string;
  contract_weekly_hours: number;
  planned_net_hours: number;
  estimated_base_pay_dkk: number;
  estimated_supplements_dkk: number;
  estimated_gross_pay_dkk: number;
}

export interface ScheduleBudgetSummary {
  total_planned_hours: number;
  total_base_pay_dkk: number;
  total_supplements_dkk: number;
  total_gross_pay_dkk: number;
  weekly_wage_budget_dkk: number | null;
  employees: EmployeeNormSummary[];
}

export interface ScheduleDetail extends ScheduleSummary {
  shifts: ShiftRead[];
  coverage_gaps: CoverageGapRead[];
  warnings: ComplianceWarning[];
  unavailability: UnavailabilityRead[];
  budget_summary?: ScheduleBudgetSummary | null;
}

export type ScheduleAutoFillStrategy = "FILL_GAPS" | "REPLACE_DRAFT";

export interface ScheduleAutoFillRequest {
  strategy?: ScheduleAutoFillStrategy;
}

export interface ScheduleAutoFillResponse {
  schedule: ScheduleDetail;
  created_shifts_count: number;
  reassigned_shifts_count: number;
  unresolved_issues_da: string[];
  summary_da: string;
}

export type TemplateApplyMode = "merge" | "replace";

export interface ShiftTemplateItemRead {
  id: string;
  week_offset: number;
  weekday: number;
  shift_type_id: string;
  employee_id: string | null;
  start_time: string;
  end_time: string;
  break_minutes: number;
}

export interface ShiftTemplateCreateFromSchedule {
  name: string;
  source_schedule_id: string;
  weeks_count: 1 | 2 | 4;
}

export interface ShiftTemplateApplyRequest {
  target_schedule_id: string;
  start_date: string;
  mode?: TemplateApplyMode;
}

export interface ShiftTemplateRead {
  id: string;
  name: string;
  weeks_count: 1 | 2 | 4;
  created_by: string;
  created_at: string;
  items: ShiftTemplateItemRead[];
}

export interface ShiftTemplateApplyResponse {
  created_shifts: ShiftRead[];
  warnings: ComplianceWarning[];
  coverage_gaps: CoverageGapRead[];
  deactivated_assignee_notices_da: string[];
}

export interface ScheduleValidateResponse {
  schedule_id: string;
  is_valid: boolean;
  warnings: ComplianceWarning[];
  coverage_gaps: CoverageGapRead[];
}

export interface SchedulePublishRequest {
  override?: OverrideInput | null;
}

export type ShiftChangeReasonType = "EMERGENCY_OVERRIDE" | "SHORT_NOTICE_EDIT";

export type ShiftChangeStatus =
  | "AFVENTER_MEDARBEJDER"
  | "ACCEPTERET"
  | "AFVIST";

export type ShiftChangeDecision = "ACCEPTER" | "AFVIS";

export interface ShiftChangeConfirmationRead {
  id: string;
  shift_id: string;
  employee_id: string;
  reason_type: ShiftChangeReasonType;
  override_id: string | null;
  previous_starts_at: string | null;
  previous_ends_at: string | null;
  new_starts_at: string;
  new_ends_at: string;
  status: ShiftChangeStatus;
  employee_note: string | null;
  responded_at: string | null;
  created_at: string;
}

export interface ShiftChangeConfirmationRespondRequest {
  decision: ShiftChangeDecision;
  note?: string | null;
}

export interface ShiftUpsertRequest {
  shift_type_id: string;
  employee_id?: string | null;
  starts_at: string;
  ends_at: string;
  break_minutes: number;
  notes?: string | null;
  override?: OverrideInput | null;
}

export interface CalendarTokenResponse {
  calendar_token: string;
  subscription_url: string;
  download_url: string;
}

export type SwapRequestType =
  | "DIRECT_SWAP_1_TO_1"
  | "DIRECT_HANDOVER"
  | "OPEN_SHIFT_CLAIM"
  | "SICK_SHIFT_CLAIM";

export type SwapRequestStatus =
  | "AFVENTER_KOLLEGA"
  | "AFVENTER_CHEF"
  | "GODKENDT"
  | "AFVIST_KOLLEGA"
  | "AFVIST_CHEF"
  | "UDLOEBET"
  | "ANNULLERET";

export type ColleagueDecision = "ACCEPTER" | "AFVIS";

export type SwapManagerDecision = "GODKEND" | "AFVIS";

export interface EligibleColleagueRead {
  employee: EmployeeColleagueSummary;
  is_eligible: boolean;
  ineligible_reasons_da: string[];
}

export interface OpenShiftRead {
  shift: ShiftRead;
  is_eligible: boolean;
  ineligible_reasons_da: string[];
}

export interface SwapRequestCreate {
  request_type: SwapRequestType;
  source_shift_id: string;
  counter_shift_id?: string | null;
  target_employee_id?: string | null;
  note?: string | null;
}

export interface ColleagueResponseRequest {
  decision: ColleagueDecision;
}

export interface SwapDecisionRequest {
  decision: SwapManagerDecision;
  override?: OverrideInput | null;
}

export interface SwapRequestRead {
  id: string;
  request_type: SwapRequestType;
  source_shift_id: string;
  counter_shift_id: string | null;
  requester_id: string;
  target_employee_id: string;
  status: SwapRequestStatus;
  note: string | null;
  expires_at: string;
  compliance_warnings: ComplianceWarning[];
  colleague_responded_at: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  created_at: string;
}

export type SickReportStatus = "AFVENTER_CHEF" | "GODKENDT" | "AFVIST";

export type SickReportReviewDecision = "GODKEND" | "AFVIS";

export interface SickReportCreate {
  shift_ids: string[];
  employee_id?: string | null;
  note?: string | null;
}

export interface SickReportReviewRequest {
  decision: SickReportReviewDecision;
}

export interface SickReportRead {
  id: string;
  shift_id: string;
  employee_id: string;
  employee_name: string | null;
  status: SickReportStatus;
  note: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  released_as_open_at: string | null;
  released_by: string | null;
  reported_at: string;
  eligible_colleagues_notified?: number | null;
}

export interface SickShiftReleaseResponse {
  sick_report: SickReportRead;
  shift: ShiftRead;
  notified_employee_ids: string[];
}

export type ChatThreadCreateType = "SHIFT" | "DIRECT_1_TO_1";

export type ChatThreadType = "SHIFT" | "STORE_GROUP" | "DIRECT_1_TO_1";

export type ChatMessageKind = "TEXT" | "SHIFT_TAKEOVER_REQUEST" | "SYSTEM_EVENT";

export interface ChatThreadCreate {
  thread_type: ChatThreadCreateType;
  shift_id?: string | null;
  other_employee_id?: string | null;
}

export interface ChatShiftContext {
  shift_id: string;
  local_date: string;
  starts_at: string;
  ends_at: string;
  shift_type_name_da: string;
  color_hex: string;
  open_status: ShiftOpenStatus;
}

export interface ChatReadReceipt {
  employee_id: string;
  employee_name: string;
  last_read_at: string;
}

export interface ChatThreadRead {
  id: string;
  thread_type: ChatThreadType;
  title: string | null;
  shift_context: ChatShiftContext | null;
  members: EmployeeColleagueSummary[];
  created_at: string;
  last_message?: ChatMessageRead | null;
  read_receipts?: ChatReadReceipt[];
}

export interface ChatMessageCreate {
  body: string;
}

export interface ChatMessageRead {
  id: string;
  thread_id: string;
  sender_id: string;
  sender_name: string;
  body: string;
  message_kind: ChatMessageKind;
  created_at: string;
}

export type AnnouncementTargetAudience =
  | "ALL"
  | "AABNE_LUKKEANSVARLIG"
  | "ERFAREN"
  | "NYANSAT";

export interface AnnouncementCreate {
  title: string;
  body: string;
  target_audience: AnnouncementTargetAudience;
}

export interface AnnouncementReadReceipt {
  employee: EmployeeColleagueSummary;
  read_at: string;
}

export interface AnnouncementRead {
  id: string;
  title: string;
  body: string;
  target_audience: AnnouncementTargetAudience;
  author_id: string;
  author_name: string;
  is_read_by_me: boolean;
  read_by: AnnouncementReadReceipt[];
  unread_by: EmployeeColleagueSummary[];
  created_at: string;
}

export type NotificationCategory =
  | "CRITICAL_SHIFT"
  | "SWAP_AND_SICK"
  | "ANNOUNCEMENT"
  | "GROUP_CHAT"
  | "DIRECT_CHAT"
  | "TIME_AND_PAYROLL";

export interface NotificationRead {
  id: string;
  category: NotificationCategory;
  title_da: string;
  body_da: string;
  link_path: string | null;
  is_read: boolean;
  created_at: string;
}

export interface NotificationListResponse {
  unread_count: number;
  items: NotificationRead[];
}

export interface NotificationMarkAllReadResponse {
  marked_read_count: number;
  unread_count: number;
}

export interface NotificationPreferencesRead {
  mute_group_chat: boolean;
  quiet_on_days_off: boolean;
  receive_critical_shift_alerts: boolean;
  web_push_enabled: boolean;
}

export interface NotificationPreferencesUpdate {
  mute_group_chat?: boolean;
  quiet_on_days_off?: boolean;
  receive_critical_shift_alerts?: boolean;
  web_push_enabled?: boolean;
}

export interface VapidPublicKeyResponse {
  vapid_public_key: string;
}

export interface PushSubscriptionCreate {
  endpoint: string;
  p256dh_key: string;
  auth_key: string;
}

export interface TestPushResponse {
  delivered_count: number;
  failed_count: number;
  removed_expired_count: number;
  web_push_enabled: boolean;
  subscription_count: number;
  detail_da: string;
  errors_da: string[];
}

export type WebSocketEventName =
  | "chat.message"
  | "chat.read"
  | "notification.created"
  | "schedule.published"
  | "shift.updated"
  | "swap.updated"
  | "announcement.published"
  | "session.revoked"
  | "pong";

export interface WebSocketEnvelope<T = Record<string, unknown>> {
  event: WebSocketEventName;
  timestamp: string;
  data: T;
}

export interface SessionRevokedPayload {
  reason_da?: string;
}

// =============================================================================
// Digital time tracking & payroll control types (US-18, US-19)
// =============================================================================

export type TimeEntryStatus =
  | "REGISTRERET"
  | "AFVENTER_GODKENDELSE"
  | "GODKENDT"
  | "AFVIST_RETUR";

export type ApprovalSource = "AUTO_WITHIN_5M" | "MANAGER_APPROVED";

export type TimeEntryApproveDecision = "GODKEND" | "RETURNER";

export interface ClockInRequest {
  shift_id?: string | null;
}

export interface ClockOutRequest {
  break_minutes?: number | null;
}

export interface DeviationSubmitRequest {
  requested_clock_in_at: string;
  requested_clock_out_at: string;
  break_minutes?: number | null;
  deviation_comment: string;
}

export interface TimeEntryRead {
  id: string;
  employee_id: string;
  shift_id: string | null;
  pay_period: string;
  clock_in_at: string;
  clock_out_at: string | null;
  break_minutes: number;
  requested_clock_in_at: string | null;
  requested_clock_out_at: string | null;
  deviation_comment: string | null;
  manager_note: string | null;
  status: TimeEntryStatus;
  approval_source: ApprovalSource | null;
  approved_by: string | null;
  approved_at: string | null;
}

export interface TimeEntrySupplementBreakdown {
  normal_hours: number;
  evening_hours: number;
  saturday_hours: number;
  sunday_holiday_hours: number;
  total_net_hours: number;
  supplements_dkk: number;
  gross_pay_dkk: number;
}

export interface TimeEntryApproveRequest {
  decision: TimeEntryApproveDecision;
  adjusted_clock_in_at?: string | null;
  adjusted_clock_out_at?: string | null;
  adjusted_break_minutes?: number | null;
  manager_note?: string | null;
}

export interface TimeEntryDetailWithSupplements extends TimeEntryRead {
  employee_name: string | null;
  planned_starts_at: string | null;
  planned_ends_at: string | null;
  planned_break_minutes: number | null;
  supplements: TimeEntrySupplementBreakdown | null;
  break_warning_da?: string | null;
}

export interface TimeControlPeriodResponse {
  pay_period: string;
  entries: TimeEntryDetailWithSupplements[];
  can_export_payroll: boolean;
  blocking_count: number;
}

export interface PayrollBlockingEntry {
  entry_id: string;
  employee_id: string;
  employee_name: string;
  local_date: string;
  clock_in_at: string;
  status: TimeEntryStatus;
  reason_da: string;
}

export interface PayrollExportBlockedError {
  code: string;
  detail: string;
  blocking_entries: PayrollBlockingEntry[];
}

// =============================================================================
// Shift Checklists & Handover Notes (US-17, Wave 3, FR-028)
// =============================================================================

export interface ChecklistTemplateItemInput {
  item_text_da: string;
  sort_order: number;
}

export interface ChecklistTemplateItemRead {
  id: string;
  shift_type_id: string;
  item_text_da: string;
  sort_order: number;
}

export interface ChecklistTemplateReplaceRequest {
  items: ChecklistTemplateItemInput[];
}

export interface ChecklistItemStatusRead {
  checklist_item_id: string;
  item_text_da: string;
  sort_order: number;
  is_completed: boolean;
  completed_by_name: string | null;
  completed_at: string | null;
}

export interface ChecklistToggleRequest {
  checklist_item_id: string;
  completed: boolean;
}

export interface HandoverNoteCreate {
  note_body: string;
}

export interface HandoverNoteRead {
  id: string;
  shift_id: string;
  local_date: string;
  author_id: string;
  author_name: string;
  note_body: string;
  created_at: string;
}
