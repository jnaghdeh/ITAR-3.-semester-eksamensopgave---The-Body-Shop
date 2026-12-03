/**
 * Typed `/api/v1` HTTP client for BodyShift PWA (T021).
 *
 * Security & Resilience guarantees (Constitution Principles IV, V, VII):
 * - Always sends `credentials: "include"` so the `HttpOnly; SameSite=Lax`
 *   `bodyshift_session` cookie authenticates same-origin requests via Nginx.
 * - Never stores tokens in `localStorage` or `sessionStorage`.
 * - Surfaces HTTP `502`/`503`/`504` and network failures through an observable
 *   outage state with Danish messaging WITHOUT reloading the page, logging out
 *   the user, or clearing unsaved form state.
 * - Tracks monotonic request sequence IDs so out-of-order concurrent responses
 *   never clobber newer outage/recovery states, and NEVER clears a database
 *   outage on 4xx responses that may not have touched PostgreSQL.
 */

import type {
  AnnouncementCreate,
  AnnouncementRead,
  CalendarTokenResponse,
  ChangePasswordRequest,
  ChatMessageCreate,
  ChatMessageRead,
  ChatThreadCreate,
  ChatThreadRead,
  ChecklistItemStatusRead,
  ChecklistTemplateItemRead,
  ChecklistTemplateReplaceRequest,
  ChecklistToggleRequest,
  ClockInRequest,
  ClockOutRequest,
  ColleagueResponseRequest,
  ComplianceWarning,
  CurrentUser,
  DeviationSubmitRequest,
  EligibleColleagueRead,
  EmployeeColleagueSummary,
  EmployeeCreateRequest,
  EmployeeCreateResponse,
  EmployeeDeleteResponse,
  EmployeeManagerDetail,
  EmployeeUpdateRequest,
  HandoverNoteCreate,
  HandoverNoteRead,
  HealthResponse,
  LoginRequest,
  NotificationListResponse,
  NotificationMarkAllReadResponse,
  NotificationPreferencesRead,
  NotificationPreferencesUpdate,
  NotificationRead,
  OpenShiftRead,
  PasswordResetResponse,
  PayrollBlockingEntry,
  PlanningPeriodCreate,
  PlanningPeriodRead,
  PushSubscriptionCreate,
  ScheduleAutoFillRequest,
  ScheduleAutoFillResponse,
  ScheduleCreate,
  ScheduleDetail,
  SchedulePublishRequest,
  ScheduleSummary,
  ScheduleValidateResponse,
  ShiftChangeConfirmationRead,
  ShiftChangeConfirmationRespondRequest,
  ShiftRead,
  ShiftTemplateApplyRequest,
  ShiftTemplateApplyResponse,
  ShiftTemplateCreateFromSchedule,
  ShiftTemplateRead,
  ShiftUpsertRequest,
  SickReportCreate,
  SickReportRead,
  SickReportReviewRequest,
  SickShiftReleaseResponse,
  StoreSettingsRead,
  StoreSettingsUpdate,
  SwapDecisionRequest,
  SwapRequestCreate,
  SwapRequestRead,
  TeamAbsenceCalendarResponse,
  TestPushResponse,
  TimeControlPeriodResponse,
  TimeEntryApproveRequest,
  TimeEntryRead,
  UnavailabilityCreate,
  UnavailabilityRead,
  UnavailabilityReviewRequest,
  UnavailabilityUpdate,
  VapidPublicKeyResponse,
} from "./types";

export const API_BASE_URL = "/api/v1";

export const DEFAULT_OUTAGE_MESSAGE_DA =
  "Tjenesten kan midlertidigt ikke kontakte databasen. Dine ikke-gemte ændringer er bevaret – prøv igen om et øjeblik.";

export const DEFAULT_NETWORK_ERROR_DA =
  "Ingen forbindelse til serveren. Dine ikke-gemte ændringer er bevaret i browseren – prøv igen, når forbindelsen er tilbage.";

export const DEFAULT_UNEXPECTED_ERROR_DA =
  "Der opstod en uventet fejl. Prøv igen om et øjeblik.";

export interface ApiConnectionState {
  isOutage: boolean;
  messageDa: string | null;
  statusCode: number | null;
  updatedAt: number | null;
}

type ConnectionListener = (state: ApiConnectionState) => void;
type AuthEventListener = (event: {
  type: "unauthorized" | "password_change_required";
  detail: string;
}) => void;

let nextRequestSeq = 0;
let lastConnectionSeq = 0;

let connectionState: ApiConnectionState = {
  isOutage: false,
  messageDa: null,
  statusCode: null,
  updatedAt: null,
};

const connectionListeners = new Set<ConnectionListener>();
const authEventListeners = new Set<AuthEventListener>();

function emitConnectionState(next: ApiConnectionState): void {
  connectionState = next;
  for (const listener of connectionListeners) {
    listener(connectionState);
  }
}

export function getApiConnectionState(): ApiConnectionState {
  return connectionState;
}

export function subscribeApiConnectionState(
  listener: ConnectionListener
): () => void {
  connectionListeners.add(listener);
  return () => {
    connectionListeners.delete(listener);
  };
}

export function subscribeApiAuthEvents(
  listener: AuthEventListener
): () => void {
  authEventListeners.add(listener);
  return () => {
    authEventListeners.delete(listener);
  };
}

export function reportApiOutage(
  messageDa: string,
  statusCode: number,
  requestSeq?: number
): void {
  const effectiveSeq = requestSeq ?? ++nextRequestSeq;
  if (effectiveSeq < lastConnectionSeq) {
    return;
  }
  lastConnectionSeq = effectiveSeq;
  emitConnectionState({
    isOutage: true,
    messageDa,
    statusCode,
    updatedAt: Date.now(),
  });
}

export function clearApiOutage(requestSeq?: number): void {
  const effectiveSeq = requestSeq ?? ++nextRequestSeq;
  if (effectiveSeq < lastConnectionSeq) {
    return;
  }
  lastConnectionSeq = effectiveSeq;
  if (!connectionState.isOutage) {
    return;
  }
  emitConnectionState({
    isOutage: false,
    messageDa: null,
    statusCode: null,
    updatedAt: Date.now(),
  });
}

/** Reset module-level connection/listener state (used strictly by automated tests). */
export function resetApiClientStateForTests(): void {
  nextRequestSeq = 0;
  lastConnectionSeq = 0;
  connectionState = {
    isOutage: false,
    messageDa: null,
    statusCode: null,
    updatedAt: null,
  };
  connectionListeners.clear();
  authEventListeners.clear();
}

function emitAuthEvent(
  type: "unauthorized" | "password_change_required",
  detail: string
): void {
  for (const listener of authEventListeners) {
    listener({ type, detail });
  }
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail: string;
  readonly warnings: ComplianceWarning[];
  readonly isServiceOutage: boolean;
  readonly rawBody: unknown;

  constructor(params: {
    status: number;
    code: string;
    detail: string;
    warnings?: ComplianceWarning[];
    isServiceOutage?: boolean;
    rawBody?: unknown;
  }) {
    super(params.detail);
    this.name = "ApiError";
    this.status = params.status;
    this.code = params.code;
    this.detail = params.detail;
    this.warnings = params.warnings ?? [];
    this.isServiceOutage = Boolean(params.isServiceOutage);
    this.rawBody = params.rawBody;
  }
}

export interface ApiRequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  query?: Record<string, string | number | boolean | null | undefined>;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  /** Suppress global 401/403 auth event notifications (e.g. during login/bootstrap). */
  suppressAuthEvents?: boolean;
}

export function buildUrl(
  path: string,
  query?: Record<string, string | number | boolean | null | undefined>
): string {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const fullPath = normalizedPath.startsWith(API_BASE_URL)
    ? normalizedPath
    : `${API_BASE_URL}${normalizedPath}`;

  if (!query) {
    return fullPath;
  }

  const questionIndex = fullPath.indexOf("?");
  const basePath =
    questionIndex >= 0 ? fullPath.slice(0, questionIndex) : fullPath;
  const existingQuery =
    questionIndex >= 0 ? fullPath.slice(questionIndex + 1) : "";

  const params = new URLSearchParams(existingQuery);
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== "") {
      params.set(key, String(value));
    }
  }
  const qs = params.toString();
  return qs ? `${basePath}?${qs}` : basePath;
}

function isObjectRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function extractWarnings(payload: unknown): ComplianceWarning[] {
  if (!isObjectRecord(payload) || !Array.isArray(payload.warnings)) {
    return [];
  }
  return payload.warnings.filter(
    (item): item is ComplianceWarning =>
      isObjectRecord(item) &&
      typeof item.rule_code === "string" &&
      typeof item.message_da === "string"
  );
}

async function parseResponseBody(response: Response): Promise<unknown> {
  if (response.status === 204 || response.status === 205) {
    return undefined;
  }
  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    try {
      return await response.json();
    } catch {
      return undefined;
    }
  }
  const text = await response.text();
  return text.length > 0 ? text : undefined;
}

export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions = {}
): Promise<T> {
  const {
    method = "GET",
    body,
    query,
    headers: customHeaders,
    signal,
    suppressAuthEvents = false,
  } = options;

  const requestSeq = ++nextRequestSeq;
  const url = buildUrl(path, query);
  const headers: Record<string, string> = {
    Accept: "application/json",
    ...customHeaders,
  };

  let serializedBody: BodyInit | undefined;
  if (body !== undefined) {
    if (body instanceof FormData || typeof body === "string") {
      serializedBody = body;
    } else {
      headers["Content-Type"] = "application/json";
      serializedBody = JSON.stringify(body);
    }
  }

  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers,
      body: serializedBody,
      credentials: "include",
      signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    reportApiOutage(DEFAULT_NETWORK_ERROR_DA, 0, requestSeq);
    throw new ApiError({
      status: 0,
      code: "NETWORK_ERROR",
      detail: DEFAULT_NETWORK_ERROR_DA,
      isServiceOutage: true,
    });
  }

  const parsedBody = await parseResponseBody(response);

  if (response.ok) {
    // Only a verified 2xx response clears an active outage (and respects ordering).
    clearApiOutage(requestSeq);
    return parsedBody as T;
  }

  const isServiceOutage =
    response.status === 502 ||
    response.status === 503 ||
    response.status === 504;

  const errorCode =
    isObjectRecord(parsedBody) && typeof parsedBody.code === "string"
      ? parsedBody.code
      : response.status === 503
        ? "DATABASE_UNAVAILABLE"
        : `HTTP_${response.status}`;

  const errorDetail =
    isObjectRecord(parsedBody) && typeof parsedBody.detail === "string"
      ? parsedBody.detail
      : isServiceOutage
        ? DEFAULT_OUTAGE_MESSAGE_DA
        : DEFAULT_UNEXPECTED_ERROR_DA;

  if (isServiceOutage) {
    reportApiOutage(errorDetail, response.status, requestSeq);
  }
  // Note: 4xx errors (e.g. 404/422) may not touch PostgreSQL and therefore MUST NOT
  // clear an active 503 database outage banner.

  if (!suppressAuthEvents) {
    if (response.status === 401) {
      emitAuthEvent("unauthorized", errorDetail);
    } else if (
      response.status === 403 &&
      errorCode === "PASSWORD_CHANGE_REQUIRED"
    ) {
      emitAuthEvent("password_change_required", errorDetail);
    }
  }

  throw new ApiError({
    status: response.status,
    code: errorCode,
    detail: errorDetail,
    warnings: extractWarnings(parsedBody),
    isServiceOutage,
    rawBody: parsedBody,
  });
}

export function apiGet<T>(
  path: string,
  options?: Omit<ApiRequestOptions, "method" | "body">
): Promise<T> {
  return apiRequest<T>(path, { ...options, method: "GET" });
}

export function apiPost<T>(
  path: string,
  body?: unknown,
  options?: Omit<ApiRequestOptions, "method" | "body">
): Promise<T> {
  return apiRequest<T>(path, { ...options, method: "POST", body });
}

export function apiPut<T>(
  path: string,
  body?: unknown,
  options?: Omit<ApiRequestOptions, "method" | "body">
): Promise<T> {
  return apiRequest<T>(path, { ...options, method: "PUT", body });
}

export function apiPatch<T>(
  path: string,
  body?: unknown,
  options?: Omit<ApiRequestOptions, "method" | "body">
): Promise<T> {
  return apiRequest<T>(path, { ...options, method: "PATCH", body });
}

export function apiDelete<T = void>(
  path: string,
  options?: Omit<ApiRequestOptions, "method" | "body">
): Promise<T> {
  return apiRequest<T>(path, { ...options, method: "DELETE" });
}

// =============================================================================
// Core Phase 2 API endpoints
// =============================================================================

export function checkHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiGet<HealthResponse>("/health", {
    signal,
    suppressAuthEvents: true,
  });
}

export function fetchCurrentUser(signal?: AbortSignal): Promise<CurrentUser> {
  return apiGet<CurrentUser>("/auth/me", {
    signal,
    suppressAuthEvents: true,
  });
}

export function loginWithCredentials(
  payload: LoginRequest
): Promise<CurrentUser> {
  return apiPost<CurrentUser>("/auth/login", payload, {
    suppressAuthEvents: true,
  });
}

export function logoutSession(): Promise<void> {
  return apiPost<void>("/auth/logout", undefined, {
    suppressAuthEvents: true,
  });
}

export function changeOwnPassword(
  payload: ChangePasswordRequest
): Promise<CurrentUser> {
  return apiPost<CurrentUser>("/auth/change-password", payload, {
    suppressAuthEvents: true,
  });
}

export function fetchStoreSettings(
  signal?: AbortSignal
): Promise<StoreSettingsRead> {
  return apiGet<StoreSettingsRead>("/store-settings", { signal });
}

export function updateStoreSettings(
  payload: StoreSettingsUpdate
): Promise<StoreSettingsRead> {
  return apiPut<StoreSettingsRead>("/store-settings", payload);
}

export function fetchNotifications(
  signal?: AbortSignal
): Promise<NotificationListResponse> {
  return apiGet<NotificationListResponse>("/notifications", { signal });
}

export function markNotificationRead(
  notificationId: string
): Promise<NotificationRead> {
  return apiPost<NotificationRead>(`/notifications/${notificationId}/read`);
}

export function markAllNotificationsRead(): Promise<NotificationMarkAllReadResponse> {
  return apiPost<NotificationMarkAllReadResponse>("/notifications/read-all");
}

export function fetchNotificationPreferences(
  signal?: AbortSignal
): Promise<NotificationPreferencesRead> {
  return apiGet<NotificationPreferencesRead>("/notifications/preferences", {
    signal,
  });
}

export function updateNotificationPreferences(
  payload: NotificationPreferencesUpdate
): Promise<NotificationPreferencesRead> {
  return apiPut<NotificationPreferencesRead>(
    "/notifications/preferences",
    payload
  );
}

export function fetchVapidPublicKey(
  signal?: AbortSignal
): Promise<VapidPublicKeyResponse> {
  return apiGet<VapidPublicKeyResponse>("/notifications/vapid-public-key", {
    signal,
  });
}

export function registerPushSubscription(
  payload: PushSubscriptionCreate
): Promise<PushSubscriptionCreate> {
  return apiPost<PushSubscriptionCreate>(
    "/notifications/push-subscriptions",
    payload
  );
}

export function deletePushSubscription(
  endpoint?: string | null,
  options?: { suppressAuthEvents?: boolean }
): Promise<void> {
  return apiDelete<void>("/notifications/push-subscriptions", {
    query: endpoint ? { endpoint } : undefined,
    suppressAuthEvents: options?.suppressAuthEvents,
  });
}

export function sendTestPushNotification(): Promise<TestPushResponse> {
  return apiPost<TestPushResponse>("/notifications/test-push");
}

// =============================================================================
// Employee management endpoints (US-01)
// =============================================================================

export function fetchEmployees(
  signal?: AbortSignal
): Promise<EmployeeManagerDetail[]> {
  return apiGet<EmployeeManagerDetail[]>("/employees", { signal });
}

export function fetchColleagues(
  signal?: AbortSignal
): Promise<EmployeeColleagueSummary[]> {
  return apiGet<EmployeeColleagueSummary[]>("/employees", { signal });
}

export function createEmployee(
  payload: EmployeeCreateRequest
): Promise<EmployeeCreateResponse> {
  return apiPost<EmployeeCreateResponse>("/employees", payload);
}

export function updateEmployee(
  employeeId: string,
  payload: EmployeeUpdateRequest
): Promise<EmployeeManagerDetail> {
  return apiPatch<EmployeeManagerDetail>(`/employees/${employeeId}`, payload);
}

export function deactivateEmployee(
  employeeId: string
): Promise<EmployeeManagerDetail> {
  return apiPost<EmployeeManagerDetail>(`/employees/${employeeId}/deactivate`);
}

export function reactivateEmployee(
  employeeId: string
): Promise<EmployeeManagerDetail> {
  return apiPost<EmployeeManagerDetail>(`/employees/${employeeId}/reactivate`);
}

export function deleteOrArchiveEmployee(
  employeeId: string
): Promise<EmployeeDeleteResponse> {
  return apiDelete<EmployeeDeleteResponse>(`/employees/${employeeId}`);
}

export function resetEmployeePassword(
  employeeId: string
): Promise<PasswordResetResponse> {
  return apiPost<PasswordResetResponse>(
    `/employees/${employeeId}/reset-password`
  );
}

// =============================================================================
// Planning periods & unavailability endpoints (US-03)
// =============================================================================

export function fetchPlanningPeriods(
  signal?: AbortSignal
): Promise<PlanningPeriodRead[]> {
  return apiGet<PlanningPeriodRead[]>("/planning-periods", { signal });
}

export function createPlanningPeriod(
  payload: PlanningPeriodCreate
): Promise<PlanningPeriodRead> {
  return apiPost<PlanningPeriodRead>("/planning-periods", payload);
}

export function fetchUnavailability(
  planningPeriodId?: string | null,
  signal?: AbortSignal
): Promise<UnavailabilityRead[]> {
  return apiGet<UnavailabilityRead[]>("/unavailability", {
    query: planningPeriodId
      ? { planning_period_id: planningPeriodId }
      : undefined,
    signal,
  });
}

export function createUnavailability(
  payload: UnavailabilityCreate
): Promise<UnavailabilityRead> {
  return apiPost<UnavailabilityRead>("/unavailability", payload);
}

export function updateUnavailability(
  recordId: string,
  payload: UnavailabilityUpdate
): Promise<UnavailabilityRead> {
  return apiPatch<UnavailabilityRead>(`/unavailability/${recordId}`, payload);
}

export function deleteUnavailability(recordId: string): Promise<void> {
  return apiDelete<void>(`/unavailability/${recordId}`);
}

export function fetchTeamAbsenceCalendar(
  params?: { start_date?: string; end_date?: string },
  signal?: AbortSignal
): Promise<TeamAbsenceCalendarResponse> {
  return apiGet<TeamAbsenceCalendarResponse>("/unavailability/calendar", {
    query: params,
    signal,
  });
}

export function reviewVacationWish(
  recordId: string,
  payload: UnavailabilityReviewRequest
): Promise<UnavailabilityRead> {
  return apiPost<UnavailabilityRead>(
    `/unavailability/${recordId}/review`,
    payload
  );
}

// =============================================================================
// Schedules & shifts endpoints (US-04)
// =============================================================================

export function fetchSchedules(
  signal?: AbortSignal
): Promise<ScheduleSummary[]> {
  return apiGet<ScheduleSummary[]>("/schedules", { signal });
}

export function createSchedule(
  payload: ScheduleCreate
): Promise<ScheduleSummary> {
  return apiPost<ScheduleSummary>("/schedules", payload);
}

export function fetchScheduleDetail(
  scheduleId: string,
  signal?: AbortSignal
): Promise<ScheduleDetail> {
  return apiGet<ScheduleDetail>(`/schedules/${scheduleId}`, { signal });
}

export function validateSchedule(
  scheduleId: string
): Promise<ScheduleValidateResponse> {
  return apiPost<ScheduleValidateResponse>(`/schedules/${scheduleId}/validate`);
}

export function autoFillSchedule(
  scheduleId: string,
  payload?: ScheduleAutoFillRequest
): Promise<ScheduleAutoFillResponse> {
  return apiPost<ScheduleAutoFillResponse>(
    `/schedules/${scheduleId}/auto-fill`,
    payload ?? {}
  );
}

export function publishSchedule(
  scheduleId: string,
  payload?: SchedulePublishRequest
): Promise<ScheduleSummary> {
  return apiPost<ScheduleSummary>(
    `/schedules/${scheduleId}/publish`,
    payload ?? {}
  );
}

export function fetchShiftChangeConfirmations(
  signal?: AbortSignal
): Promise<ShiftChangeConfirmationRead[]> {
  return apiGet<ShiftChangeConfirmationRead[]>("/shift-change-confirmations", {
    signal,
  });
}

export function respondToShiftChangeConfirmation(
  confirmationId: string,
  payload: ShiftChangeConfirmationRespondRequest
): Promise<ShiftChangeConfirmationRead> {
  return apiPost<ShiftChangeConfirmationRead>(
    `/shift-change-confirmations/${confirmationId}/respond`,
    payload
  );
}

export function createShift(
  scheduleId: string,
  payload: ShiftUpsertRequest
): Promise<ShiftRead> {
  return apiPost<ShiftRead>(`/schedules/${scheduleId}/shifts`, payload);
}

export function updateShift(
  shiftId: string,
  payload: ShiftUpsertRequest
): Promise<ShiftRead> {
  return apiPatch<ShiftRead>(`/shifts/${shiftId}`, payload);
}

export function deleteShift(shiftId: string): Promise<void> {
  return apiDelete<void>(`/shifts/${shiftId}`);
}

// =============================================================================
// Personal shifts & RFC 5545 .ics calendar sync endpoints (US-07)
// =============================================================================

export function fetchMyShifts(signal?: AbortSignal): Promise<ShiftRead[]> {
  return apiGet<ShiftRead[]>("/shifts/mine", { signal });
}

export function fetchCalendarToken(
  signal?: AbortSignal
): Promise<CalendarTokenResponse> {
  return apiGet<CalendarTokenResponse>("/calendar/token", { signal });
}

export function rotateCalendarToken(): Promise<CalendarTokenResponse> {
  return apiPost<CalendarTokenResponse>("/calendar/token");
}

// =============================================================================
// Shift swaps, handovers & Ledige vagter endpoints (US-10)
// =============================================================================

export function fetchOpenShifts(
  signal?: AbortSignal
): Promise<OpenShiftRead[]> {
  return apiGet<OpenShiftRead[]>("/shifts/open", { signal });
}

export function fetchEligibleColleagues(
  shiftId: string,
  counterShiftId?: string | null,
  signal?: AbortSignal
): Promise<EligibleColleagueRead[]> {
  return apiGet<EligibleColleagueRead[]>(
    `/shifts/${shiftId}/eligible-colleagues`,
    {
      query: counterShiftId ? { counter_shift_id: counterShiftId } : undefined,
      signal,
    }
  );
}

export function postShiftOpen(shiftId: string): Promise<ShiftRead> {
  return apiPost<ShiftRead>(`/shifts/${shiftId}/post-open`);
}

export function fetchSwapRequests(
  signal?: AbortSignal
): Promise<SwapRequestRead[]> {
  return apiGet<SwapRequestRead[]>("/swap-requests", { signal });
}

export function createSwapRequest(
  payload: SwapRequestCreate
): Promise<SwapRequestRead> {
  return apiPost<SwapRequestRead>("/swap-requests", payload);
}

export function respondToSwapAsColleague(
  swapId: string,
  payload: ColleagueResponseRequest
): Promise<SwapRequestRead> {
  return apiPost<SwapRequestRead>(
    `/swap-requests/${swapId}/colleague-response`,
    payload
  );
}

export function cancelSwapRequest(swapId: string): Promise<SwapRequestRead> {
  return apiPost<SwapRequestRead>(`/swap-requests/${swapId}/cancel`);
}

export function decideSwapAsManager(
  swapId: string,
  payload: SwapDecisionRequest
): Promise<SwapRequestRead> {
  return apiPost<SwapRequestRead>(
    `/swap-requests/${swapId}/manager-decision`,
    payload
  );
}

// =============================================================================
// Acute sickness reporting & manager review endpoints (US-12)
// =============================================================================

export function fetchSickReports(
  signal?: AbortSignal
): Promise<SickReportRead[]> {
  return apiGet<SickReportRead[]>("/sick-reports", { signal });
}

export function createSickReport(
  payload: SickReportCreate
): Promise<SickReportRead[]> {
  return apiPost<SickReportRead[]>("/sick-reports", payload);
}

export function reviewSickReport(
  sickReportId: string,
  payload: SickReportReviewRequest
): Promise<SickReportRead> {
  return apiPost<SickReportRead>(
    `/sick-reports/${sickReportId}/review`,
    payload
  );
}

export function releaseSickShift(
  sickReportId: string
): Promise<SickShiftReleaseResponse> {
  return apiPost<SickShiftReleaseResponse>(
    `/sick-reports/${sickReportId}/release-shift`
  );
}

// =============================================================================
// Contextual shift chat & messaging endpoints (US-14, US-16)
// =============================================================================

export function fetchChatThreads(
  signal?: AbortSignal
): Promise<ChatThreadRead[]> {
  return apiGet<ChatThreadRead[]>("/chat/threads", { signal });
}

export function openOrCreateChatThread(
  payload: ChatThreadCreate
): Promise<ChatThreadRead> {
  return apiPost<ChatThreadRead>("/chat/threads", payload);
}

export function fetchChatMessages(
  threadId: string,
  signal?: AbortSignal
): Promise<ChatMessageRead[]> {
  return apiGet<ChatMessageRead[]>(`/chat/threads/${threadId}/messages`, {
    signal,
  });
}

export function sendChatMessage(
  threadId: string,
  payload: ChatMessageCreate
): Promise<ChatMessageRead> {
  return apiPost<ChatMessageRead>(
    `/chat/threads/${threadId}/messages`,
    payload
  );
}

export function takeoverShiftFromChat(
  threadId: string
): Promise<SwapRequestRead> {
  return apiPost<SwapRequestRead>(`/chat/threads/${threadId}/takeover`);
}

// =============================================================================
// Operations announcement board & read-receipt endpoints (US-15)
// =============================================================================

export function fetchAnnouncements(
  signal?: AbortSignal
): Promise<AnnouncementRead[]> {
  return apiGet<AnnouncementRead[]>("/announcements", { signal });
}

export function createAnnouncement(
  payload: AnnouncementCreate
): Promise<AnnouncementRead> {
  return apiPost<AnnouncementRead>("/announcements", payload);
}

export function markAnnouncementRead(
  announcementId: string
): Promise<AnnouncementRead> {
  return apiPost<AnnouncementRead>(`/announcements/${announcementId}/read`);
}

// =============================================================================
// Digital time tracking & deviation endpoints (US-18)
// =============================================================================

export function fetchTimeEntries(
  period: string,
  signal?: AbortSignal
): Promise<TimeControlPeriodResponse> {
  return apiGet<TimeControlPeriodResponse>("/time-entries", {
    query: { period },
    signal,
  });
}

export function clockInTimeEntry(
  payload?: ClockInRequest
): Promise<TimeEntryRead> {
  return apiPost<TimeEntryRead>("/time-entries/clock-in", payload ?? {});
}

export function clockOutTimeEntry(
  entryId: string,
  payload?: ClockOutRequest
): Promise<TimeEntryRead> {
  return apiPost<TimeEntryRead>(
    `/time-entries/${entryId}/clock-out`,
    payload ?? {}
  );
}

export function submitTimeEntryDeviation(
  entryId: string,
  payload: DeviationSubmitRequest
): Promise<TimeEntryRead> {
  return apiPost<TimeEntryRead>(
    `/time-entries/${entryId}/deviation`,
    payload
  );
}

// =============================================================================
// Manager time control & salary.dk payroll CSV export (US-19)
// =============================================================================

export class PayrollExportBlockedApiError extends ApiError {
  readonly blockingEntries: PayrollBlockingEntry[];

  constructor(
    detail: string,
    blockingEntries: PayrollBlockingEntry[],
    code = "PAYROLL_EXPORT_BLOCKED"
  ) {
    super({ status: 409, code, detail });
    this.name = "PayrollExportBlockedApiError";
    this.blockingEntries = blockingEntries;
  }
}

export function approveOrReturnTimeEntry(
  entryId: string,
  payload: TimeEntryApproveRequest
): Promise<TimeEntryRead> {
  return apiPost<TimeEntryRead>(`/time-entries/${entryId}/approve`, payload);
}

export interface PayrollCsvDownloadResult {
  blob: Blob;
  filename: string;
  sha256: string | null;
}

export type PayrollExportSource = "approved_entries" | "schedule_preview";

export async function downloadPayrollCsv(
  period: string,
  signal?: AbortSignal,
  source: PayrollExportSource = "approved_entries"
): Promise<PayrollCsvDownloadResult> {
  const requestSeq = ++nextRequestSeq;
  const params: Record<string, string> = { period };
  if (source !== "approved_entries") {
    params.source = source;
  }
  const url = buildUrl("/payroll/export", params);
  let response: Response;
  try {
    response = await fetch(url, {
      method: "GET",
      credentials: "include",
      headers: {
        Accept: "text/csv, application/json",
      },
      signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    reportApiOutage(DEFAULT_NETWORK_ERROR_DA, 0, requestSeq);
    throw new ApiError({
      status: 0,
      code: "NETWORK_ERROR",
      detail: DEFAULT_NETWORK_ERROR_DA,
      isServiceOutage: true,
    });
  }

  if (response.ok) {
    clearApiOutage(requestSeq);
    const blob = await response.blob();
    const disposition = response.headers.get("Content-Disposition") ?? "";
    const match = /filename="?([^";\n]+)"?/i.exec(disposition);
    const filename = match?.[1] ?? `bodyshift-loengrundlag-${period}.csv`;
    const sha256 = response.headers.get("X-Payroll-SHA256");
    return { blob, filename, sha256 };
  }

  let parsed: Record<string, unknown> | null = null;
  try {
    const text = await response.text();
    if (text.trim().length > 0) {
      parsed = JSON.parse(text) as Record<string, unknown>;
    }
  } catch {
    parsed = null;
  }

  const code =
    typeof parsed?.code === "string"
      ? parsed.code
      : `HTTP_${response.status}`;
  const detail =
    typeof parsed?.detail === "string"
      ? parsed.detail
      : response.status >= 500
        ? DEFAULT_OUTAGE_MESSAGE_DA
        : DEFAULT_UNEXPECTED_ERROR_DA;

  if (response.status === 401) {
    emitAuthEvent("unauthorized", detail);
  } else if (response.status === 403 && code === "PASSWORD_CHANGE_REQUIRED") {
    emitAuthEvent("password_change_required", detail);
  }

  const isServiceOutage =
    response.status === 502 ||
    response.status === 503 ||
    response.status === 504;
  if (isServiceOutage) {
    reportApiOutage(detail, response.status, requestSeq);
  }

  if (response.status === 409 && Array.isArray(parsed?.blocking_entries)) {
    throw new PayrollExportBlockedApiError(
      detail,
      parsed.blocking_entries as PayrollBlockingEntry[],
      code
    );
  }

  throw new ApiError({
    status: response.status,
    code,
    detail,
    isServiceOutage,
    rawBody: parsed,
  });
}

// =============================================================================
// Reusable 1/2/4-week shift template endpoints (US-08)
// =============================================================================

export function fetchTemplates(
  signal?: AbortSignal
): Promise<ShiftTemplateRead[]> {
  return apiGet<ShiftTemplateRead[]>("/templates", { signal });
}

export function createTemplateFromSchedule(
  payload: ShiftTemplateCreateFromSchedule
): Promise<ShiftTemplateRead> {
  return apiPost<ShiftTemplateRead>("/templates", payload);
}

export function deleteTemplate(templateId: string): Promise<void> {
  return apiDelete<void>(`/templates/${templateId}`);
}

export function applyTemplateToDraft(
  templateId: string,
  payload: ShiftTemplateApplyRequest
): Promise<ShiftTemplateApplyResponse> {
  return apiPost<ShiftTemplateApplyResponse>(
    `/templates/${templateId}/apply`,
    payload
  );
}

// =============================================================================
// Shift checklists & handover notes endpoints (US-17, Wave 3, FR-028)
// =============================================================================

export function fetchChecklistTemplates(
  shiftTypeId: string,
  signal?: AbortSignal
): Promise<ChecklistTemplateItemRead[]> {
  return apiGet<ChecklistTemplateItemRead[]>(
    `/shift-types/${shiftTypeId}/checklist-templates`,
    { signal }
  );
}

export function replaceChecklistTemplates(
  shiftTypeId: string,
  payload: ChecklistTemplateReplaceRequest
): Promise<ChecklistTemplateItemRead[]> {
  return apiPut<ChecklistTemplateItemRead[]>(
    `/shift-types/${shiftTypeId}/checklist-templates`,
    payload
  );
}

export function fetchShiftChecklist(
  shiftId: string,
  signal?: AbortSignal
): Promise<ChecklistItemStatusRead[]> {
  return apiGet<ChecklistItemStatusRead[]>(`/shifts/${shiftId}/checklist`, {
    signal,
  });
}

export function toggleShiftChecklistItem(
  shiftId: string,
  payload: ChecklistToggleRequest
): Promise<ChecklistItemStatusRead[]> {
  return apiPost<ChecklistItemStatusRead[]>(
    `/shifts/${shiftId}/checklist`,
    payload
  );
}

export function fetchShiftHandoverNotes(
  shiftId: string,
  signal?: AbortSignal
): Promise<HandoverNoteRead[]> {
  return apiGet<HandoverNoteRead[]>(`/shifts/${shiftId}/handover-notes`, {
    signal,
  });
}

export function createShiftHandoverNote(
  shiftId: string,
  payload: HandoverNoteCreate
): Promise<HandoverNoteRead> {
  return apiPost<HandoverNoteRead>(
    `/shifts/${shiftId}/handover-notes`,
    payload
  );
}
