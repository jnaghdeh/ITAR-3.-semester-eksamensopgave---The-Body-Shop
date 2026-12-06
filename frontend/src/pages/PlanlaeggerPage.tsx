/**
 * Manager draft shift planner (`US-04`, T044; compliance & override in `US-05`, T052; publish in `US-06`).
 *
 * Implements FR-009, FR-010, FR-011, FR-012, and CHK016:
 * - Day / Week / Month views for remote draft scheduling (`KLADDE` emits zero staff notifications).
 * - Visually differentiated staffing-gap indicators pairing distinct colour + icon + Danish text
 *   for `ZERO_COVERAGE` ("Ikke dækket"), `MISSING_KEYHOLDER` ("Mangler nøglebærer"), and
 *   `SICK_UNCOVERED` ("Sygemeldt – ikke dækket") across all three views.
 * - Real-time 7-rule Danish compliance banner + live `POST /schedules/{id}/validate` check.
 * - Reusable `ComplianceWarningModal` on HTTP `409 ComplianceConflictError` with manager-only
 *   emergency override (logged immutably to `compliance_overrides`).
 * - Employee unavailability overlays directly visible on each day and inside the shift drawer.
 * - Create, edit, and delete colour-coded shifts + create new `KLADDE` schedules.
 */

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  CalendarDays,
  CalendarOff,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  FileEdit,
  Hourglass,
  KeyRound,
  Loader2,
  Megaphone,
  Plus,
  RefreshCw,
  Send,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Thermometer,
  Trash2,
  X,
} from "lucide-react";
import {
  ApiError,
  autoFillSchedule,
  createSchedule,
  createShift,
  deleteShift,
  fetchEmployees,
  fetchPlanningPeriods,
  fetchScheduleDetail,
  fetchSchedules,
  fetchSickReports,
  fetchStoreSettings,
  publishSchedule,
  releaseSickShift,
  updateShift,
  validateSchedule,
} from "../api/client";
import type {
  ComplianceWarning,
  CoverageGapRead,
  CoverageGapType,
  EmployeeManagerDetail,
  OverrideInput,
  PlanningPeriodRead,
  ScheduleAutoFillResponse,
  ScheduleAutoFillStrategy,
  ScheduleDetail,
  ScheduleSummary,
  ShiftRead,
  ShiftTypeRead,
  ShiftUpsertRequest,
  SickReportRead,
  StoreOpeningHour,
  UnavailabilityRead,
} from "../api/types";
import {
  ComplianceWarningModal,
  getComplianceRuleMeta,
} from "../components/ComplianceWarningModal";
import { ShiftCard, formatShiftTimeDa } from "../components/ShiftCard";
import { ShiftChecklistHandoverPanel } from "../components/ShiftChecklistHandoverPanel";
import { TemplateControlsPanel } from "../components/TemplateControlsPanel";
import { useNotifications } from "../context/NotificationContext";

type ViewMode = "DAY" | "WEEK" | "MONTH";

interface ShiftFormState {
  date: string;
  shift_type_id: string;
  employee_id: string;
  start_time: string;
  end_time: string;
  break_minutes: string;
  notes: string;
}

interface NewScheduleFormState {
  name: string;
  start_date: string;
  end_date: string;
  planning_period_id: string;
}

const WEEKDAY_SHORT_DA = ["Man", "Tir", "Ons", "Tor", "Fre", "Lør", "Søn"];

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

function toIsoDate(d: Date): string {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}

function parseIsoDate(dateStr: string): Date {
  const [y, m, d] = dateStr.split("-").map(Number);
  return new Date(y, m - 1, d);
}

function addDays(dateStr: string, delta: number): string {
  const d = parseIsoDate(dateStr);
  d.setDate(d.getDate() + delta);
  return toIsoDate(d);
}

function mondayOfWeek(dateStr: string): string {
  const d = parseIsoDate(dateStr);
  const isoDay = (d.getDay() + 6) % 7; // 0=Mon..6=Sun
  d.setDate(d.getDate() - isoDay);
  return toIsoDate(d);
}

function localDateTimeToIso(dateStr: string, timeStr: string): string {
  const [y, m, d] = dateStr.split("-").map(Number);
  const [hh, mm] = timeStr.split(":").map(Number);
  return new Date(y, m - 1, d, hh, mm, 0, 0).toISOString();
}

function formatDayHeadingDa(dateStr: string): string {
  return new Intl.DateTimeFormat("da-DK", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  }).format(parseIsoDate(dateStr));
}

function formatShortDateDa(dateStr: string): string {
  return new Intl.DateTimeFormat("da-DK", {
    day: "2-digit",
    month: "short",
  }).format(parseIsoDate(dateStr));
}

function formatMonthHeadingDa(dateStr: string): string {
  return new Intl.DateTimeFormat("da-DK", {
    month: "long",
    year: "numeric",
  }).format(parseIsoDate(dateStr));
}

function formatPublishedAtDa(iso: string | null): string {
  if (!iso) {
    return "";
  }
  try {
    return new Intl.DateTimeFormat("da-DK", {
      timeZone: "Europe/Copenhagen",
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    })
      .format(new Date(iso))
      .replace(".", ":");
  } catch {
    return "";
  }
}

function unavailCoversDay(rec: UnavailabilityRead, dayStr: string): boolean {
  const dayStart = new Date(
    ...((dayStr.split("-").map(Number) as [number, number, number]).map(
      (v, i) => (i === 1 ? v - 1 : v)
    ) as [number, number, number]),
    0,
    0,
    0
  ).getTime();
  const dayEnd = dayStart + 24 * 60 * 60 * 1000;
  const startMs = new Date(rec.starts_at).getTime();
  const endMs = new Date(rec.ends_at).getTime();
  return startMs < dayEnd && endMs > dayStart;
}

function gapPresentation(gapType: CoverageGapType): {
  labelDa: string;
  chipClass: string;
  Icon: typeof AlertCircle;
} {
  switch (gapType) {
    case "MISSING_KEYHOLDER":
      return {
        labelDa: "Mangler nøglebærer",
        chipClass: "border-amber-300 bg-amber-50 text-amber-950",
        Icon: KeyRound,
      };
    case "SICK_UNCOVERED":
      return {
        labelDa: "Sygemeldt – ikke dækket",
        chipClass: "border-purple-300 bg-purple-50 text-purple-950",
        Icon: AlertTriangle,
      };
    case "ZERO_COVERAGE":
    default:
      return {
        labelDa: "Ikke dækket",
        chipClass: "border-red-300 bg-red-50 text-red-900",
        Icon: AlertCircle,
      };
  }
}

function GapBadge({
  gap,
  compact = false,
}: {
  gap: CoverageGapRead;
  compact?: boolean;
}) {
  const { labelDa, chipClass, Icon } = gapPresentation(gap.gap_type);
  return (
    <span
      title={gap.reason_da}
      className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-semibold ${chipClass}`}
    >
      <Icon className="h-3 w-3 shrink-0" aria-hidden={true} />
      <span>
        {compact ? `${labelDa} ${gap.gap_start}–${gap.gap_end}` : gap.reason_da}
      </span>
    </span>
  );
}

export function PlanlaeggerPage() {
  const { subscribeWsEvent } = useNotifications();

  const [schedules, setSchedules] = useState<ScheduleSummary[]>([]);
  const [selectedScheduleId, setSelectedScheduleId] = useState<string>("");
  const [detail, setDetail] = useState<ScheduleDetail | null>(null);
  const [shiftTypes, setShiftTypes] = useState<ShiftTypeRead[]>([]);
  const [openingHours, setOpeningHours] = useState<StoreOpeningHour[]>([]);
  const [employees, setEmployees] = useState<EmployeeManagerDetail[]>([]);
  const [periods, setPeriods] = useState<PlanningPeriodRead[]>([]);
  const [sickReports, setSickReports] = useState<SickReportRead[]>([]);
  const [releasingSickId, setReleasingSickId] = useState<string | null>(null);

  const [viewMode, setViewMode] = useState<ViewMode>("WEEK");
  const [focusDate, setFocusDate] = useState<string>(() => toIsoDate(new Date()));

  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [feedbackBanner, setFeedbackBanner] = useState<string | null>(null);

  // Create draft schedule modal
  const [scheduleModalOpen, setScheduleModalOpen] = useState(false);
  const [newScheduleForm, setNewScheduleForm] = useState<NewScheduleFormState>(
    () => {
      const today = toIsoDate(new Date());
      return {
        name: "",
        start_date: today,
        end_date: addDays(today, 27),
        planning_period_id: "",
      };
    }
  );
  const [scheduleFormError, setScheduleFormError] = useState<string | null>(null);
  const [scheduleSubmitting, setScheduleSubmitting] = useState(false);

  // Shift create/edit/delete drawer
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editingShift, setEditingShift] = useState<ShiftRead | null>(null);
  const [shiftForm, setShiftForm] = useState<ShiftFormState>({
    date: toIsoDate(new Date()),
    shift_type_id: "",
    employee_id: "",
    start_time: "09:45",
    end_time: "15:45",
    break_minutes: "30",
    notes: "",
  });
  const [shiftFormError, setShiftFormError] = useState<string | null>(null);
  const [shiftSubmitting, setShiftSubmitting] = useState(false);
  const [confirmDeleteShift, setConfirmDeleteShift] = useState(false);

  // Real-time compliance validation & manager emergency-override flow (US-05, T052)
  const [validating, setValidating] = useState(false);
  const [complianceExpanded, setComplianceExpanded] = useState(false);
  const [draftSaveWarnings, setDraftSaveWarnings] = useState<
    ComplianceWarning[]
  >([]);
  const [deactivatedTemplateNotices, setDeactivatedTemplateNotices] = useState<
    string[]
  >([]);
  const [pendingComplianceOverride, setPendingComplianceOverride] = useState<{
    payload: ShiftUpsertRequest;
    editingShiftId: string | null;
    warnings: ComplianceWarning[];
  } | null>(null);
  const [overrideSubmitting, setOverrideSubmitting] = useState(false);
  const [overrideError, setOverrideError] = useState<string | null>(null);

  // One-click SSOT publish & pre-publish override flow (US-06, T058)
  const [publishing, setPublishing] = useState(false);
  const [pendingPublishOverride, setPendingPublishOverride] = useState<
    ComplianceWarning[] | null
  >(null);
  const [publishOverrideSubmitting, setPublishOverrideSubmitting] =
    useState(false);
  const [publishOverrideError, setPublishOverrideError] = useState<
    string | null
  >(null);

  // Deterministic Auto-Scheduler modal & report flow (FR-033, T148)
  const [autoFillModalOpen, setAutoFillModalOpen] = useState(false);
  const [autoFillStrategy, setAutoFillStrategy] =
    useState<ScheduleAutoFillStrategy>("FILL_GAPS");
  const [autoFilling, setAutoFilling] = useState(false);
  const [autoFillError, setAutoFillError] = useState<string | null>(null);
  const [autoFillResult, setAutoFillResult] =
    useState<ScheduleAutoFillResponse | null>(null);

  const loadBootstrap = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [schedList, settingsData, empList, periodList, sickList] =
        await Promise.all([
          fetchSchedules(signal),
          fetchStoreSettings(signal),
          fetchEmployees(signal),
          fetchPlanningPeriods(signal),
          fetchSickReports(signal),
        ]);
      setSchedules(schedList);
      setShiftTypes(settingsData.shift_types);
      setOpeningHours(settingsData.opening_hours);
      // Exclude Butikschef from default floor-worker shift-assignment list (T167)
      setEmployees(
        empList.filter((e) => e.is_active && e.role !== "BUTIKSCHEF")
      );
      setPeriods(periodList);
      setSickReports(sickList);

      if (schedList.length > 0) {
        const preferred =
          schedList.find((s) => s.status === "KLADDE") ?? schedList[0];
        setSelectedScheduleId((prev) =>
          prev && schedList.some((s) => s.id === prev) ? prev : preferred.id
        );
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setErrorMsg(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke indlæse vagtplanlæggeren."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  const loadDetail = useCallback(
    async (scheduleId: string, signal?: AbortSignal, syncFocus = false) => {
      if (!scheduleId) {
        setDetail(null);
        return;
      }
      setDetailLoading(true);
      setErrorMsg(null);
      try {
        const data = await fetchScheduleDetail(scheduleId, signal);
        setDetail(data);
        if (syncFocus) {
          setDraftSaveWarnings([]);
          setComplianceExpanded(false);
          const today = toIsoDate(new Date());
          if (today >= data.start_date && today <= data.end_date) {
            setFocusDate(today);
          } else {
            setFocusDate(data.start_date);
          }
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        setErrorMsg(
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke indlæse vagtplanens detaljer."
        );
      } finally {
        setDetailLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadBootstrap(controller.signal);
    return () => controller.abort();
  }, [loadBootstrap]);

  useEffect(() => {
    if (!selectedScheduleId) {
      return;
    }
    const controller = new AbortController();
    void loadDetail(selectedScheduleId, controller.signal, true);
    return () => controller.abort();
  }, [loadDetail, selectedScheduleId]);

  useEffect(() => {
    if (!selectedScheduleId) {
      return;
    }
    return subscribeWsEvent((envelope) => {
      if (
        envelope.event === "schedule.published" ||
        envelope.event === "shift.updated" ||
        envelope.event === "notification.created"
      ) {
        const eventScheduleId =
          typeof envelope.data?.schedule_id === "string"
            ? envelope.data.schedule_id
            : null;
        if (
          envelope.event !== "notification.created" &&
          (!eventScheduleId || eventScheduleId === selectedScheduleId)
        ) {
          void loadDetail(selectedScheduleId, undefined, false);
        }
        if (envelope.event === "schedule.published") {
          void fetchSchedules()
            .then((list) => setSchedules(list))
            .catch(() => undefined);
        }
        void fetchSickReports()
          .then((list) => setSickReports(list))
          .catch(() => undefined);
      }
    });
  }, [loadDetail, selectedScheduleId, subscribeWsEvent]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") {
        return;
      }
      if (pendingComplianceOverride || pendingPublishOverride) {
        // ComplianceWarningModal handles its own Escape dismissal.
        return;
      }
      if (drawerOpen && !shiftSubmitting) {
        setDrawerOpen(false);
        setShiftFormError(null);
        setConfirmDeleteShift(false);
      } else if (scheduleModalOpen && !scheduleSubmitting) {
        setScheduleModalOpen(false);
        setScheduleFormError(null);
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [
    drawerOpen,
    pendingComplianceOverride,
    pendingPublishOverride,
    scheduleModalOpen,
    scheduleSubmitting,
    shiftSubmitting,
  ]);

  const shiftsByDate = useMemo(() => {
    const map = new Map<string, ShiftRead[]>();
    if (!detail) {
      return map;
    }
    for (const shift of detail.shifts) {
      const list = map.get(shift.local_date) ?? [];
      list.push(shift);
      map.set(shift.local_date, list);
    }
    return map;
  }, [detail]);

  const gapsByDate = useMemo(() => {
    const map = new Map<string, CoverageGapRead[]>();
    if (!detail) {
      return map;
    }
    for (const gap of detail.coverage_gaps) {
      const list = map.get(gap.local_date) ?? [];
      list.push(gap);
      map.set(gap.local_date, list);
    }
    return map;
  }, [detail]);

  const gapCounts = useMemo(() => {
    const counts = { ZERO_COVERAGE: 0, MISSING_KEYHOLDER: 0, SICK_UNCOVERED: 0 };
    if (!detail) {
      return counts;
    }
    for (const gap of detail.coverage_gaps) {
      counts[gap.gap_type] += 1;
    }
    return counts;
  }, [detail]);

  const detailShiftsById = useMemo(
    () => new Map((detail?.shifts ?? []).map((s) => [s.id, s])),
    [detail]
  );

  const pendingSickApprovalCount = useMemo(
    () => sickReports.filter((r) => r.status === "AFVENTER_CHEF").length,
    [sickReports]
  );

  const releasableSickReportsInView = useMemo(() => {
    const now = Date.now();
    return sickReports.filter((r) => {
      if (r.status !== "GODKENDT" || r.released_as_open_at !== null) {
        return false;
      }
      const linked = detailShiftsById.get(r.shift_id);
      if (linked) {
        return (
          linked.is_sick_reported &&
          linked.open_status === "NONE" &&
          new Date(linked.ends_at).getTime() > now
        );
      }
      return true;
    });
  }, [sickReports, detailShiftsById]);

  const handleReleaseSickFromPlanner = async (report: SickReportRead) => {
    setReleasingSickId(report.id);
    setErrorMsg(null);
    try {
      const res = await releaseSickShift(report.id);
      const count = res.notified_employee_ids.length;
      setFeedbackBanner(
        count > 0
          ? `Vagten er frigivet som "Ledig grundet Sygdom", og ${count} kvalificerede kollega${count === 1 ? "" : "er"} har modtaget haste-notifikation.`
          : 'Vagten er frigivet som "Ledig grundet Sygdom". Ingen ledige kolleger opfylder alle vagtens kompetence- og arbejdstidsregler i øjeblikket.'
      );
      const [refreshedReports] = await Promise.all([
        fetchSickReports(),
        selectedScheduleId
          ? loadDetail(selectedScheduleId, undefined, false)
          : Promise.resolve(),
      ]);
      setSickReports(refreshedReports);
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke frigive sygevagten. Prøv igen om et øjeblik."
      );
    } finally {
      setReleasingSickId(null);
    }
  };

  const blockingWarnings = useMemo(
    () => (detail?.warnings ?? []).filter((w) => w.severity === "BLOCKING"),
    [detail]
  );

  const advisoryWarnings = useMemo(
    () => (detail?.warnings ?? []).filter((w) => w.severity !== "BLOCKING"),
    [detail]
  );

  const pendingConfirmationCount = useMemo(
    () =>
      (detail?.shifts ?? []).filter((s) => s.pending_confirmation_id !== null)
        .length,
    [detail]
  );

  const weekDates = useMemo(() => {
    const monday = mondayOfWeek(focusDate);
    return Array.from({ length: 7 }, (_, idx) => addDays(monday, idx));
  }, [focusDate]);

  const monthGridDates = useMemo(() => {
    const base = parseIsoDate(focusDate);
    const firstOfMonth = new Date(base.getFullYear(), base.getMonth(), 1);
    const startGrid = mondayOfWeek(toIsoDate(firstOfMonth));
    return Array.from({ length: 42 }, (_, idx) => addDays(startGrid, idx));
  }, [focusDate]);

  const stepNavigation = (direction: -1 | 1) => {
    if (viewMode === "DAY") {
      setFocusDate((prev) => addDays(prev, direction));
    } else if (viewMode === "WEEK") {
      setFocusDate((prev) => addDays(prev, direction * 7));
    } else {
      const d = parseIsoDate(focusDate);
      d.setMonth(d.getMonth() + direction, 1);
      setFocusDate(toIsoDate(d));
    }
  };

  const parseHhmmToMinutes = (hhmm: string): number => {
    const [hStr, mStr] = hhmm.split(":");
    const h = Number(hStr);
    const m = Number(mStr);
    if (Number.isNaN(h) || Number.isNaN(m)) return 600;
    return h * 60 + m;
  };

  const formatMinutesToHhmm = (totalMinutes: number): string => {
    const clamped = Math.max(0, Math.min(23 * 60 + 55, totalMinutes));
    const h = Math.floor(clamped / 60);
    const m = clamped % 60;
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
  };

  const getStoreHoursForDate = (
    dateStr?: string
  ): { opensMin: number; closesMin: number; opensHhmm: string; closesHhmm: string } => {
    if (dateStr) {
      const parts = dateStr.split("-").map(Number);
      if (parts.length === 3 && !parts.some(Number.isNaN)) {
        const [y, m, d] = parts;
        // Nytårsaftensdag (31 Dec): reduced 10:00–14:00 opening hours
        if (m === 12 && d === 31) {
          return {
            opensMin: 10 * 60,
            closesMin: 14 * 60,
            opensHhmm: "10:00",
            closesHhmm: "14:00",
          };
        }
        const jsDay = new Date(y, m - 1, d).getDay(); // 0=Sun..6=Sat
        const weekday = (jsDay + 6) % 7; // 0=Mon..6=Sun
        const configured = openingHours.find((row) => row.weekday === weekday);
        if (configured && configured.opens_at && configured.closes_at) {
          const opensHhmm = configured.opens_at.slice(0, 5);
          const closesHhmm = configured.closes_at.slice(0, 5);
          return {
            opensMin: parseHhmmToMinutes(opensHhmm),
            closesMin: parseHhmmToMinutes(closesHhmm),
            opensHhmm,
            closesHhmm,
          };
        }
        if (weekday >= 5) {
          return {
            opensMin: 10 * 60,
            closesMin: 16 * 60 + 30,
            opensHhmm: "10:00",
            closesHhmm: "16:30",
          };
        }
      }
    }
    return {
      opensMin: 10 * 60,
      closesMin: 19 * 60,
      opensHhmm: "10:00",
      closesHhmm: "19:00",
    };
  };

  const defaultShiftTimesForType = (
    shiftTypeCode?: string,
    dateStr?: string
  ): { start_time: string; end_time: string; break_minutes: string } => {
    const { opensMin, closesMin } = getStoreHoursForDate(dateStr);
    const openDuration = closesMin - opensMin;

    switch (shiftTypeCode) {
      case "AABNEVAGT": {
        const startMin = opensMin - 15;
        const endMin =
          openDuration <= 7 * 60 ? closesMin + 15 : opensMin + 5 * 60 + 45;
        const gross = endMin - startMin;
        return {
          start_time: formatMinutesToHhmm(startMin),
          end_time: formatMinutesToHhmm(endMin),
          break_minutes: gross >= 6 * 60 ? "30" : "0",
        };
      }
      case "LUKKEVAGT": {
        const endMin = closesMin + 15;
        const startMin =
          openDuration <= 7 * 60
            ? Math.max(opensMin, closesMin - 5 * 60)
            : closesMin - 5 * 60 - 45;
        const gross = endMin - startMin;
        return {
          start_time: formatMinutesToHhmm(startMin),
          end_time: formatMinutesToHhmm(endMin),
          break_minutes: gross >= 6 * 60 ? "30" : "0",
        };
      }
      case "VAREOPFYLDNING": {
        const startMin = Math.max(6 * 60, opensMin - 2 * 60);
        const endMin = opensMin + 2 * 60;
        return {
          start_time: formatMinutesToHhmm(startMin),
          end_time: formatMinutesToHhmm(endMin),
          break_minutes: "0",
        };
      }
      case "MELLEMVAGT":
      default: {
        const startMin = Math.min(opensMin + 60, Math.max(opensMin, closesMin - 4 * 60));
        const endMin = Math.min(startMin + 5 * 60, closesMin);
        const gross = endMin - startMin;
        return {
          start_time: formatMinutesToHhmm(startMin),
          end_time: formatMinutesToHhmm(endMin),
          break_minutes: gross >= 6 * 60 ? "30" : "0",
        };
      }
    }
  };

  const openCreateShiftDrawer = (dateStr: string) => {
    setEditingShift(null);
    setConfirmDeleteShift(false);
    setShiftFormError(null);
    const defaultType = shiftTypes[0];
    const defaults = defaultShiftTimesForType(defaultType?.code, dateStr);
    setShiftForm({
      date: dateStr,
      shift_type_id: defaultType?.id ?? "",
      employee_id: "",
      start_time: defaults.start_time,
      end_time: defaults.end_time,
      break_minutes: defaults.break_minutes,
      notes: "",
    });
    setDrawerOpen(true);
  };

  const openEditShiftDrawer = (shift: ShiftRead) => {
    setEditingShift(shift);
    setConfirmDeleteShift(false);
    setShiftFormError(null);
    setShiftForm({
      date: shift.local_date,
      shift_type_id: shift.shift_type_id,
      employee_id: shift.employee?.id ?? "",
      start_time: formatShiftTimeDa(shift.starts_at),
      end_time: formatShiftTimeDa(shift.ends_at),
      break_minutes: String(shift.break_minutes),
      notes: shift.notes ?? "",
    });
    setDrawerOpen(true);
  };

  const handleCreateSchedule = async (event: FormEvent) => {
    event.preventDefault();
    setScheduleFormError(null);
    if (newScheduleForm.name.trim().length < 2) {
      setScheduleFormError("Navnet på vagtplanen skal indeholde mindst 2 tegn.");
      return;
    }
    if (newScheduleForm.end_date < newScheduleForm.start_date) {
      setScheduleFormError(
        "Slutdato skal være samme dag som eller efter startdato."
      );
      return;
    }

    setScheduleSubmitting(true);
    try {
      const created = await createSchedule({
        name: newScheduleForm.name.trim(),
        start_date: newScheduleForm.start_date,
        end_date: newScheduleForm.end_date,
        planning_period_id: newScheduleForm.planning_period_id || null,
      });
      setSchedules((prev) => [created, ...prev]);
      setSelectedScheduleId(created.id);
      setScheduleModalOpen(false);
      setFeedbackBanner(
        `Vagtplankladden "${created.name}" er oprettet (skjult for medarbejdere indtil udgivelse).`
      );
    } catch (err) {
      setScheduleFormError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke oprette vagtplankladden."
      );
    } finally {
      setScheduleSubmitting(false);
    }
  };

  const handleSaveShift = async (event: FormEvent) => {
    event.preventDefault();
    if (!detail) {
      return;
    }
    setShiftFormError(null);

    const startsAtIso = localDateTimeToIso(shiftForm.date, shiftForm.start_time);
    const endsAtIso = localDateTimeToIso(shiftForm.date, shiftForm.end_time);
    const breakMins = Number(shiftForm.break_minutes);

    if (new Date(endsAtIso).getTime() <= new Date(startsAtIso).getTime()) {
      setShiftFormError("Sluttidspunktet skal ligge efter starttidspunktet.");
      return;
    }
    if (!Number.isInteger(breakMins) || breakMins < 0 || breakMins >= 240) {
      setShiftFormError("Pause skal være et helt antal minutter mellem 0 og 239.");
      return;
    }

    setShiftSubmitting(true);
    try {
      const payload: ShiftUpsertRequest = {
        shift_type_id: shiftForm.shift_type_id,
        employee_id: shiftForm.employee_id || null,
        starts_at: startsAtIso,
        ends_at: endsAtIso,
        break_minutes: breakMins,
        notes: shiftForm.notes.trim() ? shiftForm.notes.trim() : null,
      };
      let savedShift: ShiftRead;
      if (editingShift) {
        savedShift = await updateShift(editingShift.id, payload);
        setFeedbackBanner(
          detail.status === "KLADDE"
            ? "Vagten er opdateret i kladden (ingen medarbejdernotifikationer sendt)."
            : savedShift.pending_confirmation_id
              ? "Vagten er opdateret i den udgivne plan. Da varslet er under 4 uger, afventer vagten nu medarbejderens accept."
              : "Vagten er opdateret i den udgivne plan, og berørte medarbejdere har fået besked."
        );
      } else {
        savedShift = await createShift(detail.id, payload);
        setFeedbackBanner(
          detail.status === "KLADDE"
            ? "Vagten er gemt i kladden (ingen medarbejdernotifikationer sendt)."
            : "Vagten er tilføjet til den udgivne vagtplan, og medarbejderen har fået besked."
        );
      }
      setDraftSaveWarnings(savedShift.warnings ?? []);
      setDrawerOpen(false);
      setEditingShift(null);
      await loadDetail(detail.id, undefined, false);
    } catch (err) {
      if (
        err instanceof ApiError &&
        err.status === 409 &&
        err.warnings.length > 0
      ) {
        const retryPayload: ShiftUpsertRequest = {
          shift_type_id: shiftForm.shift_type_id,
          employee_id: shiftForm.employee_id || null,
          starts_at: startsAtIso,
          ends_at: endsAtIso,
          break_minutes: breakMins,
          notes: shiftForm.notes.trim() ? shiftForm.notes.trim() : null,
        };
        setOverrideError(null);
        setPendingComplianceOverride({
          payload: retryPayload,
          editingShiftId: editingShift?.id ?? null,
          warnings: err.warnings,
        });
      } else {
        setShiftFormError(
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke gemme vagten. Prøv igen."
        );
      }
    } finally {
      setShiftSubmitting(false);
    }
  };

  const handleConfirmShiftOverride = async (override: OverrideInput) => {
    if (!detail || !pendingComplianceOverride) {
      return;
    }
    setOverrideSubmitting(true);
    setOverrideError(null);
    try {
      const payloadWithOverride: ShiftUpsertRequest = {
        ...pendingComplianceOverride.payload,
        override,
      };
      const savedShift = pendingComplianceOverride.editingShiftId
        ? await updateShift(
            pendingComplianceOverride.editingShiftId,
            payloadWithOverride
          )
        : await createShift(detail.id, payloadWithOverride);

      setPendingComplianceOverride(null);
      setDrawerOpen(false);
      setEditingShift(null);
      setDraftSaveWarnings(savedShift.warnings ?? []);
      setFeedbackBanner(
        savedShift.employee
          ? "Vagten er gemt med logget nød-override. Den berørte medarbejder har fået besked om at acceptere eller afvise vagten."
          : "Vagten er gemt med logget nød-override i revisionsloggen."
      );
      await loadDetail(detail.id, undefined, false);
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 409 && err.warnings.length > 0) {
          setPendingComplianceOverride((prev) =>
            prev ? { ...prev, warnings: err.warnings } : null
          );
        }
        setOverrideError(err.detail);
      } else {
        setOverrideError("Kunne ikke gennemføre nød-override. Prøv igen.");
      }
    } finally {
      setOverrideSubmitting(false);
    }
  };

  const handleValidateSchedule = async () => {
    if (!detail) {
      return;
    }
    setValidating(true);
    setErrorMsg(null);
    try {
      const report = await validateSchedule(detail.id);
      setDetail((prev) =>
        prev && prev.id === report.schedule_id
          ? {
              ...prev,
              warnings: report.warnings,
              coverage_gaps: report.coverage_gaps,
            }
          : prev
      );
      if (report.is_valid && report.warnings.length === 0) {
        setComplianceExpanded(false);
        setFeedbackBanner(
          "Regelkontrol bestået: Alle arbejdstids- og kompetenceregler er overholdt for hele vagtplanen."
        );
      } else {
        setComplianceExpanded(true);
        const blocking = report.warnings.filter(
          (w) => w.severity === "BLOCKING"
        );
        const firstMsg = (blocking[0] ?? report.warnings[0])?.message_da ?? "";
        setFeedbackBanner(
          blocking.length > 0
            ? blocking.length === 1
              ? `Regelkontrol fandt 1 blokerende regelbrud: ${firstMsg}`
              : `Regelkontrol fandt ${blocking.length} blokerende regelbrud – bl.a.: ${firstMsg}`
            : `Regelkontrol fandt ${report.warnings.length} bemærkning(er): ${firstMsg}`
        );
      }
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke køre regelkontrol på vagtplanen."
      );
    } finally {
      setValidating(false);
    }
  };

  const applyPublishedSummary = useCallback(
    async (published: ScheduleSummary, withOverride: boolean) => {
      setSchedules((prev) =>
        prev.map((item) => (item.id === published.id ? published : item))
      );
      setDraftSaveWarnings([]);
      setComplianceExpanded(false);
      setFeedbackBanner(
        withOverride
          ? `Vagtplanen "${published.name}" er udgivet med logget nød-override som fælles sandhedskilde (SSOT). Alle medarbejdere har fået besked.`
          : `Vagtplanen "${published.name}" er nu udgivet som fælles sandhedskilde (SSOT). Alle medarbejdere har fået besked.`
      );
      await loadDetail(published.id, undefined, false);
    },
    [loadDetail]
  );

  const handleOpenAutoFillModal = () => {
    setAutoFillError(null);
    setAutoFillResult(null);
    setAutoFillStrategy("FILL_GAPS");
    setAutoFillModalOpen(true);
  };

  const handleRunAutoFill = async () => {
    if (!detail || detail.status !== "KLADDE") {
      return;
    }
    setAutoFilling(true);
    setAutoFillError(null);
    try {
      const [response] = await Promise.all([
        autoFillSchedule(detail.id, {
          strategy: autoFillStrategy,
        }),
        new Promise((resolve) => setTimeout(resolve, 1500)),
      ]);
      setDetail(response.schedule);
      setDraftSaveWarnings([]);
      setAutoFillResult(response);
      setFeedbackBanner(response.summary_da);
      if (response.unresolved_issues_da.length > 0) {
        setComplianceExpanded(true);
      } else {
        setComplianceExpanded(false);
      }
    } catch (err) {
      setAutoFillError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke køre auto-udfyldning af vagtplankladden. Prøv igen."
      );
    } finally {
      setAutoFilling(false);
    }
  };

  const handlePublishSchedule = async () => {
    if (!detail || detail.status === "UDGIVET") {
      return;
    }
    setPublishing(true);
    setErrorMsg(null);
    setPublishOverrideError(null);
    try {
      const published = await publishSchedule(detail.id);
      await applyPublishedSummary(published, false);
    } catch (err) {
      if (
        err instanceof ApiError &&
        err.status === 409 &&
        err.warnings.length > 0
      ) {
        setDetail((prev) =>
          prev && prev.id === detail.id
            ? { ...prev, warnings: err.warnings }
            : prev
        );
        setComplianceExpanded(true);
        setPendingPublishOverride(err.warnings);
      } else {
        setErrorMsg(
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke udgive vagtplanen. Prøv igen."
        );
      }
    } finally {
      setPublishing(false);
    }
  };

  const handleConfirmPublishOverride = async (override: OverrideInput) => {
    if (!detail) {
      return;
    }
    setPublishOverrideSubmitting(true);
    setPublishOverrideError(null);
    try {
      const published = await publishSchedule(detail.id, { override });
      setPendingPublishOverride(null);
      await applyPublishedSummary(published, true);
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 409 && err.warnings.length > 0) {
          setPendingPublishOverride(err.warnings);
        }
        setPublishOverrideError(err.detail);
      } else {
        setPublishOverrideError(
          "Kunne ikke udgive vagtplanen med nød-override. Prøv igen."
        );
      }
    } finally {
      setPublishOverrideSubmitting(false);
    }
  };

  const handleDeleteShift = async () => {
    if (!editingShift || !detail) {
      return;
    }
    setShiftSubmitting(true);
    setShiftFormError(null);
    try {
      await deleteShift(editingShift.id);
      setDrawerOpen(false);
      setEditingShift(null);
      setConfirmDeleteShift(false);
      setFeedbackBanner("Vagten er slettet fra vagtplanen.");
      await loadDetail(detail.id, undefined, false);
    } catch (err) {
      setShiftFormError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke slette vagten. Prøv igen."
      );
    } finally {
      setShiftSubmitting(false);
    }
  };

  const selectedEmployeeUnavailabilityOnDate = useMemo(() => {
    if (!detail || !shiftForm.employee_id) {
      return [];
    }
    return detail.unavailability.filter(
      (rec) =>
        rec.employee_id === shiftForm.employee_id &&
        unavailCoversDay(rec, shiftForm.date)
    );
  }, [detail, shiftForm.date, shiftForm.employee_id]);

  if (loading) {
    return (
      <div className="rounded-2xl border border-stone-200 bg-white p-10 text-center shadow-sm">
        <div className="mx-auto mb-3 h-7 w-7 animate-spin rounded-full border-2 border-brand-200 border-t-brand-800" />
        <p className="text-sm text-stone-600">Indlæser vagtplanlægger…</p>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      {/* Header & Schedule Switcher */}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h2 className="text-xl font-semibold text-stone-900">
            Vagtplanlægger
          </h2>
          <p className="mt-0.5 text-sm text-stone-600">
            Udarbejd vagtplaner i kladdetilstand uden at forstyrre teamet, og
            spot bemandingshuller inden for butikkens åbningstider.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/indstillinger"
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-xs font-semibold text-stone-800 hover:bg-stone-50"
          >
            <Settings className="h-4 w-4" aria-hidden={true} />
            Åbningstider
          </Link>
          <button
            type="button"
            onClick={() => {
              setScheduleFormError(null);
              setScheduleModalOpen(true);
            }}
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-brand-800 bg-white px-3.5 py-2 text-xs font-semibold text-brand-900 hover:bg-brand-50"
          >
            <FileEdit className="h-4 w-4" aria-hidden={true} />
            Ny vagtplankladde
          </button>
          {detail && (
            <button
              type="button"
              onClick={() => openCreateShiftDrawer(focusDate)}
              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl bg-brand-900 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-brand-800"
            >
              <Plus className="h-4 w-4" aria-hidden={true} />
              Tilføj vagt
            </button>
          )}
          {detail && detail.status === "KLADDE" && (
            <button
              type="button"
              disabled={autoFilling || publishing}
              onClick={handleOpenAutoFillModal}
              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-brand-700 bg-brand-50 px-3.5 py-2 text-xs font-semibold text-brand-900 shadow-sm hover:bg-brand-100 disabled:opacity-60"
            >
              <Sparkles className="h-4 w-4" aria-hidden={true} />
              Auto-udfyld kladde
            </button>
          )}
          {detail && detail.status === "KLADDE" && (
            <button
              type="button"
              disabled={publishing}
              onClick={() => void handlePublishSchedule()}
              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl bg-emerald-700 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-emerald-800 disabled:opacity-60"
            >
              <Send className="h-4 w-4" aria-hidden={true} />
              {publishing ? "Udgiver…" : "Udgiv vagtplan"}
            </button>
          )}
        </div>
      </div>

      {feedbackBanner && (
        <div
          role="status"
          className="flex items-start justify-between gap-3 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-950"
        >
          <div className="flex items-start gap-2">
            <CheckCircle2
              className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700"
              aria-hidden={true}
            />
            <span>{feedbackBanner}</span>
          </div>
          <button
            type="button"
            onClick={() => setFeedbackBanner(null)}
            aria-label="Luk bekræftelse"
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-emerald-800 hover:bg-emerald-100"
          >
            <X className="h-4 w-4" aria-hidden={true} />
          </button>
        </div>
      )}

      {draftSaveWarnings.length > 0 && (
        <div
          role="status"
          className="flex items-start justify-between gap-3 rounded-2xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950"
        >
          <div className="space-y-1">
            <p className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-amber-900">
              <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden={true} />
              Kladde-advarsler (skal være dækket inden udgivelse)
            </p>
            <ul className="space-y-0.5 text-xs leading-relaxed">
              {draftSaveWarnings.map((w, idx) => (
                <li key={`${w.rule_code}-${idx}`}>• {w.message_da}</li>
              ))}
            </ul>
          </div>
          <button
            type="button"
            onClick={() => setDraftSaveWarnings([])}
            aria-label="Luk kladde-advarsler"
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-amber-900 hover:bg-amber-100"
          >
            <X className="h-4 w-4" aria-hidden={true} />
          </button>
        </div>
      )}

      {deactivatedTemplateNotices.length > 0 && (
        <div
          role="status"
          className="flex items-start justify-between gap-3 rounded-2xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950"
        >
          <div className="space-y-1">
            <p className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-amber-900">
              <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden={true} />
              Deaktiverede medarbejdere i skabelon (oprettet som utildelte vagter)
            </p>
            <ul className="space-y-0.5 text-xs leading-relaxed">
              {deactivatedTemplateNotices.map((msg, idx) => (
                <li key={idx}>• {msg}</li>
              ))}
            </ul>
          </div>
          <button
            type="button"
            onClick={() => setDeactivatedTemplateNotices([])}
            aria-label="Luk skabelonbesked"
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-amber-900 hover:bg-amber-100"
          >
            <X className="h-4 w-4" aria-hidden={true} />
          </button>
        </div>
      )}

      {errorMsg && (
        <div
          role="alert"
          className="flex items-start justify-between gap-3 rounded-2xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-900"
        >
          <div className="flex items-start gap-2">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden={true} />
            <span>{errorMsg}</span>
          </div>
          <button
            type="button"
            onClick={() => void loadBootstrap()}
            className="inline-flex min-h-[36px] items-center gap-1 rounded-lg border border-red-300 bg-white px-2.5 text-xs font-semibold text-red-900"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden={true} />
            Prøv igen
          </button>
        </div>
      )}

      {/* Toolbar: Schedule Picker, Status Pill, View Switcher & Date Navigation */}
      {schedules.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-10 text-center">
          <CalendarDays
            className="mx-auto h-9 w-9 text-stone-400"
            aria-hidden={true}
          />
          <p className="mt-3 text-base font-semibold text-stone-900">
            Ingen vagtplaner endnu
          </p>
          <p className="mt-1 text-sm text-stone-600">
            Opret din første vagtplankladde for at begynde planlægningen.
          </p>
        </div>
      ) : (
        <>
          <div className="flex flex-col gap-3 rounded-2xl border border-stone-200 bg-white p-4 shadow-sm lg:flex-row lg:items-center lg:justify-between">
            <div className="flex flex-wrap items-center gap-2.5">
              <label htmlFor="schedule-select" className="sr-only">
                Vælg vagtplan
              </label>
              <select
                id="schedule-select"
                value={selectedScheduleId}
                onChange={(e) => setSelectedScheduleId(e.target.value)}
                className="min-h-[44px] rounded-xl border border-stone-300 bg-white px-3.5 text-sm font-semibold text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
              >
                {schedules.map((sched) => (
                  <option key={sched.id} value={sched.id}>
                    {sched.name} ({sched.status === "KLADDE" ? "Kladde" : "Udgivet"})
                  </option>
                ))}
              </select>

              {detail && (
                <span
                  className={[
                    "inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold",
                    detail.status === "KLADDE"
                      ? "border-amber-300 bg-amber-50 text-amber-950"
                      : "border-emerald-200 bg-emerald-50 text-emerald-900",
                  ].join(" ")}
                >
                  {detail.status === "KLADDE" ? (
                    <>
                      <FileEdit className="h-3.5 w-3.5" aria-hidden={true} />
                      Kladde · Ikke synlig for medarbejdere
                    </>
                  ) : (
                    <>
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden={true} />
                      Udgivet (SSOT)
                      {detail.published_at
                        ? ` · ${formatPublishedAtDa(detail.published_at)}`
                        : ""}
                    </>
                  )}
                </span>
              )}

              {detail && pendingConfirmationCount > 0 && (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-300 bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-950">
                  <Hourglass className="h-3.5 w-3.5" aria-hidden={true} />
                  {pendingConfirmationCount}{" "}
                  {pendingConfirmationCount === 1
                    ? "vagt afventer medarbejderens accept"
                    : "vagter afventer medarbejderens accept"}
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2">
              {detail && (
                <TemplateControlsPanel
                  detail={detail}
                  onFeedback={(msg) => setFeedbackBanner(msg)}
                  onApplied={(result, templateName) => {
                    setDeactivatedTemplateNotices(
                      result.deactivated_assignee_notices_da
                    );
                    setFeedbackBanner(
                      `Skabelonen “${templateName}” blev anvendt: ${result.created_shifts.length} vagt${result.created_shifts.length === 1 ? "" : "er"} oprettet i kladden (${result.warnings.length} regeladvarsler, ${result.coverage_gaps.length} bemandingshuller).`
                    );
                    void loadDetail(detail.id);
                  }}
                />
              )}

              {/* Day / Week / Month Switcher */}
              <div
                role="tablist"
                aria-label="Vælg planlægningsvisning"
                className="inline-flex rounded-xl bg-stone-100 p-1"
              >
                {(
                  [
                    { id: "DAY", label: "Dag" },
                    { id: "WEEK", label: "Uge" },
                    { id: "MONTH", label: "Måned" },
                  ] as const
                ).map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={viewMode === tab.id}
                    onClick={() => setViewMode(tab.id)}
                    className={[
                      "min-h-[38px] rounded-lg px-3 py-1 text-xs font-semibold transition",
                      viewMode === tab.id
                        ? "bg-white text-brand-900 shadow-sm"
                        : "text-stone-600 hover:text-stone-900",
                    ].join(" ")}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              {/* Date Stepper */}
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => stepNavigation(-1)}
                  aria-label="Forrige"
                  className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-stone-300 bg-white text-stone-700 hover:bg-stone-50"
                >
                  <ChevronLeft className="h-4 w-4" aria-hidden={true} />
                </button>
                <button
                  type="button"
                  onClick={() => {
                    if (detail) {
                      setFocusDate(detail.start_date);
                    }
                  }}
                  className="min-h-[40px] rounded-xl border border-stone-300 bg-white px-3 text-xs font-semibold text-stone-800 hover:bg-stone-50"
                >
                  {viewMode === "DAY"
                    ? formatShortDateDa(focusDate)
                    : viewMode === "WEEK"
                      ? `${formatShortDateDa(weekDates[0])} – ${formatShortDateDa(weekDates[6])}`
                      : formatMonthHeadingDa(focusDate)}
                </button>
                <button
                  type="button"
                  onClick={() => stepNavigation(1)}
                  aria-label="Næste"
                  className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-stone-300 bg-white text-stone-700 hover:bg-stone-50"
                >
                  <ChevronRight className="h-4 w-4" aria-hidden={true} />
                </button>
              </div>
            </div>
          </div>

          {/* Urgent Manager "Akut sygdom" Banner with 1-Click "Frigiv akut vagt" (US-13, FR-023) */}
          {(releasableSickReportsInView.length > 0 ||
            pendingSickApprovalCount > 0) && (
            <section
              aria-label="Akut sygdom – frigiv ledige sygevagter"
              className="rounded-2xl border-2 border-red-300 bg-red-50/90 p-4 shadow-sm"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="flex items-start gap-2.5">
                  <div className="mt-0.5 inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-red-600 text-white">
                    <Thermometer className="h-5 w-5" aria-hidden={true} />
                  </div>
                  <div>
                    <h3 className="text-sm font-bold text-red-950">
                      Akut sygdom – vagter mangler dækning
                    </h3>
                    <p className="mt-0.5 text-xs text-red-900">
                      Frigiv godkendte sygevagter med ét klik som{" "}
                      <strong>&ldquo;Ledig grundet Sygdom&rdquo;</strong> til
                      kvalificerede, ledige kolleger.
                    </p>
                  </div>
                </div>
                {pendingSickApprovalCount > 0 && (
                  <Link
                    to="/utilgaengelighed"
                    className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-amber-400 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-950 hover:bg-amber-100"
                  >
                    <Hourglass className="h-3.5 w-3.5" aria-hidden={true} />
                    {pendingSickApprovalCount} sygemelding
                    {pendingSickApprovalCount === 1 ? "" : "er"} afventer
                    godkendelse
                  </Link>
                )}
              </div>

              {releasableSickReportsInView.length > 0 && (
                <ul className="mt-3 space-y-2">
                  {releasableSickReportsInView.map((report) => {
                    const linked = detailShiftsById.get(report.shift_id);
                    const isReleasing = releasingSickId === report.id;
                    return (
                      <li
                        key={report.id}
                        className="flex flex-col gap-2.5 rounded-xl border border-red-200 bg-white p-3 sm:flex-row sm:items-center sm:justify-between"
                      >
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="inline-flex items-center gap-1 rounded-full border border-red-300 bg-red-100 px-2 py-0.5 text-[11px] font-semibold text-red-900">
                              <AlertTriangle
                                className="h-3 w-3"
                                aria-hidden={true}
                              />
                              Sygemeldt – klar til frigivelse
                            </span>
                            {report.employee_name && (
                              <span className="text-xs font-semibold text-stone-900">
                                {report.employee_name}
                              </span>
                            )}
                          </div>
                          {linked ? (
                            <p className="mt-1 text-xs font-medium text-stone-800">
                              {formatShortDateDa(linked.local_date)} ·{" "}
                              {formatShiftTimeDa(linked.starts_at)}–
                              {formatShiftTimeDa(linked.ends_at)} ·{" "}
                              {linked.shift_type_name_da}
                            </p>
                          ) : (
                            <p className="mt-1 text-xs text-stone-600">
                              Godkendt sygevagt i udgivet vagtplan (
                              {report.shift_id.slice(0, 8)}…)
                            </p>
                          )}
                        </div>
                        <button
                          type="button"
                          disabled={isReleasing}
                          onClick={() =>
                            void handleReleaseSickFromPlanner(report)
                          }
                          className="inline-flex min-h-[44px] shrink-0 items-center justify-center gap-1.5 rounded-xl bg-red-600 px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-red-700 disabled:opacity-60"
                        >
                          <Megaphone className="h-4 w-4" aria-hidden={true} />
                          {isReleasing ? "Frigiver…" : "Frigiv akut vagt"}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          )}

          {/* Gap Summary Legend (FR-010: three distinct gap types) */}
          {detail && (
            <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-stone-200 bg-white px-4 py-3 text-xs shadow-sm">
              <span className="font-semibold text-stone-700">
                Bemandingshuller i perioden:
              </span>
              <span className="inline-flex items-center gap-1 rounded-full border border-red-300 bg-red-50 px-2.5 py-0.5 font-semibold text-red-900">
                <AlertCircle className="h-3.5 w-3.5" aria-hidden={true} />
                Ikke dækket: {gapCounts.ZERO_COVERAGE}
              </span>
              <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 font-semibold text-amber-950">
                <KeyRound className="h-3.5 w-3.5" aria-hidden={true} />
                Mangler nøglebærer: {gapCounts.MISSING_KEYHOLDER}
              </span>
              <span className="inline-flex items-center gap-1 rounded-full border border-purple-300 bg-purple-50 px-2.5 py-0.5 font-semibold text-purple-950">
                <AlertTriangle className="h-3.5 w-3.5" aria-hidden={true} />
                Sygemeldt – ikke dækket: {gapCounts.SICK_UNCOVERED}
              </span>
            </div>
          )}

          {/* Real-Time Labour-Law & Competency Validation Banner (US-05, FR-011) */}
          {detail && (
            <div
              className={[
                "rounded-2xl border px-4 py-3 shadow-sm",
                blockingWarnings.length > 0
                  ? "border-red-200 bg-red-50/70"
                  : advisoryWarnings.length > 0
                    ? "border-amber-200 bg-amber-50/70"
                    : "border-emerald-200 bg-emerald-50/70",
              ].join(" ")}
            >
              <div className="flex flex-wrap items-center justify-between gap-2.5">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  {blockingWarnings.length > 0 ? (
                    <>
                      <ShieldAlert
                        className="h-4 w-4 shrink-0 text-red-800"
                        aria-hidden={true}
                      />
                      <span className="font-semibold text-red-950">
                        Regelkontrol: {blockingWarnings.length} blokerende{" "}
                        {blockingWarnings.length === 1
                          ? "regelbrud"
                          : "regelbrud"}
                      </span>
                      {advisoryWarnings.length > 0 && (
                        <span className="rounded-full bg-amber-100 px-2 py-0.5 font-semibold text-amber-950">
                          + {advisoryWarnings.length}{" "}
                          {advisoryWarnings.length === 1
                            ? "advarsel"
                            : "advarsler"}
                        </span>
                      )}
                    </>
                  ) : advisoryWarnings.length > 0 ? (
                    <>
                      <AlertTriangle
                        className="h-4 w-4 shrink-0 text-amber-800"
                        aria-hidden={true}
                      />
                      <span className="font-semibold text-amber-950">
                        Regelkontrol: {advisoryWarnings.length}{" "}
                        {advisoryWarnings.length === 1
                          ? "bemærkning"
                          : "bemærkninger"}
                      </span>
                    </>
                  ) : (
                    <>
                      <ShieldCheck
                        className="h-4 w-4 shrink-0 text-emerald-700"
                        aria-hidden={true}
                      />
                      <span className="font-semibold text-emerald-950">
                        {detail.status === "KLADDE"
                          ? "Klar til udgivelse: Alle arbejdstids- og kompetenceregler er overholdt"
                          : "Regelkontrol: Alle arbejdstids- og kompetenceregler er overholdt"}
                      </span>
                    </>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {detail.warnings.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setComplianceExpanded((prev) => !prev)}
                      aria-expanded={complianceExpanded}
                      className="inline-flex min-h-[36px] items-center gap-1 rounded-xl border border-stone-300 bg-white px-3 text-xs font-semibold text-stone-800 hover:bg-stone-50"
                    >
                      {complianceExpanded ? (
                        <>
                          Skjul detaljer
                          <ChevronUp className="h-3.5 w-3.5" aria-hidden={true} />
                        </>
                      ) : (
                        <>
                          Vis detaljer ({detail.warnings.length})
                          <ChevronDown
                            className="h-3.5 w-3.5"
                            aria-hidden={true}
                          />
                        </>
                      )}
                    </button>
                  )}

                  <button
                    type="button"
                    disabled={validating}
                    onClick={() => void handleValidateSchedule()}
                    className="inline-flex min-h-[36px] items-center gap-1.5 rounded-xl border border-brand-800 bg-white px-3 text-xs font-semibold text-brand-900 hover:bg-brand-50 disabled:opacity-60"
                  >
                    <ShieldCheck className="h-3.5 w-3.5" aria-hidden={true} />
                    {validating ? "Kontrollerer…" : "Kontrollér regler"}
                  </button>
                </div>
              </div>

              {complianceExpanded && detail.warnings.length > 0 && (
                <ul className="mt-3 space-y-2 border-t border-stone-200/80 pt-3">
                  {detail.warnings.map((warn, idx) => {
                    const { labelDa, Icon } = getComplianceRuleMeta(
                      warn.rule_code
                    );
                    const isBlocking = warn.severity === "BLOCKING";
                    return (
                      <li
                        key={`${warn.rule_code}-${warn.local_date ?? "none"}-${idx}`}
                        className={[
                          "flex flex-col justify-between gap-2 rounded-xl border bg-white px-3 py-2.5 text-xs sm:flex-row sm:items-center",
                          isBlocking ? "border-red-200" : "border-amber-200",
                        ].join(" ")}
                      >
                        <div className="space-y-0.5">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span
                              className={[
                                "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold",
                                isBlocking
                                  ? "bg-red-100 text-red-900"
                                  : "bg-amber-100 text-amber-950",
                              ].join(" ")}
                            >
                              <Icon className="h-3 w-3" aria-hidden={true} />
                              {labelDa}
                            </span>
                            <span className="text-[11px] font-medium text-stone-500">
                              {isBlocking
                                ? warn.can_override
                                  ? "Blokerende"
                                  : "Blokerende · Kan ikke tilsidesættes"
                                : "Advarsel"}
                            </span>
                          </div>
                          <p className="text-stone-800">{warn.message_da}</p>
                        </div>

                        {warn.local_date && (
                          <button
                            type="button"
                            onClick={() => {
                              setFocusDate(warn.local_date as string);
                              setViewMode("DAY");
                            }}
                            className="inline-flex min-h-[36px] shrink-0 items-center justify-center rounded-lg border border-stone-300 bg-stone-50 px-2.5 text-[11px] font-semibold text-stone-800 hover:bg-stone-100"
                          >
                            Gå til {formatShortDateDa(warn.local_date)}
                          </button>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          )}

          {/* Active View Canvas */}
          {detailLoading || !detail ? (
            <div className="rounded-2xl border border-stone-200 bg-white p-10 text-center shadow-sm">
              <div className="mx-auto mb-3 h-7 w-7 animate-spin rounded-full border-2 border-brand-200 border-t-brand-800" />
              <p className="text-sm text-stone-600">Indlæser vagter…</p>
            </div>
          ) : viewMode === "DAY" ? (
            /* DAY VIEW */
            <section className="space-y-4 rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-100 pb-3">
                <h3 className="text-base font-semibold capitalize text-stone-900">
                  {formatDayHeadingDa(focusDate)}
                </h3>
                <button
                  type="button"
                  onClick={() => openCreateShiftDrawer(focusDate)}
                  className="inline-flex min-h-[40px] items-center gap-1.5 rounded-xl bg-brand-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-brand-800"
                >
                  <Plus className="h-3.5 w-3.5" aria-hidden={true} />
                  Tilføj vagt denne dag
                </button>
              </div>

              {/* Exact Gap Intervals for Day */}
              {(gapsByDate.get(focusDate) ?? []).length > 0 && (
                <div className="space-y-2 rounded-xl border border-stone-200 bg-stone-50 p-3.5">
                  <p className="text-xs font-semibold uppercase tracking-wide text-stone-600">
                    Bemandingshuller inden for åbningstid
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {(gapsByDate.get(focusDate) ?? []).map((gap, idx) => (
                      <GapBadge key={`${gap.gap_type}-${idx}`} gap={gap} />
                    ))}
                  </div>
                </div>
              )}

              {/* Employee Unavailability Overlay for Day */}
              {(() => {
                const dayUnavail = detail.unavailability.filter((rec) =>
                  unavailCoversDay(rec, focusDate)
                );
                if (dayUnavail.length === 0) {
                  return null;
                }
                return (
                  <div className="space-y-1.5 rounded-xl border border-sky-200 bg-sky-50/70 p-3.5">
                    <p className="flex items-center gap-1.5 text-xs font-semibold text-sky-950">
                      <CalendarOff className="h-3.5 w-3.5" aria-hidden={true} />
                      Indmeldt utilgængelighed / ferieønsker denne dag
                    </p>
                    <ul className="space-y-1 text-xs text-sky-900">
                      {dayUnavail.map((u) => (
                        <li key={u.id}>
                          <span className="font-semibold">
                            {u.employee_name ?? "Medarbejder"}
                          </span>{" "}
                          ({u.record_type === "FERIEOENSKE" ? "Ferieønske" : "Utilgængelig"}
                          {u.note ? ` · ${u.note}` : ""})
                        </li>
                      ))}
                    </ul>
                  </div>
                );
              })()}

              {/* Shifts List */}
              {(shiftsByDate.get(focusDate) ?? []).length === 0 ? (
                <p className="py-6 text-center text-sm text-stone-500">
                  Ingen planlagte vagter på denne dag endnu.
                </p>
              ) : (
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  {(shiftsByDate.get(focusDate) ?? []).map((shift) => (
                    <ShiftCard
                      key={shift.id}
                      shift={shift}
                      onClick={openEditShiftDrawer}
                    />
                  ))}
                </div>
              )}
            </section>
          ) : viewMode === "WEEK" ? (
            /* WEEK VIEW */
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-7">
              {weekDates.map((dayStr, idx) => {
                const dayShifts = shiftsByDate.get(dayStr) ?? [];
                const dayGaps = gapsByDate.get(dayStr) ?? [];
                const dayUnavail = detail.unavailability.filter((rec) =>
                  unavailCoversDay(rec, dayStr)
                );
                const inSchedule =
                  dayStr >= detail.start_date && dayStr <= detail.end_date;

                return (
                  <section
                    key={dayStr}
                    className={[
                      "flex flex-col rounded-2xl border p-3 shadow-sm",
                      inSchedule
                        ? "border-stone-200 bg-white"
                        : "border-dashed border-stone-200 bg-stone-50/60 opacity-75",
                    ].join(" ")}
                  >
                    <div className="mb-2.5 flex items-center justify-between border-b border-stone-100 pb-2">
                      <button
                        type="button"
                        onClick={() => {
                          setFocusDate(dayStr);
                          setViewMode("DAY");
                        }}
                        className="text-left hover:text-brand-800"
                      >
                        <p className="text-xs font-semibold uppercase text-stone-500">
                          {WEEKDAY_SHORT_DA[idx]}
                        </p>
                        <p className="text-sm font-semibold text-stone-900">
                          {formatShortDateDa(dayStr)}
                        </p>
                      </button>

                      <button
                        type="button"
                        onClick={() => openCreateShiftDrawer(dayStr)}
                        aria-label={`Tilføj vagt ${dayStr}`}
                        className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-stone-200 text-stone-700 hover:border-brand-400 hover:bg-brand-50 hover:text-brand-900"
                      >
                        <Plus className="h-4 w-4" aria-hidden={true} />
                      </button>
                    </div>

                    {dayGaps.length > 0 && (
                      <div className="mb-2 flex flex-col gap-1">
                        {dayGaps.map((gap, gIdx) => (
                          <GapBadge
                            key={`${gap.gap_type}-${gIdx}`}
                            gap={gap}
                            compact={true}
                          />
                        ))}
                      </div>
                    )}

                    {dayUnavail.length > 0 && (
                      <div className="mb-2 space-y-1">
                        {dayUnavail.map((u) => (
                          <div
                            key={u.id}
                            title={u.note ?? undefined}
                            className="flex items-center gap-1 rounded-lg border border-sky-200 bg-sky-50 px-2 py-1 text-[11px] font-medium text-sky-900"
                          >
                            <CalendarOff
                              className="h-3 w-3 shrink-0"
                              aria-hidden={true}
                            />
                            <span className="truncate">
                              {u.employee_name?.split(" ")[0] ?? "Ansat"}:{" "}
                              {u.record_type === "FERIEOENSKE"
                                ? "Ferieønske"
                                : "Utilg."}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}

                    <div className="flex-1 space-y-2">
                      {dayShifts.length === 0 ? (
                        <p className="py-3 text-center text-xs text-stone-400">
                          Ingen vagter
                        </p>
                      ) : (
                        dayShifts.map((shift) => (
                          <ShiftCard
                            key={shift.id}
                            shift={shift}
                            compact={true}
                            onClick={openEditShiftDrawer}
                          />
                        ))
                      )}
                    </div>
                  </section>
                );
              })}
            </div>
          ) : (
            /* MONTH VIEW */
            <div className="overflow-hidden rounded-2xl border border-stone-200 bg-white shadow-sm">
              <div className="grid grid-cols-7 border-b border-stone-200 bg-stone-50 text-center text-xs font-semibold uppercase text-stone-600">
                {WEEKDAY_SHORT_DA.map((dayName) => (
                  <div key={dayName} className="py-2.5">
                    {dayName}
                  </div>
                ))}
              </div>
              <div className="grid grid-cols-7 divide-x divide-y divide-stone-100">
                {monthGridDates.map((dayStr) => {
                  const dObj = parseIsoDate(dayStr);
                  const focusMonth = parseIsoDate(focusDate).getMonth();
                  const isCurrentMonth = dObj.getMonth() === focusMonth;
                  const dayShifts = shiftsByDate.get(dayStr) ?? [];
                  const dayGaps = gapsByDate.get(dayStr) ?? [];
                  const zeroCount = dayGaps.filter(
                    (g) => g.gap_type === "ZERO_COVERAGE"
                  ).length;
                  const keyCount = dayGaps.filter(
                    (g) => g.gap_type === "MISSING_KEYHOLDER"
                  ).length;
                  const sickCount = dayGaps.filter(
                    (g) => g.gap_type === "SICK_UNCOVERED"
                  ).length;
                  const pendingAcceptCount = dayShifts.filter(
                    (s) => s.pending_confirmation_id !== null
                  ).length;

                  return (
                    <button
                      key={dayStr}
                      type="button"
                      onClick={() => {
                        setFocusDate(dayStr);
                        setViewMode("DAY");
                      }}
                      className={[
                        "flex min-h-[92px] flex-col items-start justify-between p-2 text-left transition hover:bg-brand-50/40",
                        isCurrentMonth ? "bg-white" : "bg-stone-50/70 text-stone-400",
                      ].join(" ")}
                    >
                      <span className="text-xs font-semibold">
                        {dObj.getDate()}
                      </span>

                      <div className="mt-1 flex w-full flex-col gap-1">
                        {dayShifts.length > 0 && (
                          <span className="inline-block rounded-md bg-brand-50 px-1.5 py-0.5 text-[10px] font-semibold text-brand-900">
                            {dayShifts.length}{" "}
                            {dayShifts.length === 1 ? "vagt" : "vagter"}
                          </span>
                        )}

                        <div className="flex flex-wrap gap-1">
                          {zeroCount > 0 && (
                            <span
                              title={dayGaps
                                .filter((g) => g.gap_type === "ZERO_COVERAGE")
                                .map((g) => g.reason_da)
                                .join(", ")}
                              className="inline-flex items-center gap-0.5 rounded bg-red-100 px-1.5 py-0.5 text-[10px] font-semibold text-red-900"
                            >
                              <AlertCircle className="h-2.5 w-2.5" aria-hidden={true} />
                              {zeroCount}
                            </span>
                          )}
                          {keyCount > 0 && (
                            <span
                              title={dayGaps
                                .filter((g) => g.gap_type === "MISSING_KEYHOLDER")
                                .map((g) => g.reason_da)
                                .join(", ")}
                              className="inline-flex items-center gap-0.5 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-950"
                            >
                              <KeyRound className="h-2.5 w-2.5" aria-hidden={true} />
                              {keyCount}
                            </span>
                          )}
                          {sickCount > 0 && (
                            <span
                              title={dayGaps
                                .filter((g) => g.gap_type === "SICK_UNCOVERED")
                                .map((g) => g.reason_da)
                                .join(", ")}
                              className="inline-flex items-center gap-0.5 rounded bg-purple-100 px-1.5 py-0.5 text-[10px] font-semibold text-purple-950"
                            >
                              <AlertTriangle className="h-2.5 w-2.5" aria-hidden={true} />
                              {sickCount}
                            </span>
                          )}
                          {pendingAcceptCount > 0 && (
                            <span
                              title="Afventer medarbejderens accept"
                              className="inline-flex items-center gap-0.5 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-950"
                            >
                              <Hourglass className="h-2.5 w-2.5" aria-hidden={true} />
                              {pendingAcceptCount}
                            </span>
                          )}
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </>
      )}

      {/* New Draft Schedule Modal */}
      {scheduleModalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="new-schedule-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          <div
            className="fixed inset-0 bg-stone-950/50"
            onClick={() => {
              if (!scheduleSubmitting) {
                setScheduleModalOpen(false);
                setScheduleFormError(null);
              }
            }}
          />
          <div className="relative w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3
                  id="new-schedule-modal-title"
                  className="text-lg font-semibold text-stone-900"
                >
                  Opret ny vagtplankladde
                </h3>
                <p className="mt-1 text-xs text-stone-600">
                  Kladden er kun synlig for dig og sender ingen notifikationer
                  til teamet, før du udgiver den.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setScheduleModalOpen(false)}
                aria-label="Luk"
                className="inline-flex h-10 w-10 items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100"
              >
                <X className="h-5 w-5" aria-hidden={true} />
              </button>
            </div>

            {scheduleFormError && (
              <div
                role="alert"
                className="mt-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 text-sm text-red-900"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden={true} />
                <span>{scheduleFormError}</span>
              </div>
            )}

            <form onSubmit={handleCreateSchedule} className="mt-4 space-y-4">
              <div>
                <label
                  htmlFor="sched-name"
                  className="block text-sm font-medium text-stone-800"
                >
                  Navn på vagtplan
                </label>
                <input
                  id="sched-name"
                  type="text"
                  required
                  minLength={2}
                  value={newScheduleForm.name}
                  onChange={(e) =>
                    setNewScheduleForm((prev) => ({
                      ...prev,
                      name: e.target.value,
                    }))
                  }
                  placeholder="Fx Vagtplan Februar 2027"
                  className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3.5 text-sm text-stone-900"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label
                    htmlFor="sched-start"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Startdato
                  </label>
                  <input
                    id="sched-start"
                    type="date"
                    required
                    value={newScheduleForm.start_date}
                    onChange={(e) =>
                      setNewScheduleForm((prev) => ({
                        ...prev,
                        start_date: e.target.value,
                      }))
                    }
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3 text-sm text-stone-900"
                  />
                </div>
                <div>
                  <label
                    htmlFor="sched-end"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Slutdato
                  </label>
                  <input
                    id="sched-end"
                    type="date"
                    required
                    value={newScheduleForm.end_date}
                    onChange={(e) =>
                      setNewScheduleForm((prev) => ({
                        ...prev,
                        end_date: e.target.value,
                      }))
                    }
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3 text-sm text-stone-900"
                  />
                </div>
              </div>

              {periods.length > 0 && (
                <div>
                  <label
                    htmlFor="sched-period"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Tilknyt planlægningsperiode (valgfrit)
                  </label>
                  <select
                    id="sched-period"
                    value={newScheduleForm.planning_period_id}
                    onChange={(e) =>
                      setNewScheduleForm((prev) => ({
                        ...prev,
                        planning_period_id: e.target.value,
                      }))
                    }
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3 text-sm text-stone-900"
                  >
                    <option value="">Ingen valgt</option>
                    {periods.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({p.start_date} – {p.end_date})
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setScheduleModalOpen(false)}
                  className="min-h-[44px] rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700"
                >
                  Annullér
                </button>
                <button
                  type="submit"
                  disabled={scheduleSubmitting}
                  className="min-h-[44px] rounded-xl bg-brand-900 px-5 py-2 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-60"
                >
                  {scheduleSubmitting ? "Opretter…" : "Opret kladde"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Shift Create / Edit / Delete Drawer */}
      {drawerOpen && detail && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="shift-drawer-title"
          className="fixed inset-0 z-50 flex justify-end"
        >
          <div
            className="fixed inset-0 bg-stone-950/50"
            onClick={() => {
              if (!shiftSubmitting) {
                setDrawerOpen(false);
                setShiftFormError(null);
                setConfirmDeleteShift(false);
              }
            }}
          />
          <div className="relative flex h-full w-full max-w-md flex-col overflow-y-auto bg-white p-6 shadow-2xl">
            <div className="flex items-start justify-between gap-2 border-b border-stone-100 pb-4">
              <div>
                <h3
                  id="shift-drawer-title"
                  className="text-lg font-semibold text-stone-900"
                >
                  {editingShift ? "Redigér vagt" : "Opret ny vagt"}
                </h3>
                <p className="mt-0.5 text-xs text-stone-600">{detail.name}</p>
              </div>
              <button
                type="button"
                onClick={() => {
                  setDrawerOpen(false);
                  setConfirmDeleteShift(false);
                }}
                aria-label="Luk vagtskuffe"
                className="inline-flex h-10 w-10 items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100"
              >
                <X className="h-5 w-5" aria-hidden={true} />
              </button>
            </div>

            {editingShift?.pending_confirmation_id && (
              <div
                role="status"
                className="mt-4 flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-3 text-xs text-amber-950"
              >
                <Hourglass className="mt-0.5 h-4 w-4 shrink-0" aria-hidden={true} />
                <span>
                  Denne vagt <strong>afventer medarbejderens accept</strong>{" "}
                  efter nød-override eller varselsændring (&lt; 4 uger).
                </span>
              </div>
            )}

            {shiftFormError && (
              <div
                role="alert"
                className="mt-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 text-sm text-red-900"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden={true} />
                <span>{shiftFormError}</span>
              </div>
            )}

            <form onSubmit={handleSaveShift} className="mt-5 flex-1 space-y-4">
              <div>
                <label
                  htmlFor="shift-date"
                  className="block text-sm font-medium text-stone-800"
                >
                  Dato
                </label>
                <input
                  id="shift-date"
                  type="date"
                  required
                  value={shiftForm.date}
                  onChange={(e) => {
                    const nextDate = e.target.value;
                    setShiftForm((prev) => {
                      if (editingShift) {
                        return { ...prev, date: nextDate };
                      }
                      const chosen = shiftTypes.find(
                        (st) => st.id === prev.shift_type_id
                      );
                      const defaults = defaultShiftTimesForType(
                        chosen?.code,
                        nextDate
                      );
                      return {
                        ...prev,
                        date: nextDate,
                        start_time: defaults.start_time,
                        end_time: defaults.end_time,
                        break_minutes: defaults.break_minutes,
                      };
                    });
                  }}
                  className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3.5 text-sm text-stone-900"
                />
              </div>

              <div>
                <label
                  htmlFor="shift-type"
                  className="block text-sm font-medium text-stone-800"
                >
                  Vagttype
                </label>
                <select
                  id="shift-type"
                  required
                  value={shiftForm.shift_type_id}
                  onChange={(e) => {
                    const nextId = e.target.value;
                    const chosen = shiftTypes.find((st) => st.id === nextId);
                    setShiftForm((prev) => {
                      if (editingShift) {
                        return { ...prev, shift_type_id: nextId };
                      }
                      const defaults = defaultShiftTimesForType(
                        chosen?.code,
                        prev.date
                      );
                      return {
                        ...prev,
                        shift_type_id: nextId,
                        start_time: defaults.start_time,
                        end_time: defaults.end_time,
                        break_minutes: defaults.break_minutes,
                      };
                    });
                  }}
                  className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3.5 text-sm text-stone-900"
                >
                  {shiftTypes.map((st) => (
                    <option key={st.id} value={st.id}>
                      {st.name_da}
                    </option>
                  ))}
                </select>
                {(() => {
                  const chosen = shiftTypes.find(
                    (st) => st.id === shiftForm.shift_type_id
                  );
                  const hours = getStoreHoursForDate(shiftForm.date);
                  if (chosen?.code === "AABNEVAGT") {
                    const recStart = formatMinutesToHhmm(hours.opensMin - 15);
                    return (
                      <p className="mt-1 text-xs text-stone-500">
                        Åbnevagt skal starte senest ved butikkens åbningstid kl.{" "}
                        {hours.opensHhmm} (anbefalet mødetid kl. {recStart} til
                        klargøring og kasse).
                      </p>
                    );
                  }
                  if (chosen?.code === "LUKKEVAGT") {
                    const recEnd = formatMinutesToHhmm(hours.closesMin + 15);
                    return (
                      <p className="mt-1 text-xs text-stone-500">
                        Lukkevagt skal slutte tidligst ved butikkens lukketid
                        kl. {hours.closesHhmm} (anbefalet sluttid kl. {recEnd}).
                      </p>
                    );
                  }
                  return null;
                })()}
              </div>

              <div>
                <label
                  htmlFor="shift-employee"
                  className="block text-sm font-medium text-stone-800"
                >
                  Medarbejder
                </label>
                <select
                  id="shift-employee"
                  value={shiftForm.employee_id}
                  onChange={(e) =>
                    setShiftForm((prev) => ({
                      ...prev,
                      employee_id: e.target.value,
                    }))
                  }
                  className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3.5 text-sm text-stone-900"
                >
                  <option value="">Ikke tildelt (ledig / ikke dækket)</option>
                  {editingShift?.employee &&
                    !employees.some((e) => e.id === editingShift.employee!.id) && (
                      <option value={editingShift.employee.id}>
                        {editingShift.employee.full_name} (Butikschef – nuværende tildeling)
                      </option>
                    )}
                  {employees.map((emp) => (
                    <option key={emp.id} value={emp.id}>
                      {emp.full_name}
                      {emp.competencies.includes("AABNE_LUKKEANSVARLIG")
                        ? " · Nøglebærer"
                        : emp.competencies.includes("NYANSAT")
                          ? " · Nyansat"
                          : ""}
                    </option>
                  ))}
                </select>

                {selectedEmployeeUnavailabilityOnDate.length > 0 && (
                  <div className="mt-2 flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 p-2.5 text-xs text-amber-950">
                    <CalendarOff
                      className="mt-0.5 h-4 w-4 shrink-0 text-amber-800"
                      aria-hidden={true}
                    />
                    <div>
                      <p className="font-semibold">
                        Bemærk: Medarbejderen har registreret fravær denne dag
                      </p>
                      {selectedEmployeeUnavailabilityOnDate.map((u) => (
                        <p key={u.id} className="mt-0.5">
                          {u.record_type === "FERIEOENSKE"
                            ? "Ferieønske"
                            : "Utilgængelighed"}
                          {u.note ? ` – ${u.note}` : ""}
                        </p>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label
                    htmlFor="shift-start"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Starttid
                  </label>
                  <input
                    id="shift-start"
                    type="time"
                    required
                    value={shiftForm.start_time}
                    onChange={(e) =>
                      setShiftForm((prev) => ({
                        ...prev,
                        start_time: e.target.value,
                      }))
                    }
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3 text-sm text-stone-900"
                  />
                </div>
                <div>
                  <label
                    htmlFor="shift-end"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Sluttid
                  </label>
                  <input
                    id="shift-end"
                    type="time"
                    required
                    value={shiftForm.end_time}
                    onChange={(e) =>
                      setShiftForm((prev) => ({
                        ...prev,
                        end_time: e.target.value,
                      }))
                    }
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3 text-sm text-stone-900"
                  />
                </div>
              </div>

              <div>
                <label
                  htmlFor="shift-break"
                  className="block text-sm font-medium text-stone-800"
                >
                  Pause (minutter, ubetalt)
                </label>
                <input
                  id="shift-break"
                  type="number"
                  min={0}
                  max={239}
                  step={5}
                  required
                  value={shiftForm.break_minutes}
                  onChange={(e) =>
                    setShiftForm((prev) => ({
                      ...prev,
                      break_minutes: e.target.value,
                    }))
                  }
                  className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3.5 text-sm text-stone-900"
                />
                <p className="mt-1 text-xs text-stone-500">
                  Vagter på 6 timer eller derover kræver mindst 30 min. pause.
                </p>
              </div>

              <div>
                <label
                  htmlFor="shift-notes"
                  className="block text-sm font-medium text-stone-800"
                >
                  Noter (valgfri)
                </label>
                <textarea
                  id="shift-notes"
                  rows={2}
                  value={shiftForm.notes}
                  onChange={(e) =>
                    setShiftForm((prev) => ({ ...prev, notes: e.target.value }))
                  }
                  placeholder="Fx kampagneopstilling eller varelevering kl. 10"
                  className="mt-1 w-full rounded-xl border border-stone-300 px-3.5 py-2 text-sm text-stone-900"
                />
              </div>

              <div className="flex flex-col gap-2 border-t border-stone-100 pt-4">
                <button
                  type="submit"
                  disabled={shiftSubmitting}
                  className="min-h-[44px] w-full rounded-xl bg-brand-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-60"
                >
                  {shiftSubmitting
                    ? "Gemmer…"
                    : editingShift
                      ? "Gem ændringer"
                      : "Gem vagt"}
                </button>

                {editingShift &&
                  (!confirmDeleteShift ? (
                    <button
                      type="button"
                      disabled={shiftSubmitting}
                      onClick={() => setConfirmDeleteShift(true)}
                      className="inline-flex min-h-[44px] w-full items-center justify-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-4 py-2 text-sm font-semibold text-red-800 hover:bg-red-100"
                    >
                      <Trash2 className="h-4 w-4" aria-hidden={true} />
                      Slet vagt
                    </button>
                  ) : (
                    <div className="rounded-xl border border-red-300 bg-red-50 p-3">
                      <p className="text-xs font-semibold text-red-900">
                        Bekræft sletning af vagten?
                      </p>
                      <div className="mt-2 flex gap-2">
                        <button
                          type="button"
                          disabled={shiftSubmitting}
                          onClick={() => setConfirmDeleteShift(false)}
                          className="min-h-[40px] flex-1 rounded-lg border border-stone-300 bg-white text-xs font-semibold text-stone-700"
                        >
                          Annullér
                        </button>
                        <button
                          type="button"
                          disabled={shiftSubmitting}
                          onClick={() => void handleDeleteShift()}
                          className="min-h-[40px] flex-1 rounded-lg bg-red-700 text-xs font-semibold text-white hover:bg-red-800"
                        >
                          Ja, slet vagt
                        </button>
                      </div>
                    </div>
                  ))}
              </div>
            </form>

            {editingShift && (
              <div className="mt-5 border-t border-stone-200 pt-5">
                <ShiftChecklistHandoverPanel shift={editingShift} compact />
              </div>
            )}
          </div>
        </div>
      )}
      {/* Reusable Danish Compliance Warning & Emergency-Override Modal (T052, US-05) */}
      <ComplianceWarningModal
        isOpen={pendingComplianceOverride !== null}
        title="Vagten bryder arbejdstids- eller kompetenceregler"
        subtitle="Gennemgå regelbruddene nedenfor. Ret vagten, eller gennemfør en logget nød-override som butikschef."
        warnings={pendingComplianceOverride?.warnings ?? []}
        canManagerOverride={true}
        submitting={overrideSubmitting}
        errorMessage={overrideError}
        confirmLabel="Gem vagt med nød-override"
        onCancel={() => {
          if (!overrideSubmitting) {
            setPendingComplianceOverride(null);
            setOverrideError(null);
          }
        }}
        onConfirmOverride={handleConfirmShiftOverride}
      />

      {/* Deterministic Auto-Scheduler Modal & Danish Summary Report (FR-033, T148) */}
      {autoFillModalOpen && detail && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-stone-950/50 p-3 sm:items-center sm:p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="autofill-modal-title"
        >
          <div className="origin-modal max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-2xl border border-stone-200 bg-white p-5 shadow-xl">
            <div className="flex items-start justify-between gap-3 border-b border-stone-200 pb-3">
              <div className="flex items-start gap-2.5">
                <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand-100 text-brand-900">
                  <Sparkles className="h-5 w-5" aria-hidden={true} />
                </div>
                <div>
                  <h3
                    id="autofill-modal-title"
                    className="text-base font-semibold text-stone-900"
                  >
                    Auto-udfyld vagtplankladde
                  </h3>
                  <p className="mt-0.5 text-xs text-stone-600">
                    {detail.name} ({formatShortDateDa(detail.start_date)}–
                    {formatShortDateDa(detail.end_date)})
                  </p>
                </div>
              </div>
              <button
                type="button"
                disabled={autoFilling}
                onClick={() => setAutoFillModalOpen(false)}
                aria-label="Luk auto-udfyldning"
                className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100 hover:text-stone-900 disabled:opacity-50"
              >
                <X className="h-4 w-4" aria-hidden={true} />
              </button>
            </div>

            {autoFillResult === null ? (
              <div className="mt-4 space-y-4">
                <p className="text-sm leading-relaxed text-stone-700">
                  Auto-planlæggeren bygger en lovlig vagtplankladde for alle åbne
                  butiksdage og tager automatisk hensyn til danske helligdage,
                  mindst 2 på arbejde samtidig, åbne-/lukkeansvarlige,
                  nyansat-supervision, 30 min. pauser ved ≥ 6 timer,
                  utilgængelighed/ferie, 11-timers hvile, fridøgn, 48-timers
                  reglen samt normtimer (fuldtid primært hverdage og ca. hver 3.
                  weekend).
                </p>

                <fieldset className="space-y-2.5">
                  <legend className="text-xs font-semibold uppercase tracking-wide text-stone-700">
                    Vælg strategi
                  </legend>

                  <label
                    className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3.5 transition-colors ${
                      autoFillStrategy === "FILL_GAPS"
                        ? "border-brand-700 bg-brand-50/70"
                        : "border-stone-200 bg-white hover:bg-stone-50"
                    }`}
                  >
                    <input
                      type="radio"
                      name="autofill-strategy"
                      value="FILL_GAPS"
                      checked={autoFillStrategy === "FILL_GAPS"}
                      onChange={() => setAutoFillStrategy("FILL_GAPS")}
                      className="mt-1 h-4 w-4 accent-brand-800"
                    />
                    <div className="text-sm">
                      <p className="font-semibold text-stone-900">
                        Udfyld huller og utildelte vagter (anbefalet)
                      </p>
                      <p className="mt-0.5 text-xs text-stone-600">
                        Bevarer eksisterende tildelte vagter i kladden, besætter
                        utildelte vagter og tilføjer vagter, hvor der mangler
                        bemanding eller nøglebærer.
                      </p>
                    </div>
                  </label>

                  <label
                    className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3.5 transition-colors ${
                      autoFillStrategy === "REPLACE_DRAFT"
                        ? "border-amber-500 bg-amber-50/70"
                        : "border-stone-200 bg-white hover:bg-stone-50"
                    }`}
                  >
                    <input
                      type="radio"
                      name="autofill-strategy"
                      value="REPLACE_DRAFT"
                      checked={autoFillStrategy === "REPLACE_DRAFT"}
                      onChange={() => setAutoFillStrategy("REPLACE_DRAFT")}
                      className="mt-1 h-4 w-4 accent-amber-700"
                    />
                    <div className="text-sm">
                      <p className="font-semibold text-stone-900">
                        Erstat hele kladden
                      </p>
                      <p className="mt-0.5 text-xs text-stone-600">
                        Sletter alle eksisterende vagter i kladden og opbygger en
                        komplet ny vagtplan fra bunden for hele perioden.
                      </p>
                    </div>
                  </label>
                </fieldset>

                {autoFillStrategy === "REPLACE_DRAFT" &&
                  detail.shifts.length > 0 && (
                    <div
                      role="status"
                      className="flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-950"
                    >
                      <AlertTriangle
                        className="mt-0.5 h-4 w-4 shrink-0 text-amber-700"
                        aria-hidden={true}
                      />
                      <span>
                        Kladden indeholder i øjeblikket{" "}
                        <strong className="tabular-nums">
                          {detail.shifts.length}
                        </strong>{" "}
                        {detail.shifts.length === 1 ? "vagt" : "vagter"}, som
                        bliver slettet og erstattet. Ingen medarbejdere får
                        notifikationer, mens planen er i kladde.
                      </span>
                    </div>
                  )}

                {autoFilling && (
                  <div
                    role="status"
                    className="flex items-center gap-3 rounded-xl border border-brand-200 bg-brand-50/70 px-4 py-3 text-xs text-brand-900"
                  >
                    <Loader2
                      className="h-5 w-5 shrink-0 animate-spin text-brand-800"
                      aria-hidden={true}
                    />
                    <div>
                      <p className="font-semibold">
                        Beregner lovlig vagtplan…
                      </p>
                      <p className="mt-0.5 text-[11px] text-brand-800">
                        Tjekker 11-timers hvile, nøglebærere, normtimer og weekendfordeling.
                      </p>
                    </div>
                  </div>
                )}

                {autoFillError && (
                  <div
                    role="alert"
                    className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-900"
                  >
                    <AlertCircle
                      className="mt-0.5 h-4 w-4 shrink-0"
                      aria-hidden={true}
                    />
                    <span>{autoFillError}</span>
                  </div>
                )}

                <div className="flex flex-col-reverse gap-2 border-t border-stone-200 pt-4 sm:flex-row sm:justify-end">
                  <button
                    type="button"
                    disabled={autoFilling}
                    onClick={() => setAutoFillModalOpen(false)}
                    className="min-h-[44px] rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-semibold text-stone-800 hover:bg-stone-50 disabled:opacity-60"
                  >
                    Annullér
                  </button>
                  <button
                    type="button"
                    disabled={autoFilling}
                    onClick={() => void handleRunAutoFill()}
                    className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-xl bg-brand-900 px-5 py-2 text-sm font-semibold text-white shadow-sm hover:bg-brand-800 disabled:opacity-60"
                  >
                    {autoFilling ? (
                      <Loader2
                        className="h-4 w-4 animate-spin"
                        aria-hidden={true}
                      />
                    ) : (
                      <Sparkles className="h-4 w-4" aria-hidden={true} />
                    )}
                    {autoFilling ? "Auto-udfylder…" : "Kør auto-udfyldning"}
                  </button>
                </div>
              </div>
            ) : (
              <div className="mt-4 space-y-4">
                <div
                  className={`flex items-start gap-2.5 rounded-xl border p-3.5 text-sm ${
                    autoFillResult.unresolved_issues_da.length === 0
                      ? "border-emerald-200 bg-emerald-50 text-emerald-950"
                      : "border-amber-300 bg-amber-50 text-amber-950"
                  }`}
                >
                  {autoFillResult.unresolved_issues_da.length === 0 ? (
                    <CheckCircle2
                      className="mt-0.5 h-5 w-5 shrink-0 text-emerald-700"
                      aria-hidden={true}
                    />
                  ) : (
                    <AlertTriangle
                      className="mt-0.5 h-5 w-5 shrink-0 text-amber-700"
                      aria-hidden={true}
                    />
                  )}
                  <div>
                    <p className="font-semibold">
                      {autoFillResult.unresolved_issues_da.length === 0
                        ? "Auto-udfyldning fuldført uden regelbrud"
                        : "Auto-udfyldning fuldført med uafklarede punkter"}
                    </p>
                    <p className="mt-1 text-xs leading-relaxed">
                      {autoFillResult.summary_da}
                    </p>
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-2.5">
                  <div className="rounded-xl border border-stone-200 bg-stone-50 p-3 text-center">
                    <p className="text-lg font-bold tabular-nums text-stone-900">
                      {autoFillResult.created_shifts_count}
                    </p>
                    <p className="mt-0.5 text-[11px] font-medium text-stone-600">
                      Nye vagter oprettet
                    </p>
                  </div>
                  <div className="rounded-xl border border-stone-200 bg-stone-50 p-3 text-center">
                    <p className="text-lg font-bold tabular-nums text-stone-900">
                      {autoFillResult.reassigned_shifts_count}
                    </p>
                    <p className="mt-0.5 text-[11px] font-medium text-stone-600">
                      Utildelte besat
                    </p>
                  </div>
                  <div className="rounded-xl border border-stone-200 bg-stone-50 p-3 text-center">
                    <p
                      className={`text-lg font-bold tabular-nums ${
                        autoFillResult.unresolved_issues_da.length === 0
                          ? "text-emerald-700"
                          : "text-amber-800"
                      }`}
                    >
                      {autoFillResult.unresolved_issues_da.length}
                    </p>
                    <p className="mt-0.5 text-[11px] font-medium text-stone-600">
                      Uafklarede punkter
                    </p>
                  </div>
                </div>

                {autoFillResult.unresolved_issues_da.length > 0 && (
                  <div className="space-y-2 rounded-xl border border-amber-200 bg-amber-50/70 p-3.5">
                    <p className="text-xs font-semibold uppercase tracking-wide text-amber-900">
                      Punkter der kræver manuel opfølgning før udgivelse
                    </p>
                    <ul className="max-h-52 space-y-1.5 overflow-y-auto text-xs leading-relaxed text-amber-950">
                      {autoFillResult.unresolved_issues_da.map((issue, idx) => (
                        <li key={idx} className="flex items-start gap-1.5">
                          <span aria-hidden={true}>•</span>
                          <span>{issue}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                <div className="flex justify-end border-t border-stone-200 pt-4">
                  <button
                    type="button"
                    onClick={() => setAutoFillModalOpen(false)}
                    className="min-h-[44px] rounded-xl bg-brand-900 px-5 py-2 text-sm font-semibold text-white shadow-sm hover:bg-brand-800"
                  >
                    Se opdateret vagtplan
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Pre-Publish Compliance Conflict & Override Modal (T058, US-06) */}
      <ComplianceWarningModal
        isOpen={pendingPublishOverride !== null}
        title="Vagtplanen kan ikke udgives pga. regelbrud"
        subtitle="Løs de blokerende regelbrud før udgivelse, eller gennemfør en logget nød-override som butikschef."
        warnings={pendingPublishOverride ?? []}
        canManagerOverride={true}
        submitting={publishOverrideSubmitting}
        errorMessage={publishOverrideError}
        confirmLabel="Udgiv vagtplan med nød-override"
        onCancel={() => {
          if (!publishOverrideSubmitting) {
            setPendingPublishOverride(null);
            setPublishOverrideError(null);
          }
        }}
        onConfirmOverride={handleConfirmPublishOverride}
      />
    </div>
  );
}
