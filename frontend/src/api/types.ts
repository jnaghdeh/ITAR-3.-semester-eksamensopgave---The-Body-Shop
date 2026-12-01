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
  | "NYANSAT_SUPERVISION";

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

export type WebSocketEventName =
  | "chat.message"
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
