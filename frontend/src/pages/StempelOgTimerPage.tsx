/**
 * Mobile-first Danish digital time-clock & personal hours overview (`US-18`, T109).
 *
 * Implements:
 * - Active clock-in linked to caller's own published shift (inheriting `break_minutes`)
 *   or unscheduled work (`break_minutes=0` on clock-in), with live ticking duration
 * - Active clock-out with optional break-minute override & immediate ±5 min auto-approval
 *   feedback (`AUTO_WITHIN_5M`) vs manager review (`AFVENTER_GODKENDELSE`)
 * - Post-shift deviation form (also usable for missed clock-out, `AFVIST_RETUR`, and
 *   `AUTO_WITHIN_5M` entries prior to payroll export) preserving unsaved form input on errors
 * - Monthly pay-period selector (`YYYY-MM`) with non-colour-only Danish status badges,
 *   explicit zero-state (`"Ingen registrerede timer i den valgte lønperiode"`),
 *   `>= 44×44 px` touch targets, and zero horizontal scroll at `375px`
 */

import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ComponentType,
  type FormEvent,
} from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  CalendarDays,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Edit3,
  Lock,
  LogIn,
  LogOut,
  RefreshCw,
  RotateCcw,
  Send,
  Timer,
  X,
} from "lucide-react";
import {
  ApiError,
  clockInTimeEntry,
  clockOutTimeEntry,
  fetchMyShifts,
  fetchTimeEntries,
  submitTimeEntryDeviation,
} from "../api/client";
import type {
  ShiftRead,
  TimeEntryDetailWithSupplements,
  TimeEntryStatus,
} from "../api/types";
import { useAuth } from "../context/AuthContext";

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

function getTodayCopenhagenDate(): string {
  const p = getCopenhagenParts(new Date());
  return `${p.year}-${pad2(p.month)}-${pad2(p.day)}`;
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

/**
 * Convert a `YYYY-MM-DDTHH:mm` wall-clock value in `Europe/Copenhagen` into an
 * exact UTC ISO-8601 string (handles CET +01:00 and CEST +02:00 accurately).
 */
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

function formatElapsedHms(startIso: string, nowMs: number): string {
  const startMs = new Date(startIso).getTime();
  if (Number.isNaN(startMs)) return "00:00:00";
  const totalSeconds = Math.max(0, Math.floor((nowMs - startMs) / 1000));
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  return `${pad2(hours)}:${pad2(minutes)}:${pad2(seconds)}`;
}

function computeNetMinutes(entry: TimeEntryDetailWithSupplements): number | null {
  if (!entry.clock_out_at) return null;
  const startMs = new Date(entry.clock_in_at).getTime();
  const endMs = new Date(entry.clock_out_at).getTime();
  if (Number.isNaN(startMs) || Number.isNaN(endMs) || endMs <= startMs) {
    return null;
  }
  const grossMinutes = Math.round((endMs - startMs) / 60000);
  return Math.max(0, grossMinutes - entry.break_minutes);
}

function formatHoursDecimalDa(totalMinutes: number): string {
  const hours = totalMinutes / 60;
  return `${hours.toFixed(2).replace(".", ",")} t`;
}

function formatHoursAndMinutesDa(totalMinutes: number): string {
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  if (hours === 0) return `${minutes} min`;
  if (minutes === 0) return `${hours} t`;
  return `${hours} t ${minutes} min`;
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
        label: "Godkendt af butikschef",
        badgeClass: "border-emerald-300 bg-emerald-50 text-emerald-900",
        Icon: CheckCircle2,
      };
    }
    return {
      label: "Godkendt (auto ±5 min)",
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
    label: "Registreret",
    badgeClass: "border-brand-300 bg-brand-50 text-brand-900",
    Icon: Timer,
  };
}

function isLockedByManager(entry: TimeEntryDetailWithSupplements): boolean {
  return (
    entry.status === "GODKENDT" && entry.approval_source === "MANAGER_APPROVED"
  );
}

export function StempelOgTimerPage() {
  const { user, isManager } = useAuth();
  const currentMonthPeriod = useMemo(() => getCurrentCopenhagenPayPeriod(), []);
  const todayLocalDate = useMemo(() => getTodayCopenhagenDate(), []);

  const [selectedPeriod, setSelectedPeriod] = useState<string>(currentMonthPeriod);
  const [periodEntries, setPeriodEntries] = useState<TimeEntryDetailWithSupplements[]>([]);
  const [activeOpenEntry, setActiveOpenEntry] =
    useState<TimeEntryDetailWithSupplements | null>(null);
  const [myShifts, setMyShifts] = useState<ShiftRead[]>([]);

  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionFeedback, setActionFeedback] = useState<string | null>(null);

  // Clock-in controls (auto-bound to today's published shift, T158)
  const [isClockingIn, setIsClockingIn] = useState(false);

  // Clock-out controls
  const [clockOutBreakInput, setClockOutBreakInput] = useState<string>("");
  const [isClockingOut, setIsClockingOut] = useState(false);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  // Deviation modal state (preserved on API error)
  const [deviationTarget, setDeviationTarget] =
    useState<TimeEntryDetailWithSupplements | null>(null);
  const [devStartInput, setDevStartInput] = useState<string>("");
  const [devEndInput, setDevEndInput] = useState<string>("");
  const [devBreakInput, setDevBreakInput] = useState<string>("");
  const [devComment, setDevComment] = useState<string>("");
  const [devError, setDevError] = useState<string | null>(null);
  const [isSubmittingDeviation, setIsSubmittingDeviation] = useState(false);

  const filterOwnEntries = useCallback(
    (entries: TimeEntryDetailWithSupplements[]) => {
      if (!user) return entries;
      return entries.filter((e) => e.employee_id === user.id);
    },
    [user]
  );

  const loadData = useCallback(
    async (signal?: AbortSignal) => {
      setIsLoading(true);
      setLoadError(null);
      try {
        const prevMonthPeriod = shiftPayPeriod(currentMonthPeriod, -1);
        const periodsToFetch = new Set<string>([
          selectedPeriod,
          currentMonthPeriod,
          prevMonthPeriod,
        ]);

        const [shiftsResult, ...periodResults] = await Promise.all([
          fetchMyShifts(signal).catch(() => [] as ShiftRead[]),
          ...Array.from(periodsToFetch).map(async (p) => ({
            period: p,
            data: await fetchTimeEntries(p, signal),
          })),
        ]);

        if (signal?.aborted) return;

        setMyShifts(shiftsResult);

        const byPeriod = new Map(
          periodResults.map((item) => [item.period, item.data])
        );
        const selectedData = byPeriod.get(selectedPeriod);
        const ownSelected = filterOwnEntries(selectedData?.entries ?? []);
        setPeriodEntries(ownSelected);

        // Locate any active open clock-in across current or previous month (e.g., missed clock-out)
        let foundOpen: TimeEntryDetailWithSupplements | null = null;
        for (const p of [currentMonthPeriod, prevMonthPeriod, selectedPeriod]) {
          const entries = filterOwnEntries(byPeriod.get(p)?.entries ?? []);
          const open = entries.find((item) => item.clock_out_at === null) ?? null;
          if (open) {
            foundOpen = open;
            break;
          }
        }
        setActiveOpenEntry(foundOpen);
      } catch (err) {
        if (signal?.aborted) return;
        const message =
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke hente dine tidsregistreringer. Prøv igen om et øjeblik.";
        setLoadError(message);
      } finally {
        if (!signal?.aborted) {
          setIsLoading(false);
        }
      }
    },
    [selectedPeriod, currentMonthPeriod, filterOwnEntries]
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadData(controller.signal);
    return () => controller.abort();
  }, [loadData]);

  // Live 1-second timer while an active clock-in exists
  useEffect(() => {
    if (!activeOpenEntry) return;
    setNowMs(Date.now());
    const intervalId = window.setInterval(() => {
      setNowMs(Date.now());
    }, 1000);
    return () => window.clearInterval(intervalId);
  }, [activeOpenEntry]);

  // Close deviation modal on Escape
  useEffect(() => {
    if (!deviationTarget) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !isSubmittingDeviation) {
        setDeviationTarget(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [deviationTarget, isSubmittingDeviation]);

  // Automatically resolve today's scheduled non-sick shift (T158 — zero manual shift picker)
  const todayShift = useMemo(() => {
    const todays = myShifts
      .filter(
        (shift) =>
          shift.local_date === todayLocalDate && !shift.is_sick_reported
      )
      .sort((a, b) => a.starts_at.localeCompare(b.starts_at));
    if (todays.length === 0) return null;
    const now = Date.now();
    return todays.reduce((best, candidate) => {
      const bestDist = Math.abs(new Date(best.starts_at).getTime() - now);
      const candDist = Math.abs(new Date(candidate.starts_at).getTime() - now);
      return candDist < bestDist ? candidate : best;
    }, todays[0]);
  }, [myShifts, todayLocalDate]);

  const summaryStats = useMemo(() => {
    let approvedMinutes = 0;
    let totalRecordedMinutes = 0;
    let pendingOrOpenCount = 0;
    let returnedCount = 0;

    for (const entry of periodEntries) {
      const net = computeNetMinutes(entry);
      if (net !== null) {
        totalRecordedMinutes += net;
        if (entry.status === "GODKENDT") {
          approvedMinutes += net;
        }
      }
      if (
        entry.clock_out_at === null ||
        entry.status === "REGISTRERET" ||
        entry.status === "AFVENTER_GODKENDELSE"
      ) {
        pendingOrOpenCount += 1;
      }
      if (entry.status === "AFVIST_RETUR") {
        returnedCount += 1;
      }
    }

    return {
      approvedMinutes,
      totalRecordedMinutes,
      pendingOrOpenCount,
      returnedCount,
      totalCount: periodEntries.length,
    };
  }, [periodEntries]);

  async function handleClockIn() {
    if (!todayShift && !isManager) {
      return;
    }
    setIsClockingIn(true);
    setActionError(null);
    setActionFeedback(null);
    try {
      const created = await clockInTimeEntry({
        shift_id: todayShift ? todayShift.id : null,
      });
      setClockOutBreakInput("");
      setActionFeedback(
        `Du er nu stemplet ind kl. ${formatTimeDa(created.clock_in_at)} (forudfyldt pause: ${created.break_minutes} min).`
      );
      if (selectedPeriod !== created.pay_period) {
        setSelectedPeriod(created.pay_period);
      } else {
        await loadData();
      }
    } catch (err) {
      setActionError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke stemple ind. Prøv igen om et øjeblik."
      );
    } finally {
      setIsClockingIn(false);
    }
  }

  async function handleClockOut() {
    if (!activeOpenEntry) return;
    setIsClockingOut(true);
    setActionError(null);
    setActionFeedback(null);

    let parsedBreak: number | null = null;
    if (clockOutBreakInput.trim() !== "") {
      const n = Number(clockOutBreakInput.trim());
      if (!Number.isInteger(n) || n < 0 || n > 239) {
        setActionError("Pausetid skal være et helt tal mellem 0 og 239 minutter.");
        setIsClockingOut(false);
        return;
      }
      parsedBreak = n;
    }

    try {
      const updated = await clockOutTimeEntry(activeOpenEntry.id, {
        break_minutes: parsedBreak,
      });
      setClockOutBreakInput("");
      if (
        updated.status === "GODKENDT" &&
        updated.approval_source === "AUTO_WITHIN_5M"
      ) {
        setActionFeedback(
          `Du er stemplet ud kl. ${formatTimeDa(updated.clock_out_at ?? new Date().toISOString())}. Vagten ligger inden for ±5 min af planen og er automatisk godkendt.`
        );
      } else {
        setActionFeedback(
          `Du er stemplet ud kl. ${formatTimeDa(updated.clock_out_at ?? new Date().toISOString())}. Registreringen afventer nu butikschefens godkendelse.`
        );
      }
      await loadData();
    } catch (err) {
      setActionError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke stemple ud. Prøv igen om et øjeblik."
      );
    } finally {
      setIsClockingOut(false);
    }
  }

  function openDeviationModal(entry: TimeEntryDetailWithSupplements) {
    setDeviationTarget(entry);
    setDevError(null);
    const defaultStart =
      entry.requested_clock_in_at ?? entry.clock_in_at;
    const defaultEnd =
      entry.requested_clock_out_at ??
      entry.clock_out_at ??
      entry.planned_ends_at ??
      new Date().toISOString();
    setDevStartInput(isoToCopenhagenLocalInput(defaultStart));
    setDevEndInput(isoToCopenhagenLocalInput(defaultEnd));
    setDevBreakInput(String(entry.break_minutes));
    setDevComment(entry.deviation_comment ?? "");
  }

  async function handleDeviationSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!deviationTarget) return;
    setDevError(null);

    const startIso = copenhagenLocalInputToIso(devStartInput);
    const endIso = copenhagenLocalInputToIso(devEndInput);
    if (!startIso || !endIso) {
      setDevError("Angiv både gyldigt start- og sluttidspunkt.");
      return;
    }
    if (new Date(endIso).getTime() <= new Date(startIso).getTime()) {
      setDevError("Anmodet sluttidspunkt skal ligge efter starttidspunktet.");
      return;
    }

    const cleanedComment = devComment.trim();
    if (cleanedComment.length < 3) {
      setDevError("Skriv en kort begrundelse på mindst 3 tegn.");
      return;
    }

    let parsedBreak: number | null = null;
    if (devBreakInput.trim() !== "") {
      const n = Number(devBreakInput.trim());
      if (!Number.isInteger(n) || n < 0 || n > 239) {
        setDevError("Pausetid skal være et helt tal mellem 0 og 239 minutter.");
        return;
      }
      parsedBreak = n;
    }

    setIsSubmittingDeviation(true);
    try {
      await submitTimeEntryDeviation(deviationTarget.id, {
        requested_clock_in_at: startIso,
        requested_clock_out_at: endIso,
        break_minutes: parsedBreak,
        deviation_comment: cleanedComment,
      });
      setDeviationTarget(null);
      setActionFeedback(
        "Din afvigelse er indsendt og sendt til godkendelse hos butikschefen."
      );
      await loadData();
    } catch (err) {
      // Preserve form state on error so employee does not lose comment/timestamps
      setDevError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke indsende afvigelsen. Dine indtastninger er bevaret – prøv igen."
      );
    } finally {
      setIsSubmittingDeviation(false);
    }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6 pb-8">
      {/* Header */}
      <header className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-brand-900">
            Stempel &amp; mine timer
          </h1>
          <p className="mt-1 text-sm text-stone-600">
            Stempel ind og ud på dine vagter, indsend afvigelser og følg din
            månedlige timeoversigt.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {isManager && (
            <Link
              to="/loenkontrol"
              className="inline-flex min-h-[44px] items-center gap-2 rounded-xl border border-brand-200 bg-brand-50 px-3.5 py-2 text-sm font-semibold text-brand-900 transition hover:bg-brand-100"
            >
              <CalendarDays className="h-4 w-4" aria-hidden={true} />
              Gå til Lønkontrol
            </Link>
          )}
          <button
            type="button"
            onClick={() => void loadData()}
            disabled={isLoading}
            className="inline-flex min-h-[44px] items-center gap-2 rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm font-medium text-stone-700 transition hover:bg-stone-50 disabled:opacity-60"
          >
            <RefreshCw
              className={`h-4 w-4 ${isLoading ? "animate-spin" : ""}`}
              aria-hidden={true}
            />
            Opdatér
          </button>
        </div>
      </header>

      {/* Feedback banners */}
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

      {/* Active Clock-in / Clock-out Card */}
      <section
        aria-label="Digitalt stempelur"
        className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm sm:p-6"
      >
        {activeOpenEntry ? (
          <div className="space-y-5">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="space-y-1">
                <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-300 bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-900">
                  <span
                    className="h-2 w-2 rounded-full bg-emerald-600 animate-pulse"
                    aria-hidden={true}
                  />
                  Aktivt stemplet ind
                </span>
                <h2 className="text-lg font-semibold text-brand-900">
                  Indstemplet {formatDateDa(activeOpenEntry.clock_in_at)} kl.{" "}
                  <span className="tabular-nums">
                    {formatTimeDa(activeOpenEntry.clock_in_at)}
                  </span>
                </h2>
                {activeOpenEntry.planned_starts_at &&
                activeOpenEntry.planned_ends_at ? (
                  <p className="text-sm text-stone-600">
                    Planlagt vagt:{" "}
                    <span className="font-medium tabular-nums text-stone-800">
                      {formatTimeDa(activeOpenEntry.planned_starts_at)} –{" "}
                      {formatTimeDa(activeOpenEntry.planned_ends_at)}
                    </span>{" "}
                    (arvet pause: {activeOpenEntry.break_minutes} min)
                  </p>
                ) : (
                  <p className="text-sm text-stone-600">
                    Uden planlagt vagt (standardpause 30 min ved vagt ≥ 6 timer)
                  </p>
                )}
              </div>

              <div className="rounded-2xl border border-brand-200 bg-brand-50 px-4 py-3 text-left sm:text-right">
                <p className="text-xs font-medium uppercase tracking-wide text-brand-800">
                  Forløbet tid
                </p>
                <p className="mt-0.5 text-2xl font-bold tabular-nums text-brand-900">
                  {formatElapsedHms(activeOpenEntry.clock_in_at, nowMs)}
                </p>
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-[minmax(0,220px)_1fr] sm:items-end">
              <div>
                <label
                  htmlFor="clock-out-break"
                  className="block text-sm font-medium text-stone-700"
                >
                  Pause ved udstempling (valgfri, min)
                </label>
                <input
                  id="clock-out-break"
                  type="number"
                  inputMode="numeric"
                  min={0}
                  max={239}
                  placeholder={`Standard (${activeOpenEntry.break_minutes} min)`}
                  value={clockOutBreakInput}
                  onChange={(e) => setClockOutBreakInput(e.target.value)}
                  className="mt-1.5 w-full min-h-[44px] rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm tabular-nums text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </div>

              <div className="flex flex-col gap-2.5 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  onClick={() => openDeviationModal(activeOpenEntry)}
                  disabled={isClockingOut}
                  className="inline-flex min-h-[48px] items-center justify-center gap-2 rounded-xl border border-stone-300 bg-white px-4 py-2.5 text-sm font-semibold text-stone-800 transition hover:bg-stone-50 disabled:opacity-60"
                >
                  <Edit3 className="h-4 w-4" aria-hidden={true} />
                  Glemt udstempling? Indsend afvigelse
                </button>
                <button
                  type="button"
                  onClick={() => void handleClockOut()}
                  disabled={isClockingOut}
                  className="inline-flex min-h-[48px] items-center justify-center gap-2 rounded-xl bg-brand-800 px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-900 disabled:opacity-60"
                >
                  <LogOut className="h-4 w-4" aria-hidden={true} />
                  {isClockingOut ? "Stempler ud…" : "Stempel ud"}
                </button>
              </div>
            </div>

            <p className="text-xs text-stone-500">
              Stempler du ind og ud inden for ±5 minutter af din planlagte vagt,
              godkendes timerne automatisk. Større afvigelser sendes til
              butikschefens kontrol.
            </p>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="flex items-start gap-3">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-100 text-brand-900">
                <Clock className="h-5 w-5" aria-hidden={true} />
              </div>
              <div>
                <h2 className="text-lg font-semibold text-brand-900">
                  {todayShift ? "Klar til vagtstart" : "Ingen planlagt vagt i dag"}
                </h2>
                <p className="mt-0.5 text-sm text-stone-600">
                  {todayShift
                    ? "Din indstempling knyttes automatisk til dagens planlagte vagt, så pausetid og ±5 min auto-godkendelse beregnes korrekt."
                    : isManager
                      ? "Du har ingen planlagt vagt i dag. Som butikschef kan du stadig stemple ind ved akut behov eller registrere timer i Lønkontrol."
                      : "Du har ingen udgivet vagt i dag og kan derfor ikke stemple ind. Kontakt butikschefen ved ekstravagt."}
                </p>
              </div>
            </div>

            {todayShift ? (
              <div className="flex flex-col gap-3 rounded-xl border border-brand-200 bg-brand-50/60 p-4 sm:flex-row sm:items-center sm:justify-between">
                <div className="space-y-1">
                  <p className="text-xs font-semibold uppercase tracking-wide text-brand-800">
                    Dagens vagt · {todayShift.shift_type_name_da}
                  </p>
                  <p className="text-base font-bold tabular-nums text-stone-900">
                    {formatTimeDa(todayShift.starts_at)} –{" "}
                    {formatTimeDa(todayShift.ends_at)}
                  </p>
                  <p className="text-xs text-stone-600">
                    Planlagt pause: {todayShift.break_minutes} min.
                  </p>
                </div>

                <button
                  type="button"
                  onClick={() => void handleClockIn()}
                  disabled={isClockingIn}
                  className="inline-flex min-h-[48px] w-full shrink-0 items-center justify-center gap-2 rounded-xl bg-brand-800 px-6 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-900 disabled:opacity-60 sm:w-auto"
                >
                  <LogIn className="h-4 w-4" aria-hidden={true} />
                  {isClockingIn ? "Stempler ind…" : "Stempel ind"}
                </button>
              </div>
            ) : (
              <div className="flex flex-col gap-3 rounded-xl border border-stone-200 bg-stone-50 p-4 sm:flex-row sm:items-center sm:justify-between">
                <p className="text-sm text-stone-700">
                  Ingen aktiv vagt fundet for i dag (
                  <span className="tabular-nums">{todayLocalDate}</span>).
                </p>
                {isManager ? (
                  <button
                    type="button"
                    onClick={() => void handleClockIn()}
                    disabled={isClockingIn}
                    className="inline-flex min-h-[48px] w-full shrink-0 items-center justify-center gap-2 rounded-xl border border-brand-300 bg-brand-50 px-5 py-2.5 text-sm font-semibold text-brand-900 transition hover:bg-brand-100 disabled:opacity-60 sm:w-auto"
                  >
                    <LogIn className="h-4 w-4" aria-hidden={true} />
                    {isClockingIn
                      ? "Stempler ind…"
                      : "Stempel ind (ekstravagt)"}
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled
                    aria-disabled="true"
                    className="inline-flex min-h-[48px] w-full shrink-0 cursor-not-allowed items-center justify-center gap-2 rounded-xl border border-stone-200 bg-stone-100 px-6 py-2.5 text-sm font-semibold text-stone-400 sm:w-auto"
                  >
                    <LogIn className="h-4 w-4" aria-hidden={true} />
                    Stempel ind
                  </button>
                )}
              </div>
            )}
          </div>
        )}
      </section>

      {/* Pay Period Selector & KPI Summary */}
      <section aria-label="Månedlig timeoversigt" className="space-y-4">
        <div className="flex flex-col gap-3 rounded-2xl border border-stone-200 bg-white p-4 shadow-sm sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2">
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
            <div className="min-w-[155px] text-center">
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
          </div>

          {selectedPeriod !== currentMonthPeriod && (
            <button
              type="button"
              onClick={() => setSelectedPeriod(currentMonthPeriod)}
              className="inline-flex min-h-[44px] items-center justify-center rounded-xl border border-brand-200 bg-brand-50 px-3.5 py-2 text-sm font-medium text-brand-900 transition hover:bg-brand-100"
            >
              Tilbage til denne måned
            </button>
          )}
        </div>

        {/* KPI cards */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-medium text-stone-500">
              Godkendte nettotimer
            </p>
            <p className="mt-1 text-2xl font-bold tabular-nums text-emerald-800">
              {formatHoursDecimalDa(summaryStats.approvedMinutes)}
            </p>
            <p className="mt-0.5 text-xs text-stone-500">
              I alt registreret:{" "}
              <span className="tabular-nums">
                {formatHoursDecimalDa(summaryStats.totalRecordedMinutes)}
              </span>
            </p>
          </div>

          <div className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-medium text-stone-500">
              Afventer kontrol / åbne
            </p>
            <p className="mt-1 text-2xl font-bold tabular-nums text-amber-800">
              {summaryStats.pendingOrOpenCount}
            </p>
            <p className="mt-0.5 text-xs text-stone-500">
              {summaryStats.returnedCount > 0
                ? `${summaryStats.returnedCount} returneret til dig`
                : "Ingen returnerede registreringer"}
            </p>
          </div>

          <div className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-medium text-stone-500">
              Registrerede vagter
            </p>
            <p className="mt-1 text-2xl font-bold tabular-nums text-brand-900">
              {summaryStats.totalCount}
            </p>
            <p className="mt-0.5 text-xs text-stone-500">
              Periode: <span className="tabular-nums">{selectedPeriod}</span>
            </p>
          </div>
        </div>

        {/* Entries list or zero-state */}
        {loadError ? (
          <div
            role="alert"
            className="rounded-2xl border border-rose-200 bg-rose-50 p-5 text-sm text-rose-900"
          >
            <p className="font-semibold">Kunne ikke indlæse tidsregistreringer</p>
            <p className="mt-1">{loadError}</p>
            <button
              type="button"
              onClick={() => void loadData()}
              className="mt-3 inline-flex min-h-[44px] items-center gap-2 rounded-xl bg-rose-700 px-4 py-2 text-sm font-semibold text-white hover:bg-rose-800"
            >
              Prøv igen
            </button>
          </div>
        ) : isLoading ? (
          <div className="rounded-2xl border border-stone-200 bg-white p-8 text-center">
            <div className="mx-auto mb-3 h-7 w-7 animate-spin rounded-full border-2 border-brand-200 border-t-brand-800" />
            <p className="text-sm text-stone-600">
              Henter dine tidsregistreringer…
            </p>
          </div>
        ) : periodEntries.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-8 text-center shadow-sm">
            <Clock
              className="mx-auto h-8 w-8 text-stone-400"
              aria-hidden={true}
            />
            <h2 className="mt-3 text-base font-semibold text-brand-900">
              Ingen registrerede timer i den valgte lønperiode
            </h2>
            <p className="mt-1 text-sm text-stone-600">
              Når du stempler ind på en vagt i{" "}
              {formatPayPeriodLabelDa(selectedPeriod).toLowerCase()}, vises dine
              registreringer og status her.
            </p>
          </div>
        ) : (
          <ul className="space-y-3">
            {periodEntries.map((entry) => {
              const badge = getStatusBadgeMeta(entry);
              const BadgeIcon = badge.Icon;
              const netMinutes = computeNetMinutes(entry);
              const locked = isLockedByManager(entry);

              return (
                <li
                  key={entry.id}
                  className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm sm:p-5"
                >
                  <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                    <div className="min-w-0 space-y-1.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-semibold capitalize text-brand-900">
                          {formatDateDa(entry.clock_in_at)}
                        </span>
                        <span
                          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${badge.badgeClass}`}
                        >
                          <BadgeIcon className="h-3.5 w-3.5" aria-hidden={true} />
                          {badge.label}
                        </span>
                      </div>

                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-stone-700">
                        <span className="tabular-nums font-medium text-stone-900">
                          Stempel: {formatTimeDa(entry.clock_in_at)} –{" "}
                          {entry.clock_out_at
                            ? formatTimeDa(entry.clock_out_at)
                            : "Aktiv nu"}
                        </span>
                        <span className="tabular-nums text-stone-600">
                          Pause: {entry.break_minutes} min
                        </span>
                        {netMinutes !== null && (
                          <span className="tabular-nums font-semibold text-brand-900">
                            Netto: {formatHoursAndMinutesDa(netMinutes)}
                          </span>
                        )}
                      </div>

                      {entry.planned_starts_at && entry.planned_ends_at && (
                        <p className="text-xs text-stone-500">
                          Planlagt vagt:{" "}
                          <span className="tabular-nums">
                            {formatTimeDa(entry.planned_starts_at)} –{" "}
                            {formatTimeDa(entry.planned_ends_at)}
                          </span>
                          {entry.planned_break_minutes !== null &&
                            ` (${entry.planned_break_minutes} min pause)`}
                        </p>
                      )}

                      {entry.requested_clock_in_at &&
                        entry.requested_clock_out_at && (
                          <div className="mt-2 rounded-xl border border-amber-200 bg-amber-50/70 p-3 text-xs text-amber-950">
                            <p className="font-semibold">
                              Indsendt afvigelse:{" "}
                              <span className="tabular-nums">
                                {formatTimeDa(entry.requested_clock_in_at)} –{" "}
                                {formatTimeDa(entry.requested_clock_out_at)}
                              </span>{" "}
                              ({entry.break_minutes} min pause)
                            </p>
                            {entry.deviation_comment && (
                              <p className="mt-1 text-amber-900">
                                “{entry.deviation_comment}”
                              </p>
                            )}
                          </div>
                        )}

                      {entry.manager_note && (
                        <div className="mt-2 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900">
                          <AlertTriangle
                            className="mt-0.5 h-4 w-4 shrink-0 text-rose-700"
                            aria-hidden={true}
                          />
                          <div>
                            <p className="font-semibold">Besked fra butikschef</p>
                            <p className="mt-0.5">{entry.manager_note}</p>
                          </div>
                        </div>
                      )}
                    </div>

                    <div className="flex shrink-0 items-center sm:justify-end">
                      {locked ? (
                        <span className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-stone-200 bg-stone-50 px-3 py-2 text-xs font-medium text-stone-600">
                          <Lock className="h-3.5 w-3.5" aria-hidden={true} />
                          Låst af butikschef
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => openDeviationModal(entry)}
                          className="inline-flex min-h-[44px] w-full items-center justify-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm font-medium text-stone-800 transition hover:bg-stone-50 sm:w-auto"
                        >
                          <Edit3 className="h-4 w-4" aria-hidden={true} />
                          {entry.status === "AFVIST_RETUR"
                            ? "Ret & genindsend"
                            : "Indsend afvigelse"}
                        </button>
                      )}
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {/* Deviation Submission Modal */}
      {deviationTarget && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-stone-900/50 p-0 sm:items-center sm:p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="deviation-modal-title"
          onClick={(e) => {
            if (e.target === e.currentTarget && !isSubmittingDeviation) {
              setDeviationTarget(null);
            }
          }}
        >
          <div className="w-full max-w-lg rounded-t-2xl bg-white p-5 shadow-xl sm:rounded-2xl sm:p-6">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2
                  id="deviation-modal-title"
                  className="text-lg font-semibold text-brand-900"
                >
                  Indsend tidsafvigelse
                </h2>
                <p className="mt-0.5 text-sm text-stone-600">
                  Angiv de korrekte tider for vagten{" "}
                  {formatDateDa(deviationTarget.clock_in_at)} og beskriv årsagen
                  til butikschefen.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setDeviationTarget(null)}
                disabled={isSubmittingDeviation}
                aria-label="Luk vindue"
                className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100 hover:text-stone-800"
              >
                <X className="h-5 w-5" aria-hidden={true} />
              </button>
            </div>

            {deviationTarget.manager_note && (
              <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900">
                <p className="font-semibold">Butikschefens note:</p>
                <p className="mt-0.5">{deviationTarget.manager_note}</p>
              </div>
            )}

            {devError && (
              <div
                role="alert"
                className="mt-4 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900"
              >
                <AlertCircle
                  className="mt-0.5 h-4 w-4 shrink-0 text-rose-700"
                  aria-hidden={true}
                />
                <p>{devError}</p>
              </div>
            )}

            <form
              onSubmit={(e) => void handleDeviationSubmit(e)}
              className="mt-4 space-y-4"
            >
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor="dev-start"
                    className="block text-sm font-medium text-stone-700"
                  >
                    Anmodet start (dansk tid)
                  </label>
                  <input
                    id="dev-start"
                    type="datetime-local"
                    required
                    value={devStartInput}
                    onChange={(e) => setDevStartInput(e.target.value)}
                    className="mt-1.5 w-full min-h-[44px] rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm tabular-nums text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  />
                </div>
                <div>
                  <label
                    htmlFor="dev-end"
                    className="block text-sm font-medium text-stone-700"
                  >
                    Anmodet slut (dansk tid)
                  </label>
                  <input
                    id="dev-end"
                    type="datetime-local"
                    required
                    value={devEndInput}
                    onChange={(e) => setDevEndInput(e.target.value)}
                    className="mt-1.5 w-full min-h-[44px] rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm tabular-nums text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  />
                </div>
              </div>

              <div>
                <label
                  htmlFor="dev-break"
                  className="block text-sm font-medium text-stone-700"
                >
                  Pause (minutter)
                </label>
                <input
                  id="dev-break"
                  type="number"
                  inputMode="numeric"
                  min={0}
                  max={239}
                  value={devBreakInput}
                  onChange={(e) => setDevBreakInput(e.target.value)}
                  className="mt-1.5 w-full min-h-[44px] rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm tabular-nums text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </div>

              <div>
                <label
                  htmlFor="dev-comment"
                  className="block text-sm font-medium text-stone-700"
                >
                  Begrundelse / kommentar (mindst 3 tegn)
                </label>
                <textarea
                  id="dev-comment"
                  required
                  minLength={3}
                  rows={3}
                  placeholder="F.eks. Glemte at stemple ud efter kasseoptælling kl. 19:15"
                  value={devComment}
                  onChange={(e) => setDevComment(e.target.value)}
                  className="mt-1.5 w-full rounded-xl border border-stone-300 bg-white px-3.5 py-2.5 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </div>

              <div className="flex flex-col-reverse gap-2.5 pt-2 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  onClick={() => setDeviationTarget(null)}
                  disabled={isSubmittingDeviation}
                  className="inline-flex min-h-[44px] items-center justify-center rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700 transition hover:bg-stone-50"
                >
                  Annuller
                </button>
                <button
                  type="submit"
                  disabled={isSubmittingDeviation}
                  className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-xl bg-brand-800 px-5 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-900 disabled:opacity-60"
                >
                  <Send className="h-4 w-4" aria-hidden={true} />
                  {isSubmittingDeviation ? "Indsender…" : "Indsend afvigelse"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
