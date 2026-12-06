/**
 * Manager Danish *Lønkontrol & salary.dk Eksport* page (`US-19`, T115, FR-031/032).
 *
 * Implements:
 * - Pay-period selector (`YYYY-MM`) with status filter & live period totals
 * - Side-by-side comparison of planned vs. clocked/requested hours, employee comments,
 *   `>= 6t` break warnings, and Danish supplement breakdowns (`+29`/`+52`/`+58 kr./t`)
 * - 1-click *Godkend*, *Justér & godkend* modal, and *Returnér* modal with immutable audit
 * - Hard-blocked unresolved-entries panel + *Eksportér til salary.dk (CSV)* UTF-8 BOM download
 * - Non-colour-only badges & `>= 44×44 px` touch targets
 */

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ComponentType,
  type FormEvent,
} from "react";
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock,
  Download,
  Edit3,
  FileSpreadsheet,
  Lock,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Timer,
  X,
} from "lucide-react";
import {
  ApiError,
  PayrollExportBlockedApiError,
  approveOrReturnTimeEntry,
  downloadPayrollCsv,
  fetchEmployees,
  fetchScheduleDetail,
  fetchSchedules,
  fetchTimeEntries,
} from "../api/client";
import type {
  EmployeeManagerDetail,
  PayrollBlockingEntry,
  ScheduleDetail,
  TimeControlPeriodResponse,
  TimeEntryDetailWithSupplements,
  TimeEntryStatus,
} from "../api/types";
import { ScheduleBudgetPanel } from "../components/ScheduleBudgetPanel";
import { useNotifications } from "../context/NotificationContext";

const STORE_TIMEZONE = "Europe/Copenhagen";

const DANISH_MONTHS = [
  "januar",
  "februar",
  "marts",
  "april",
  "maj",
  "juni",
  "juli",
  "august",
  "september",
  "oktober",
  "november",
  "december",
];

type StatusFilter = "ALL" | "ACTION_NEEDED" | "GODKENDT" | "AFVIST_RETUR";

function getCopenhagenParts(date: Date): {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
  second: number;
} {
  const formatter = new Intl.DateTimeFormat("en-GB", {
    timeZone: STORE_TIMEZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  });
  const parts = formatter.formatToParts(date);
  const byType = Object.fromEntries(parts.map((p) => [p.type, p.value]));
  return {
    year: Number(byType.year),
    month: Number(byType.month),
    day: Number(byType.day),
    hour: Number(byType.hour),
    minute: Number(byType.minute),
    second: Number(byType.second),
  };
}

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

function getCurrentCopenhagenPayPeriod(): string {
  const p = getCopenhagenParts(new Date());
  return `${p.year}-${pad2(p.month)}`;
}

function shiftPayPeriod(period: string, deltaMonths: number): string {
  const [yStr, mStr] = period.split("-");
  const date = new Date(Date.UTC(Number(yStr), Number(mStr) - 1 + deltaMonths, 1));
  return `${date.getUTCFullYear()}-${pad2(date.getUTCMonth() + 1)}`;
}

function formatPayPeriodLabelDa(period: string): string {
  const [yStr, mStr] = period.split("-");
  const monthIdx = Number(mStr) - 1;
  const monthName = DANISH_MONTHS[monthIdx] ?? mStr;
  return `${monthName.charAt(0).toUpperCase()}${monthName.slice(1)} ${yStr}`;
}

function isoToCopenhagenLocalInput(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const p = getCopenhagenParts(date);
  return `${p.year}-${pad2(p.month)}-${pad2(p.day)}T${pad2(p.hour)}:${pad2(p.minute)}`;
}

function copenhagenLocalInputToIso(localValue: string): string | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(
    localValue.trim()
  );
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);

  const targetUtcMs = Date.UTC(year, month - 1, day, hour, minute, 0);
  let guessMs = targetUtcMs;
  for (let i = 0; i < 3; i += 1) {
    const p = getCopenhagenParts(new Date(guessMs));
    const representedMs = Date.UTC(
      p.year,
      p.month - 1,
      p.day,
      p.hour,
      p.minute,
      p.second
    );
    const diffMs = targetUtcMs - representedMs;
    if (diffMs === 0) break;
    guessMs += diffMs;
  }
  return new Date(guessMs).toISOString();
}

function formatDateDa(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("da-DK", {
    timeZone: STORE_TIMEZONE,
    weekday: "short",
    day: "numeric",
    month: "short",
  }).format(date);
}

function getEntryLocalDateKey(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "ukendt";
  const p = getCopenhagenParts(date);
  return `${p.year}-${pad2(p.month)}-${pad2(p.day)}`;
}

function formatDateGroupHeaderDa(localDateKey: string): string {
  const [y, m, d] = localDateKey.split("-").map(Number);
  if (!y || !m || !d) return localDateKey;
  const formatted = new Intl.DateTimeFormat("da-DK", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  }).format(new Date(y, m - 1, d));
  return formatted.charAt(0).toUpperCase() + formatted.slice(1);
}

function formatTimeDa(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "--:--";
  return new Intl.DateTimeFormat("da-DK", {
    timeZone: STORE_TIMEZONE,
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(date);
}

function formatDkNumber(value: number): string {
  return value.toFixed(2).replace(".", ",");
}

function formatDkCurrency(value: number): string {
  return `${new Intl.NumberFormat("da-DK", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value)} kr.`;
}

interface StatusBadgeMeta {
  label: string;
  badgeClass: string;
  Icon: ComponentType<{ className?: string; "aria-hidden"?: boolean }>;
}

function getStatusBadgeMeta(entry: TimeEntryDetailWithSupplements): StatusBadgeMeta {
  const status: TimeEntryStatus = entry.status;
  if (status === "GODKENDT") {
    if (entry.approval_source === "MANAGER_APPROVED") {
      return {
        label: "Godkendt af chef",
        badgeClass: "border-emerald-300 bg-emerald-50 text-emerald-900",
        Icon: CheckCircle2,
      };
    }
    return {
      label: "Auto-godkendt (±5 min)",
      badgeClass: "border-emerald-200 bg-emerald-50 text-emerald-800",
      Icon: CheckCircle2,
    };
  }
  if (status === "AFVENTER_GODKENDELSE") {
    return {
      label: "Afventer godkendelse",
      badgeClass: "border-amber-300 bg-amber-50 text-amber-900",
      Icon: Clock,
    };
  }
  if (status === "AFVIST_RETUR") {
    return {
      label: "Returneret",
      badgeClass: "border-rose-300 bg-rose-50 text-rose-900",
      Icon: RotateCcw,
    };
  }
  return {
    label: "Aktiv / registreret",
    badgeClass: "border-brand-300 bg-brand-50 text-brand-900",
    Icon: Timer,
  };
}

function isBlockingEntry(entry: TimeEntryDetailWithSupplements): boolean {
  return (
    entry.clock_out_at === null ||
    entry.status === "REGISTRERET" ||
    entry.status === "AFVENTER_GODKENDELSE" ||
    entry.status === "AFVIST_RETUR"
  );
}

export function LoenkontrolOgEksportPage() {
  const { refreshNavBadges } = useNotifications();
  const currentMonthPeriod = useMemo(() => getCurrentCopenhagenPayPeriod(), []);

  const [selectedPeriod, setSelectedPeriod] = useState<string>(currentMonthPeriod);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("ACTION_NEEDED");
  const hasManualFilterForPeriodRef = useRef(false);
  const [selectedEmployeeId, setSelectedEmployeeId] = useState<string>("ALL");
  const [floorEmployees, setFloorEmployees] = useState<EmployeeManagerDetail[]>(
    []
  );
  const [periodData, setPeriodData] = useState<TimeControlPeriodResponse | null>(null);
  const [budgetScheduleDetail, setBudgetScheduleDetail] =
    useState<ScheduleDetail | null>(null);

  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionFeedback, setActionFeedback] = useState<string | null>(null);

  // Per-row 1-click approve busy state
  const [approvingId, setApprovingId] = useState<string | null>(null);

  // Export state
  const [isExporting, setIsExporting] = useState(false);
  const [isExportingPreview, setIsExportingPreview] = useState(false);
  const [exportBlockingEntries, setExportBlockingEntries] = useState<
    PayrollBlockingEntry[]
  >([]);

  // Adjust & Approve modal state
  const [adjustTarget, setAdjustTarget] =
    useState<TimeEntryDetailWithSupplements | null>(null);
  const [adjStartInput, setAdjStartInput] = useState("");
  const [adjEndInput, setAdjEndInput] = useState("");
  const [adjBreakInput, setAdjBreakInput] = useState("");
  const [adjNote, setAdjNote] = useState("");
  const [adjError, setAdjError] = useState<string | null>(null);
  const [isSubmittingAdjust, setIsSubmittingAdjust] = useState(false);

  // Return modal state
  const [returnTarget, setReturnTarget] =
    useState<TimeEntryDetailWithSupplements | null>(null);
  const [returnNote, setReturnNote] = useState("");
  const [returnError, setReturnError] = useState<string | null>(null);
  const [isSubmittingReturn, setIsSubmittingReturn] = useState(false);

  const loadPeriod = useCallback(
    async (signal?: AbortSignal) => {
      setIsLoading(true);
      setLoadError(null);
      try {
        const [data, schedules, employeesList] = await Promise.all([
          fetchTimeEntries(selectedPeriod, signal),
          fetchSchedules(signal).catch(() => []),
          fetchEmployees(signal).catch(() => []),
        ]);
        if (signal?.aborted) return;
        setPeriodData(data);
        if (!hasManualFilterForPeriodRef.current) {
          setStatusFilter(data.blocking_count > 0 ? "ACTION_NEEDED" : "ALL");
        }
        // Exclude Butikschef from Lønkontrol employee filter selector (T167)
        setFloorEmployees(
          employeesList.filter((emp) => emp.role !== "BUTIKSCHEF")
        );
        if (data.can_export_payroll) {
          setExportBlockingEntries([]);
        }
        // Load matching schedule's norm-hours & estimated wage-budget summary (T154)
        const periodStart = `${selectedPeriod}-01`;
        const [yNum, mNum] = selectedPeriod.split("-").map(Number);
        const lastDay = new Date(Date.UTC(yNum, mNum, 0)).getUTCDate();
        const periodEnd = `${selectedPeriod}-${pad2(lastDay)}`;
        const overlapping = schedules.filter(
          (s) => s.start_date <= periodEnd && s.end_date >= periodStart
        );
        const preferred =
          overlapping.find((s) => s.status === "UDGIVET") ??
          overlapping[0] ??
          null;
        if (preferred) {
          const detail = await fetchScheduleDetail(preferred.id, signal).catch(
            () => null
          );
          if (!signal?.aborted) {
            setBudgetScheduleDetail(detail);
          }
        } else {
          setBudgetScheduleDetail(null);
        }
      } catch (err) {
        if (signal?.aborted) return;
        setLoadError(
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke indlæse lønkontrol for perioden. Prøv igen om et øjeblik."
        );
      } finally {
        if (!signal?.aborted) {
          setIsLoading(false);
        }
      }
    },
    [selectedPeriod]
  );

  useEffect(() => {
    hasManualFilterForPeriodRef.current = false;
    const controller = new AbortController();
    setExportBlockingEntries([]);
    setActionError(null);
    setActionFeedback(null);
    void loadPeriod(controller.signal);
    return () => controller.abort();
  }, [loadPeriod]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (adjustTarget && !isSubmittingAdjust) setAdjustTarget(null);
      if (returnTarget && !isSubmittingReturn) setReturnTarget(null);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [adjustTarget, isSubmittingAdjust, returnTarget, isSubmittingReturn]);

  const entries = useMemo(() => periodData?.entries ?? [], [periodData]);

  const blockingEntriesInView = useMemo(
    () => entries.filter((entry) => isBlockingEntry(entry)),
    [entries]
  );

  const filteredEntries = useMemo(() => {
    const byEmployee =
      selectedEmployeeId === "ALL"
        ? entries
        : entries.filter((entry) => entry.employee_id === selectedEmployeeId);
    const filtered =
      statusFilter === "ALL"
        ? byEmployee
        : statusFilter === "ACTION_NEEDED"
          ? byEmployee.filter((entry) => isBlockingEntry(entry))
          : byEmployee.filter((entry) => entry.status === statusFilter);
    return [...filtered].sort(
      (a, b) => Date.parse(a.clock_in_at) - Date.parse(b.clock_in_at)
    );
  }, [entries, selectedEmployeeId, statusFilter]);

  const groupedEntriesByDate = useMemo(() => {
    const groups = new Map<string, TimeEntryDetailWithSupplements[]>();
    for (const entry of filteredEntries) {
      const dateKey = getEntryLocalDateKey(entry.clock_in_at);
      const list = groups.get(dateKey) ?? [];
      list.push(entry);
      groups.set(dateKey, list);
    }
    return Array.from(groups.entries()).map(([dateKey, items]) => ({
      dateKey,
      headingDa: formatDateGroupHeaderDa(dateKey),
      items,
    }));
  }, [filteredEntries]);

  const totals = useMemo(() => {
    let totalNetHours = 0;
    let totalSupplementsDkk = 0;
    let totalGrossDkk = 0;
    let breakWarningsCount = 0;

    for (const entry of entries) {
      if (entry.supplements) {
        totalNetHours += entry.supplements.total_net_hours;
        totalSupplementsDkk += entry.supplements.supplements_dkk;
        totalGrossDkk += entry.supplements.gross_pay_dkk;
      }
      if (entry.break_warning_da) {
        breakWarningsCount += 1;
      }
    }
    return {
      totalNetHours,
      totalSupplementsDkk,
      totalGrossDkk,
      breakWarningsCount,
    };
  }, [entries]);

  async function handleQuickApprove(entry: TimeEntryDetailWithSupplements) {
    setApprovingId(entry.id);
    setActionError(null);
    setActionFeedback(null);
    try {
      await approveOrReturnTimeEntry(entry.id, { decision: "GODKEND" });
      setActionFeedback(
        `Tidsregistrering for ${entry.employee_name ?? "medarbejder"} (${formatDateDa(entry.clock_in_at)}) er godkendt og låst.`
      );
      await loadPeriod();
      void refreshNavBadges();
    } catch (err) {
      setActionError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke godkende tidsregistreringen. Prøv igen."
      );
    } finally {
      setApprovingId(null);
    }
  }

  function openAdjustModal(entry: TimeEntryDetailWithSupplements) {
    setAdjustTarget(entry);
    setAdjError(null);
    const defaultStart = entry.requested_clock_in_at ?? entry.clock_in_at;
    const defaultEnd =
      entry.requested_clock_out_at ??
      entry.clock_out_at ??
      entry.planned_ends_at ??
      new Date().toISOString();
    setAdjStartInput(isoToCopenhagenLocalInput(defaultStart));
    setAdjEndInput(isoToCopenhagenLocalInput(defaultEnd));
    setAdjBreakInput(String(entry.break_minutes));
    setAdjNote(entry.manager_note ?? "");
  }

  async function handleAdjustSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!adjustTarget) return;
    setAdjError(null);

    const startIso = copenhagenLocalInputToIso(adjStartInput);
    const endIso = copenhagenLocalInputToIso(adjEndInput);
    if (!startIso || !endIso) {
      setAdjError("Angiv både gyldigt start- og sluttidspunkt.");
      return;
    }
    if (new Date(endIso).getTime() <= new Date(startIso).getTime()) {
      setAdjError("Sluttidspunktet skal ligge efter starttidspunktet.");
      return;
    }

    const parsedBreak = Number(adjBreakInput.trim());
    if (
      adjBreakInput.trim() === "" ||
      !Number.isInteger(parsedBreak) ||
      parsedBreak < 0 ||
      parsedBreak > 239
    ) {
      setAdjError("Pausetid skal være et helt tal mellem 0 og 239 minutter.");
      return;
    }

    setIsSubmittingAdjust(true);
    try {
      await approveOrReturnTimeEntry(adjustTarget.id, {
        decision: "GODKEND",
        adjusted_clock_in_at: startIso,
        adjusted_clock_out_at: endIso,
        adjusted_break_minutes: parsedBreak,
        manager_note: adjNote.trim() || null,
      });
      setAdjustTarget(null);
      setActionFeedback(
        `Tidsregistrering for ${adjustTarget.employee_name ?? "medarbejder"} er justeret, godkendt og logget i revisionssporet.`
      );
      await loadPeriod();
      void refreshNavBadges();
    } catch (err) {
      setAdjError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke gemme justeringen. Dine indtastninger er bevaret – prøv igen."
      );
    } finally {
      setIsSubmittingAdjust(false);
    }
  }

  function openReturnModal(entry: TimeEntryDetailWithSupplements) {
    setReturnTarget(entry);
    setReturnNote(entry.manager_note ?? "");
    setReturnError(null);
  }

  async function handleReturnSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!returnTarget) return;
    setReturnError(null);

    const cleanedNote = returnNote.trim();
    if (cleanedNote.length < 3) {
      setReturnError(
        "Skriv en kort besked til medarbejderen (mindst 3 tegn), så de ved hvad der skal rettes."
      );
      return;
    }

    setIsSubmittingReturn(true);
    try {
      await approveOrReturnTimeEntry(returnTarget.id, {
        decision: "RETURNER",
        manager_note: cleanedNote,
      });
      setReturnTarget(null);
      setActionFeedback(
        `Tidsregistrering for ${returnTarget.employee_name ?? "medarbejder"} er returneret med din kommentar.`
      );
      await loadPeriod();
      void refreshNavBadges();
    } catch (err) {
      setReturnError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke returnere registreringen. Prøv igen."
      );
    } finally {
      setIsSubmittingReturn(false);
    }
  }

  async function handleExportCsv() {
    setIsExporting(true);
    setActionError(null);
    setActionFeedback(null);
    setExportBlockingEntries([]);

    try {
      const { blob, filename, sha256 } = await downloadPayrollCsv(selectedPeriod);
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);

      const hashSuffix = sha256 ? ` (SHA-256: ${sha256.slice(0, 12)}…)` : "";
      setActionFeedback(
        `Løngrundlag (${filename}) er eksporteret til salary.dk i UTF-8 BOM CSV-format og perioden er nu fastlåst${hashSuffix}.`
      );
      await loadPeriod();
    } catch (err) {
      if (err instanceof PayrollExportBlockedApiError) {
        setExportBlockingEntries(err.blockingEntries);
        setActionError(err.detail);
      } else {
        setActionError(
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke eksportere løngrundlaget. Prøv igen om et øjeblik."
        );
      }
    } finally {
      setIsExporting(false);
    }
  }

  async function handleExportSchedulePreviewCsv() {
    setIsExportingPreview(true);
    setActionError(null);
    setActionFeedback(null);

    try {
      const { blob, filename, sha256 } = await downloadPayrollCsv(
        selectedPeriod,
        undefined,
        "schedule_preview"
      );
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);

      const hashSuffix = sha256 ? ` (SHA-256: ${sha256.slice(0, 12)}…)` : "";
      setActionFeedback(
        `Prototype vagtplan-eksempel (${filename}) for alle butiksmedarbejdere i ${formatPayPeriodLabelDa(selectedPeriod).toLowerCase()} er downloadet i salary.dk CSV-format uden at låse lønperioden${hashSuffix}.`
      );
    } catch (err) {
      setActionError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke hente vagtplan-eksempel som CSV. Prøv igen om et øjeblik."
      );
    } finally {
      setIsExportingPreview(false);
    }
  }

  const blockingCount = periodData?.blocking_count ?? 0;
  const canExport = periodData?.can_export_payroll ?? false;

  return (
    <div className="mx-auto max-w-6xl space-y-6 pb-10">
      {/* Header */}
      <header className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-brand-900">
            Lønkontrol &amp; salary.dk Eksport
          </h1>
          <p className="mt-1 text-sm text-stone-600">
            Godkend afvigelser efter dato, og eksportér løngrundlag til salary.dk.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void loadPeriod()}
            disabled={isLoading}
            className="inline-flex min-h-[44px] items-center gap-2 rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm font-medium text-stone-700 transition hover:bg-stone-50 disabled:opacity-60"
          >
            <RefreshCw
              className={`h-4 w-4 ${isLoading ? "animate-spin" : ""}`}
              aria-hidden={true}
            />
            Opdatér
          </button>

          <button
            type="button"
            onClick={() => void handleExportSchedulePreviewCsv()}
            disabled={isExportingPreview || isLoading}
            title="Prototype-eksempel: Eksporterer alle butiksmedarbejderes udgivne vagter i perioden i salary.dk CSV-format uden at låse lønperioden"
            className="inline-flex min-h-[48px] items-center gap-2 rounded-xl border border-brand-300 bg-brand-50 px-3.5 py-2.5 text-sm font-semibold text-brand-900 shadow-sm transition hover:bg-brand-100 disabled:opacity-60"
          >
            <FileSpreadsheet className="h-4 w-4" aria-hidden={true} />
            {isExportingPreview
              ? "Genererer eksempel…"
              : "Eksportér vagtplan-eksempel (CSV)"}
          </button>

          <button
            type="button"
            onClick={() => void handleExportCsv()}
            disabled={isExporting || isLoading}
            className={`inline-flex min-h-[48px] items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold shadow-sm transition disabled:opacity-60 ${
              canExport
                ? "bg-brand-800 text-white hover:bg-brand-900"
                : "border border-amber-300 bg-amber-50 text-amber-950 hover:bg-amber-100"
            }`}
          >
            <Download className="h-4 w-4" aria-hidden={true} />
            {isExporting
              ? "Eksporterer CSV…"
              : "Eksportér til salary.dk (CSV)"}
          </button>
        </div>
      </header>

      {/* Period Navigation & Filters */}
      <section className="flex flex-col gap-3 rounded-2xl border border-stone-200 bg-white p-4 shadow-sm lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() =>
              setSelectedPeriod((prev) => shiftPayPeriod(prev, -1))
            }
            aria-label="Forrige lønperiode"
            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-xl border border-stone-300 bg-white text-stone-700 transition hover:bg-stone-50"
          >
            <ChevronLeft className="h-5 w-5" aria-hidden={true} />
          </button>
          <div className="min-w-[165px] text-center">
            <p className="text-xs font-medium uppercase tracking-wide text-stone-500">
              Lønperiode
            </p>
            <p className="text-base font-semibold text-brand-900">
              {formatPayPeriodLabelDa(selectedPeriod)}
            </p>
          </div>
          <button
            type="button"
            onClick={() =>
              setSelectedPeriod((prev) => shiftPayPeriod(prev, 1))
            }
            aria-label="Næste lønperiode"
            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-xl border border-stone-300 bg-white text-stone-700 transition hover:bg-stone-50"
          >
            <ChevronRight className="h-5 w-5" aria-hidden={true} />
          </button>

          {selectedPeriod !== currentMonthPeriod && (
            <button
              type="button"
              onClick={() => setSelectedPeriod(currentMonthPeriod)}
              className="inline-flex min-h-[44px] items-center rounded-xl border border-brand-200 bg-brand-50 px-3 py-2 text-xs font-semibold text-brand-900 hover:bg-brand-100"
            >
              Denne måned
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {floorEmployees.length > 0 && (
            <label className="inline-flex items-center gap-2 text-xs font-medium text-stone-600">
              <span className="sr-only">Filtrér efter medarbejder</span>
              <select
                aria-label="Filtrér efter medarbejder"
                value={selectedEmployeeId}
                onChange={(e) => setSelectedEmployeeId(e.target.value)}
                className="min-h-[40px] rounded-xl border border-stone-300 bg-white px-3 py-1.5 text-xs font-semibold text-stone-800"
              >
                <option value="ALL">
                  Alle medarbejdere ({floorEmployees.length})
                </option>
                {floorEmployees.map((emp) => (
                  <option key={emp.id} value={emp.id}>
                    {emp.full_name}
                  </option>
                ))}
              </select>
            </label>
          )}

          <div
            className="flex flex-wrap items-center gap-1.5"
            role="tablist"
            aria-label="Filtrér tidsregistreringer"
          >
            {(
              [
                {
                  id: "ACTION_NEEDED",
                  label: `Kræver kontrol (${blockingEntriesInView.length})`,
                },
                { id: "ALL", label: `Alle (${entries.length})` },
                {
                  id: "GODKENDT",
                  label: `Godkendt (${entries.filter((e) => e.status === "GODKENDT").length})`,
                },
                {
                  id: "AFVIST_RETUR",
                  label: `Returneret (${entries.filter((e) => e.status === "AFVIST_RETUR").length})`,
                },
              ] as const
            ).map((tab) => {
              const active = statusFilter === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => {
                    hasManualFilterForPeriodRef.current = true;
                    setStatusFilter(tab.id);
                  }}
                  className={`inline-flex min-h-[40px] items-center rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                    active
                      ? "bg-brand-800 text-white shadow-sm"
                      : "border border-stone-200 bg-stone-50 text-stone-700 hover:bg-stone-100"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>
        </div>
      </section>

      {/* Feedback & Error Banners */}
      {actionFeedback && (
        <div
          role="status"
          className="flex items-start justify-between gap-3 rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900"
        >
          <div className="flex items-start gap-2.5">
            <CheckCircle2
              className="mt-0.5 h-5 w-5 shrink-0 text-emerald-700"
              aria-hidden={true}
            />
            <p>{actionFeedback}</p>
          </div>
          <button
            type="button"
            onClick={() => setActionFeedback(null)}
            aria-label="Luk besked"
            className="inline-flex min-h-[36px] min-w-[36px] items-center justify-center rounded-lg text-emerald-800 hover:bg-emerald-100"
          >
            <X className="h-4 w-4" aria-hidden={true} />
          </button>
        </div>
      )}

      {actionError && (
        <div
          role="alert"
          className="flex items-start justify-between gap-3 rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"
        >
          <div className="flex items-start gap-2.5">
            <AlertCircle
              className="mt-0.5 h-5 w-5 shrink-0 text-rose-700"
              aria-hidden={true}
            />
            <p>{actionError}</p>
          </div>
          <button
            type="button"
            onClick={() => setActionError(null)}
            aria-label="Luk fejlbesked"
            className="inline-flex min-h-[36px] min-w-[36px] items-center justify-center rounded-lg text-rose-800 hover:bg-rose-100"
          >
            <X className="h-4 w-4" aria-hidden={true} />
          </button>
        </div>
      )}

      {/* Unresolved Blocker Panel */}
      {(blockingCount > 0 || exportBlockingEntries.length > 0) && (
        <section
          aria-label="Blokerende tidsregistreringer"
          className="rounded-2xl border border-amber-300 bg-amber-50 p-4 shadow-sm sm:p-5"
        >
          <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
            <div className="flex items-start gap-3">
              <ShieldAlert
                className="mt-0.5 h-5 w-5 shrink-0 text-amber-800"
                aria-hidden={true}
              />
              <div>
                <h2 className="text-sm font-semibold text-amber-950">
                  Løneksport er blokeret — {blockingCount} uafklaret
                  {blockingCount === 1 ? " registrering" : "e registreringer"} i{" "}
                  {selectedPeriod}
                </h2>
                <p className="mt-0.5 text-xs text-amber-900">
                  Alle åbne indstemplinger, afventende afvigelser og returnerede
                  poster skal være godkendt, før CSV-filen til salary.dk kan
                  genereres.
                </p>
              </div>
            </div>
            {statusFilter !== "ACTION_NEEDED" && (
              <button
                type="button"
                onClick={() => setStatusFilter("ACTION_NEEDED")}
                className="inline-flex min-h-[40px] shrink-0 items-center rounded-xl border border-amber-400 bg-white px-3 py-1.5 text-xs font-semibold text-amber-950 hover:bg-amber-100"
              >
                Vis kun uafklarede ({blockingCount})
              </button>
            )}
          </div>

          {exportBlockingEntries.length > 0 && (
            <ul className="mt-3 space-y-1.5 border-t border-amber-200 pt-3 text-xs text-amber-950">
              {exportBlockingEntries.map((item) => (
                <li
                  key={item.entry_id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-white/80 px-3 py-2"
                >
                  <span className="font-medium">
                    {item.employee_name} ·{" "}
                    <span className="tabular-nums">{item.local_date}</span>
                  </span>
                  <span className="text-amber-900">{item.reason_da}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {/* Compact Summary Strip */}
      <section className="grid grid-cols-2 gap-3 rounded-2xl border border-stone-200 bg-white px-4 py-3 shadow-sm lg:grid-cols-4">
        <div>
          <p className="text-[11px] font-medium text-stone-500">Eksportstatus</p>
          <p
            className={`mt-0.5 text-sm font-bold ${
              canExport ? "text-emerald-800" : "text-amber-800"
            }`}
          >
            {canExport
              ? "Klar til eksport"
              : `${blockingCount} afventer kontrol`}
          </p>
        </div>

        <div>
          <p className="text-[11px] font-medium text-stone-500">
            Samlede nettotimer
          </p>
          <p className="mt-0.5 text-base font-bold tabular-nums text-brand-900">
            {formatDkNumber(totals.totalNetHours)} t{" "}
            <span className="text-xs font-normal text-stone-500">
              ({entries.length} poster)
            </span>
          </p>
        </div>

        <div>
          <p className="text-[11px] font-medium text-stone-500">
            Tillæg i alt
          </p>
          <p className="mt-0.5 text-base font-bold tabular-nums text-brand-900">
            {formatDkCurrency(totals.totalSupplementsDkk)}
          </p>
        </div>

        <div>
          <p className="text-[11px] font-medium text-stone-500">
            Samlet bruttoløn
          </p>
          <p className="mt-0.5 text-base font-bold tabular-nums text-emerald-800">
            {formatDkCurrency(totals.totalGrossDkk)}
          </p>
        </div>
      </section>

      {/* Main Content */}
      {loadError ? (
        <div
          role="alert"
          className="rounded-2xl border border-rose-200 bg-rose-50 p-5 text-sm text-rose-900"
        >
          <p className="font-semibold">Kunne ikke indlæse lønkontrol</p>
          <p className="mt-1">{loadError}</p>
          <button
            type="button"
            onClick={() => void loadPeriod()}
            className="mt-3 inline-flex min-h-[44px] items-center gap-2 rounded-xl bg-rose-700 px-4 py-2 text-sm font-semibold text-white hover:bg-rose-800"
          >
            Prøv igen
          </button>
        </div>
      ) : isLoading ? (
        <div className="rounded-2xl border border-stone-200 bg-white p-10 text-center">
          <div className="mx-auto mb-3 h-7 w-7 animate-spin rounded-full border-2 border-brand-200 border-t-brand-800" />
          <p className="text-sm text-stone-600">
            Henter tidsregistreringer og beregner tillæg…
          </p>
        </div>
      ) : filteredEntries.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-8 text-center shadow-sm">
          <FileSpreadsheet
            className="mx-auto h-9 w-9 text-stone-400"
            aria-hidden={true}
          />
          <h2 className="mt-3 text-base font-semibold text-brand-900">
            {entries.length === 0
              ? "Ingen registrerede timer i den valgte lønperiode"
              : statusFilter === "ACTION_NEEDED"
                ? "Alt krævet kontrol er klaret"
                : "Ingen registreringer matcher det valgte filter"}
          </h2>
          <p className="mt-1 text-sm text-stone-600">
            {entries.length === 0
              ? `Der er endnu ingen indstemplinger i ${formatPayPeriodLabelDa(selectedPeriod).toLowerCase()}.`
              : statusFilter === "ACTION_NEEDED"
                ? 'Alle registreringer i perioden er godkendt. Skift til "Alle" for at se hele månedens vagter.'
                : "Skift filter for at se øvrige tidsregistreringer i perioden."}
          </p>
          {entries.length > 0 && statusFilter === "ACTION_NEEDED" && (
            <button
              type="button"
              onClick={() => {
                hasManualFilterForPeriodRef.current = true;
                setStatusFilter("ALL");
              }}
              className="mt-4 inline-flex min-h-[44px] items-center justify-center rounded-xl border border-stone-300 bg-white px-4 py-2 text-xs font-semibold text-stone-800 hover:bg-stone-50"
            >
              Vis alle {entries.length} registreringer
            </button>
          )}
        </div>
      ) : (
        <section
          aria-label="Tidsregistreringer i lønperioden"
          className="space-y-5"
        >
          {groupedEntriesByDate.map((group) => (
            <div key={group.dateKey} className="space-y-2.5">
              <div className="flex items-center justify-between gap-2 border-b border-stone-200 pb-1.5">
                <h2 className="text-sm font-bold text-brand-900">
                  {group.headingDa}
                </h2>
                <span className="rounded-full bg-stone-100 px-2.5 py-0.5 text-[11px] font-semibold tabular-nums text-stone-700">
                  {group.items.length}{" "}
                  {group.items.length === 1 ? "vagt" : "vagter"}
                </span>
              </div>

              <div className="space-y-2.5">
                {group.items.map((entry) => {
                  const badge = getStatusBadgeMeta(entry);
                  const BadgeIcon = badge.Icon;
                  const canQuickApprove =
                    entry.clock_out_at !== null ||
                    entry.requested_clock_out_at !== null;
                  const isAlreadyApproved = entry.status === "GODKENDT";
                  const isManagerApproved =
                    entry.status === "GODKENDT" &&
                    entry.approval_source === "MANAGER_APPROVED";
                  const sup = entry.supplements;

                  return (
                    <article
                      key={entry.id}
                      className="rounded-2xl border border-stone-200 bg-white p-3.5 shadow-sm sm:p-4"
                    >
                      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
                        {/* Left: Employee, status, planned vs clocked & alerts */}
                        <div className="min-w-0 flex-1 space-y-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <h3 className="text-sm font-semibold text-brand-900 sm:text-base">
                              {entry.employee_name ?? "Medarbejder"}
                            </h3>
                            <span
                              className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${badge.badgeClass}`}
                            >
                              <BadgeIcon
                                className="h-3 w-3"
                                aria-hidden={true}
                              />
                              {badge.label}
                            </span>
                            {sup && (
                              <span className="text-xs font-semibold tabular-nums text-stone-700">
                                · {formatDkNumber(sup.total_net_hours)} t ·{" "}
                                {formatDkCurrency(sup.gross_pay_dkk)}
                              </span>
                            )}
                          </div>

                          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs tabular-nums text-stone-700">
                            <span>
                              <span className="text-stone-500">Planlagt: </span>
                              {entry.planned_starts_at &&
                              entry.planned_ends_at ? (
                                <strong className="font-semibold text-stone-800">
                                  {formatTimeDa(entry.planned_starts_at)}–
                                  {formatTimeDa(entry.planned_ends_at)}
                                </strong>
                              ) : (
                                "Ikke planlagt"
                              )}
                            </span>
                            <span>
                              <span className="text-stone-500">Stemplet: </span>
                              <strong className="font-semibold text-stone-900">
                                {formatTimeDa(entry.clock_in_at)}–
                                {entry.clock_out_at
                                  ? formatTimeDa(entry.clock_out_at)
                                  : "Mangler udstempling"}
                              </strong>{" "}
                              <span className="text-stone-500">
                                ({entry.break_minutes} min pause)
                              </span>
                            </span>
                          </div>

                          {entry.requested_clock_in_at &&
                            entry.requested_clock_out_at && (
                              <div className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-950">
                                <span className="font-semibold">
                                  Afvigelse:{" "}
                                  <span className="tabular-nums">
                                    {formatTimeDa(entry.requested_clock_in_at)}–
                                    {formatTimeDa(entry.requested_clock_out_at)}
                                  </span>
                                </span>
                                {entry.deviation_comment && (
                                  <span className="text-amber-900">
                                    {" "}
                                    — “{entry.deviation_comment}”
                                  </span>
                                )}
                              </div>
                            )}

                          {entry.break_warning_da && (
                            <div className="flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50/80 p-2 text-xs text-amber-950">
                              <AlertTriangle
                                className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-700"
                                aria-hidden={true}
                              />
                              <p>{entry.break_warning_da}</p>
                            </div>
                          )}

                          {entry.manager_note && (
                            <p className="text-xs text-stone-600">
                              <span className="font-semibold text-stone-700">
                                Chefsnote:
                              </span>{" "}
                              {entry.manager_note}
                            </p>
                          )}

                          {sup && (
                            <details className="group text-xs">
                              <summary className="inline-flex cursor-pointer list-none items-center gap-1 font-medium text-brand-800 hover:underline">
                                <ChevronDown
                                  className="h-3.5 w-3.5 transition-transform group-open:rotate-180"
                                  aria-hidden={true}
                                />
                                <span>
                                  Vis tillægsfordeling (tillæg:{" "}
                                  {formatDkCurrency(sup.supplements_dkk)})
                                </span>
                              </summary>
                              <dl className="mt-2 grid max-w-sm grid-cols-2 gap-x-4 gap-y-1 rounded-xl border border-stone-200 bg-stone-50 p-2.5 tabular-nums">
                                <dt className="text-stone-600">Normaltimer:</dt>
                                <dd className="text-right font-medium text-stone-900">
                                  {formatDkNumber(sup.normal_hours)} t
                                </dd>
                                <dt className="text-stone-600">Aften (+29):</dt>
                                <dd className="text-right font-medium text-stone-900">
                                  {formatDkNumber(sup.evening_hours)} t
                                </dd>
                                <dt className="text-stone-600">Lørdag (+52):</dt>
                                <dd className="text-right font-medium text-stone-900">
                                  {formatDkNumber(sup.saturday_hours)} t
                                </dd>
                                <dt className="text-stone-600">
                                  Søn/helligdag (+58):
                                </dt>
                                <dd className="text-right font-medium text-stone-900">
                                  {formatDkNumber(sup.sunday_holiday_hours)} t
                                </dd>
                              </dl>
                            </details>
                          )}
                        </div>

                        {/* Right: Manager Decision Controls */}
                        <div className="flex flex-wrap items-center gap-2 lg:shrink-0">
                          {canQuickApprove && !isAlreadyApproved && (
                            <button
                              type="button"
                              onClick={() => void handleQuickApprove(entry)}
                              disabled={approvingId === entry.id}
                              className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl bg-emerald-700 px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-emerald-800 disabled:opacity-60"
                            >
                              <Check className="h-4 w-4" aria-hidden={true} />
                              {approvingId === entry.id
                                ? "Godkender…"
                                : "Godkend"}
                            </button>
                          )}

                          <button
                            type="button"
                            onClick={() => openAdjustModal(entry)}
                            className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-xs font-semibold text-stone-800 transition hover:bg-stone-50"
                          >
                            <Edit3 className="h-4 w-4" aria-hidden={true} />
                            Justér &amp; godkend
                          </button>

                          <button
                            type="button"
                            onClick={() => openReturnModal(entry)}
                            className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs font-semibold text-rose-900 transition hover:bg-rose-100"
                          >
                            <RotateCcw className="h-4 w-4" aria-hidden={true} />
                            Returnér
                          </button>

                          {isManagerApproved && (
                            <span className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-800">
                              <Lock className="h-3 w-3" aria-hidden={true} />
                              Låst
                            </span>
                          )}
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>
            </div>
          ))}
        </section>
      )}

      {/* Normtimer & estimeret lønbudget nederst i sammenklappelig sektion (US-08 / T154 / T161 / T179) */}
      {budgetScheduleDetail?.budget_summary && (
        <details className="group rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
          <summary className="flex cursor-pointer list-none items-center justify-between gap-2 text-sm font-semibold text-brand-900">
            <span>Normtimer &amp; estimeret lønbudget (hele måneden)</span>
            <ChevronDown
              className="h-4 w-4 shrink-0 text-stone-500 transition-transform group-open:rotate-180"
              aria-hidden={true}
            />
          </summary>
          <div className="mt-4">
            <ScheduleBudgetPanel
              budget={budgetScheduleDetail.budget_summary}
              startDate={budgetScheduleDetail.start_date}
              endDate={budgetScheduleDetail.end_date}
            />
          </div>
        </details>
      )}

      {/* Adjust & Approve Modal */}
      {adjustTarget && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-stone-900/50 p-0 sm:items-center sm:p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="adjust-modal-title"
          onClick={(e) => {
            if (e.target === e.currentTarget && !isSubmittingAdjust) {
              setAdjustTarget(null);
            }
          }}
        >
          <div className="w-full max-w-lg rounded-t-2xl bg-white p-5 shadow-xl sm:rounded-2xl sm:p-6">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2
                  id="adjust-modal-title"
                  className="text-lg font-semibold text-brand-900"
                >
                  Justér &amp; godkend timer
                </h2>
                <p className="mt-0.5 text-sm text-stone-600">
                  {adjustTarget.employee_name ?? "Medarbejder"} ·{" "}
                  {formatDateDa(adjustTarget.clock_in_at)}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setAdjustTarget(null)}
                disabled={isSubmittingAdjust}
                aria-label="Luk vindue"
                className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100"
              >
                <X className="h-5 w-5" aria-hidden={true} />
              </button>
            </div>

            {adjustTarget.deviation_comment && (
              <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">
                <p className="font-semibold">Medarbejderens begrundelse:</p>
                <p className="mt-0.5">“{adjustTarget.deviation_comment}”</p>
              </div>
            )}

            {adjError && (
              <div
                role="alert"
                className="mt-3 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900"
              >
                <AlertCircle
                  className="mt-0.5 h-4 w-4 shrink-0 text-rose-700"
                  aria-hidden={true}
                />
                <p>{adjError}</p>
              </div>
            )}

            <form
              onSubmit={(e) => void handleAdjustSubmit(e)}
              className="mt-4 space-y-4"
            >
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor="adj-start"
                    className="block text-sm font-medium text-stone-700"
                  >
                    Godkendt start (dansk tid)
                  </label>
                  <input
                    id="adj-start"
                    type="datetime-local"
                    required
                    value={adjStartInput}
                    onChange={(e) => setAdjStartInput(e.target.value)}
                    className="mt-1.5 w-full min-h-[44px] rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm tabular-nums text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  />
                </div>
                <div>
                  <label
                    htmlFor="adj-end"
                    className="block text-sm font-medium text-stone-700"
                  >
                    Godkendt slut (dansk tid)
                  </label>
                  <input
                    id="adj-end"
                    type="datetime-local"
                    required
                    value={adjEndInput}
                    onChange={(e) => setAdjEndInput(e.target.value)}
                    className="mt-1.5 w-full min-h-[44px] rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm tabular-nums text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  />
                </div>
              </div>

              <div>
                <label
                  htmlFor="adj-break"
                  className="block text-sm font-medium text-stone-700"
                >
                  Pause (minutter)
                </label>
                <input
                  id="adj-break"
                  type="number"
                  inputMode="numeric"
                  min={0}
                  max={239}
                  required
                  value={adjBreakInput}
                  onChange={(e) => setAdjBreakInput(e.target.value)}
                  className="mt-1.5 w-full min-h-[44px] rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm tabular-nums text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </div>

              <div>
                <label
                  htmlFor="adj-note"
                  className="block text-sm font-medium text-stone-700"
                >
                  Chefsnote (valgfri — gemmes i revisionssporet)
                </label>
                <textarea
                  id="adj-note"
                  rows={2}
                  placeholder="F.eks. Godkendt ekstra 20 min. til kasseoptælling"
                  value={adjNote}
                  onChange={(e) => setAdjNote(e.target.value)}
                  className="mt-1.5 w-full rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </div>

              <div className="flex flex-col-reverse gap-2.5 pt-2 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  onClick={() => setAdjustTarget(null)}
                  disabled={isSubmittingAdjust}
                  className="inline-flex min-h-[44px] items-center justify-center rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50"
                >
                  Annuller
                </button>
                <button
                  type="submit"
                  disabled={isSubmittingAdjust}
                  className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-xl bg-brand-800 px-5 py-2 text-sm font-semibold text-white shadow-sm hover:bg-brand-900 disabled:opacity-60"
                >
                  <Check className="h-4 w-4" aria-hidden={true} />
                  {isSubmittingAdjust ? "Gemmer…" : "Justér & godkend"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Return Modal */}
      {returnTarget && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-stone-900/50 p-0 sm:items-center sm:p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="return-modal-title"
          onClick={(e) => {
            if (e.target === e.currentTarget && !isSubmittingReturn) {
              setReturnTarget(null);
            }
          }}
        >
          <div className="w-full max-w-md rounded-t-2xl bg-white p-5 shadow-xl sm:rounded-2xl sm:p-6">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2
                  id="return-modal-title"
                  className="text-lg font-semibold text-brand-900"
                >
                  Returnér til medarbejder
                </h2>
                <p className="mt-0.5 text-sm text-stone-600">
                  {returnTarget.employee_name ?? "Medarbejder"} ·{" "}
                  {formatDateDa(returnTarget.clock_in_at)}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setReturnTarget(null)}
                disabled={isSubmittingReturn}
                aria-label="Luk vindue"
                className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100"
              >
                <X className="h-5 w-5" aria-hidden={true} />
              </button>
            </div>

            {returnError && (
              <div
                role="alert"
                className="mt-3 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900"
              >
                <AlertCircle
                  className="mt-0.5 h-4 w-4 shrink-0 text-rose-700"
                  aria-hidden={true}
                />
                <p>{returnError}</p>
              </div>
            )}

            <form
              onSubmit={(e) => void handleReturnSubmit(e)}
              className="mt-4 space-y-4"
            >
              <div>
                <label
                  htmlFor="return-note"
                  className="block text-sm font-medium text-stone-700"
                >
                  Besked til medarbejderen (påkrævet)
                </label>
                <textarea
                  id="return-note"
                  required
                  minLength={3}
                  rows={3}
                  placeholder="F.eks. Angiv venligst om du holdt 30 min. pause på vagten."
                  value={returnNote}
                  onChange={(e) => setReturnNote(e.target.value)}
                  className="mt-1.5 w-full rounded-xl border border-stone-300 bg-white px-3.5 py-2.5 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </div>

              <div className="flex flex-col-reverse gap-2.5 pt-2 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  onClick={() => setReturnTarget(null)}
                  disabled={isSubmittingReturn}
                  className="inline-flex min-h-[44px] items-center justify-center rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50"
                >
                  Annuller
                </button>
                <button
                  type="submit"
                  disabled={isSubmittingReturn}
                  className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-xl bg-rose-700 px-5 py-2 text-sm font-semibold text-white shadow-sm hover:bg-rose-800 disabled:opacity-60"
                >
                  <RotateCcw className="h-4 w-4" aria-hidden={true} />
                  {isSubmittingReturn ? "Returnerer…" : "Returnér registrering"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
