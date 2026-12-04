/**
 * Real-time "Vagtoversigt" page (tidl. Teamoversigt — T064, T173, T178, US-07, FR-014).
 *
 * Features:
 * - Defaults to "Kun mine vagter" for regular staff (and "Alle i teamet" for Butikschef),
 *   with easy switching to any colleague or the full store team across Day, Week, and Month views.
 * - Clicking any shift (or deep-linking from *Min vagtplan* via `?date=...&shiftId=...`) opens
 *   an accessible `<dialog>` detail modal with co-workers + competencies (GDPR-safe), break &
 *   net hours, *Tjekliste & overlevering*, *Vagtchat*, and direct *Byt vagt* / *Meld syg* actions.
 * - Visually merges contiguous non-sick same-day shifts per employee (`mergeContiguousTeamShifts`).
 * - Auto-refreshes in real time via `/ws` on `schedule.published`, `shift.updated`, and
 *   `swap.updated` events.
 */

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeftRight,
  Calendar,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  Clock,
  Coffee,
  KeyRound,
  Lock,
  MessageSquare,
  Radio,
  RefreshCw,
  ShieldCheck,
  Sprout,
  Thermometer,
  UserCheck,
  Users,
  X,
} from "lucide-react";
import {
  ApiError,
  createSickReport,
  fetchScheduleDetail,
  fetchSchedules,
  fetchSickReports,
} from "../api/client";
import type {
  Competency,
  EmployeeColleagueSummary,
  ScheduleDetail,
  ScheduleSummary,
  ShiftRead,
  SickReportRead,
} from "../api/types";
import { ShiftCard, formatShiftTimeDa } from "../components/ShiftCard";
import { ShiftChecklistHandoverPanel } from "../components/ShiftChecklistHandoverPanel";
import { useAuth } from "../context/AuthContext";
import { useNotifications } from "../context/NotificationContext";
import { mergeContiguousTeamShifts } from "../utils/teamShifts";

type ViewMode = "DAY" | "WEEK" | "MONTH";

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
  const isoDay = (d.getDay() + 6) % 7;
  d.setDate(d.getDate() - isoDay);
  return toIsoDate(d);
}

function getTodayCopenhagenIso(): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Copenhagen",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const y = parts.find((p) => p.type === "year")?.value ?? "2026";
  const m = parts.find((p) => p.type === "month")?.value ?? "01";
  const d = parts.find((p) => p.type === "day")?.value ?? "01";
  return `${y}-${m}-${d}`;
}

function formatDayHeadingDa(dateStr: string): string {
  const formatted = new Intl.DateTimeFormat("da-DK", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  }).format(parseIsoDate(dateStr));
  return formatted.charAt(0).toUpperCase() + formatted.slice(1);
}

function formatShortDateDa(dateStr: string): string {
  return new Intl.DateTimeFormat("da-DK", {
    day: "2-digit",
    month: "short",
  }).format(parseIsoDate(dateStr));
}

function formatMonthHeadingDa(dateStr: string): string {
  const formatted = new Intl.DateTimeFormat("da-DK", {
    month: "long",
    year: "numeric",
  }).format(parseIsoDate(dateStr));
  return formatted.charAt(0).toUpperCase() + formatted.slice(1);
}

function buildMonthGridDates(anchorDate: string): string[] {
  const d = parseIsoDate(anchorDate);
  const firstOfMonth = new Date(d.getFullYear(), d.getMonth(), 1);
  const startIso = mondayOfWeek(toIsoDate(firstOfMonth));
  const dates: string[] = [];
  for (let i = 0; i < 42; i += 1) {
    dates.push(addDays(startIso, i));
  }
  return dates;
}

function competencyMetaDa(comp: Competency): {
  label: string;
  Icon: typeof KeyRound;
} {
  switch (comp) {
    case "AABNE_LUKKEANSVARLIG":
      return { label: "Nøglebærer", Icon: KeyRound };
    case "ERFAREN":
      return { label: "Erfaren", Icon: ShieldCheck };
    case "NYANSAT":
      return { label: "Nyansat", Icon: Sprout };
  }
}

function computeNetHours(shift: ShiftRead): number {
  const grossMinutes = Math.max(
    0,
    (new Date(shift.ends_at).getTime() - new Date(shift.starts_at).getTime()) /
      60000
  );
  return Math.max(0, (grossMinutes - shift.break_minutes) / 60);
}

function formatHoursDa(hours: number): string {
  return `${hours.toFixed(1).replace(".", ",")} t`;
}

export function TeamoversigtPage() {
  const { user, isManager } = useAuth();
  const { subscribeWsEvent, wsStatus, pushToast } = useNotifications();
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedDate = searchParams.get("date");
  const requestedShiftId = searchParams.get("shiftId");

  const todayIso = getTodayCopenhagenIso();

  const [schedules, setSchedules] = useState<ScheduleSummary[]>([]);
  const [selectedScheduleId, setSelectedScheduleId] = useState<string | null>(
    null
  );
  const [detail, setDetail] = useState<ScheduleDetail | null>(null);
  const [sickReports, setSickReports] = useState<SickReportRead[]>([]);
  const [viewMode, setViewMode] = useState<ViewMode>("WEEK");
  const [focusDate, setFocusDate] = useState<string>(
    requestedDate ?? todayIso
  );
  // Staff see their own shifts first ("MINE") and can switch to colleague or full team;
  // Managers start on full team ("ALL") (T178).
  const [employeeFilter, setEmployeeFilter] = useState<string>(
    isManager ? "ALL" : "MINE"
  );

  // Shift detail dialog state (T178)
  const [selectedShift, setSelectedShift] = useState<ShiftRead | null>(null);
  const [activeSubShiftId, setActiveSubShiftId] = useState<string | null>(null);
  const [sickConfirmOpen, setSickConfirmOpen] = useState(false);
  const [sickNote, setSickNote] = useState("");
  const [sickSubmitting, setSickSubmitting] = useState(false);
  const [sickErrorDa, setSickErrorDa] = useState<string | null>(null);
  const detailDialogRef = useRef<HTMLDialogElement | null>(null);
  const detailPointerDownOutsideRef = useRef(false);
  const handledDeepLinkShiftRef = useRef<string | null>(null);

  const [isLoadingSchedules, setIsLoadingSchedules] = useState(true);
  const [isLoadingDetail, setIsLoadingDetail] = useState(false);
  const [errorDa, setErrorDa] = useState<string | null>(null);

  const loadSchedules = useCallback(
    async (opts?: { silent?: boolean }) => {
      if (!opts?.silent) {
        setIsLoadingSchedules(true);
      }
      setErrorDa(null);
      try {
        const [all, mySick] = await Promise.all([
          fetchSchedules(),
          fetchSickReports().catch(() => []),
        ]);
        const published = all.filter((s) => s.status === "UDGIVET");
        setSchedules(published);
        setSickReports(mySick);
        setSelectedScheduleId((prev) => {
          if (requestedDate) {
            const matchingReq = published.find(
              (s) => s.start_date <= requestedDate && s.end_date >= requestedDate
            );
            if (matchingReq) {
              return matchingReq.id;
            }
          }
          if (prev && published.some((s) => s.id === prev)) {
            return prev;
          }
          const current = published.find(
            (s) => s.start_date <= todayIso && s.end_date >= todayIso
          );
          return (current ?? published[0])?.id ?? null;
        });
      } catch (err) {
        setErrorDa(
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke hente udgivne vagtplaner."
        );
      } finally {
        setIsLoadingSchedules(false);
      }
    },
    [todayIso, requestedDate]
  );

  const loadDetail = useCallback(
    async (scheduleId: string, opts?: { silent?: boolean }) => {
      if (!opts?.silent) {
        setIsLoadingDetail(true);
      }
      setErrorDa(null);
      try {
        const fetched = await fetchScheduleDetail(scheduleId);
        setDetail(fetched);
      } catch (err) {
        setErrorDa(
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke indlæse vagtoversigten for vagtplanen."
        );
      } finally {
        setIsLoadingDetail(false);
      }
    },
    []
  );

  useEffect(() => {
    void loadSchedules();
  }, [loadSchedules]);

  useEffect(() => {
    if (!selectedScheduleId) {
      setDetail(null);
      return;
    }
    void loadDetail(selectedScheduleId);
  }, [selectedScheduleId, loadDetail]);

  // Keep focusDate within newly selected schedule range if outside
  useEffect(() => {
    if (!detail) {
      return;
    }
    if (
      requestedDate &&
      requestedDate >= detail.start_date &&
      requestedDate <= detail.end_date
    ) {
      setFocusDate(requestedDate);
      return;
    }
    if (todayIso >= detail.start_date && todayIso <= detail.end_date) {
      setFocusDate((prev) =>
        prev >= detail.start_date && prev <= detail.end_date ? prev : todayIso
      );
    } else {
      setFocusDate((prev) =>
        prev >= detail.start_date && prev <= detail.end_date
          ? prev
          : detail.start_date
      );
    }
  }, [detail, todayIso, requestedDate]);

  // Open detail modal automatically when deep-linked from Min vagtplan (?shiftId=...)
  useEffect(() => {
    if (
      !detail ||
      !requestedShiftId ||
      handledDeepLinkShiftRef.current === requestedShiftId
    ) {
      return;
    }
    const target = detail.shifts.find((s) => s.id === requestedShiftId);
    if (!target) return;
    handledDeepLinkShiftRef.current = requestedShiftId;
    const mergedMatches = mergeContiguousTeamShifts(
      detail.shifts.filter(
        (s) =>
          s.local_date === target.local_date &&
          s.employee?.id === target.employee?.id
      )
    );
    const mergedTarget =
      mergedMatches.find(
        (s) =>
          Date.parse(s.starts_at) <= Date.parse(target.starts_at) &&
          Date.parse(s.ends_at) >= Date.parse(target.ends_at)
      ) ?? target;
    setFocusDate(target.local_date);
    setSelectedShift(mergedTarget);
    setActiveSubShiftId(target.id);
    setSickConfirmOpen(false);
    setSickErrorDa(null);
    setSickNote("");
  }, [detail, requestedShiftId]);

  // Native <dialog> open/close lifecycle for shift detail modal
  useEffect(() => {
    const dialog = detailDialogRef.current;
    if (!dialog) return;
    if (selectedShift) {
      if (!dialog.open) {
        dialog.showModal();
      }
    } else if (dialog.open) {
      dialog.close();
    }
  }, [selectedShift]);

  const closeShiftDetail = () => {
    setSelectedShift(null);
    setActiveSubShiftId(null);
    setSickConfirmOpen(false);
    setSickErrorDa(null);
    setSickNote("");
    if (searchParams.has("shiftId") || searchParams.has("date")) {
      const next = new URLSearchParams(searchParams);
      next.delete("shiftId");
      next.delete("date");
      setSearchParams(next, { replace: true });
    }
  };

  const openShiftDetail = (shift: ShiftRead) => {
    setSelectedShift(shift);
    setActiveSubShiftId(shift.id);
    setSickConfirmOpen(false);
    setSickErrorDa(null);
    setSickNote("");
  };

  // Real-time WebSocket auto-refresh
  useEffect(() => {
    return subscribeWsEvent((envelope) => {
      if (envelope.event === "schedule.published") {
        void loadSchedules({ silent: true });
        if (selectedScheduleId) {
          void loadDetail(selectedScheduleId, { silent: true });
        }
      } else if (
        envelope.event === "shift.updated" ||
        envelope.event === "swap.updated"
      ) {
        if (selectedScheduleId) {
          void loadDetail(selectedScheduleId, { silent: true });
        }
      }
    });
  }, [subscribeWsEvent, loadSchedules, loadDetail, selectedScheduleId]);

  const teamMembers = useMemo(() => {
    if (!detail) {
      return [];
    }
    const map = new Map<string, string>();
    for (const shift of detail.shifts) {
      if (shift.employee) {
        map.set(shift.employee.id, shift.employee.full_name);
      }
    }
    return Array.from(map.entries())
      .map(([id, fullName]) => ({ id, fullName }))
      .sort((a, b) => a.fullName.localeCompare(b.fullName, "da"));
  }, [detail]);

  const filteredShifts = useMemo(() => {
    if (!detail) {
      return [];
    }
    if (employeeFilter === "ALL") {
      return detail.shifts;
    }
    if (employeeFilter === "MINE") {
      return detail.shifts.filter((s) => s.employee?.id === user?.id);
    }
    return detail.shifts.filter((s) => s.employee?.id === employeeFilter);
  }, [detail, employeeFilter, user?.id]);

  const shiftsByDate = useMemo(() => {
    const mergedShifts = mergeContiguousTeamShifts(filteredShifts);
    const grouped = new Map<string, ShiftRead[]>();
    for (const shift of mergedShifts) {
      const list = grouped.get(shift.local_date) ?? [];
      list.push(shift);
      grouped.set(shift.local_date, list);
    }
    return grouped;
  }, [filteredShifts]);

  const weekDates = useMemo(() => {
    const monday = mondayOfWeek(focusDate);
    return Array.from({ length: 7 }, (_, i) => addDays(monday, i));
  }, [focusDate]);

  const monthDates = useMemo(
    () => buildMonthGridDates(focusDate),
    [focusDate]
  );

  const navigateRange = (direction: -1 | 1) => {
    if (viewMode === "DAY") {
      setFocusDate((prev) => addDays(prev, direction));
    } else if (viewMode === "WEEK") {
      setFocusDate((prev) => addDays(prev, direction * 7));
    } else {
      const d = parseIsoDate(focusDate);
      const next = new Date(d.getFullYear(), d.getMonth() + direction, 1);
      setFocusDate(toIsoDate(next));
    }
  };

  const jumpToToday = () => {
    if (detail && (todayIso < detail.start_date || todayIso > detail.end_date)) {
      setFocusDate(detail.start_date);
      return;
    }
    setFocusDate(todayIso);
  };

  const rangeLabel = useMemo(() => {
    if (viewMode === "DAY") {
      return formatDayHeadingDa(focusDate);
    }
    if (viewMode === "WEEK") {
      return `${formatShortDateDa(weekDates[0])} – ${formatShortDateDa(weekDates[6])}`;
    }
    return formatMonthHeadingDa(focusDate);
  }, [viewMode, focusDate, weekDates]);

  const activeSickShiftIds = useMemo(() => {
    const set = new Set<string>();
    for (const report of sickReports) {
      if (
        (!user || report.employee_id === user.id) &&
        (report.status === "AFVENTER_CHEF" || report.status === "GODKENDT")
      ) {
        set.add(report.shift_id);
      }
    }
    return set;
  }, [sickReports, user]);

  // Resolve underlying DB shifts for a potentially merged selected shift
  const selectedUnderlyingShifts = useMemo(() => {
    if (!selectedShift) return [];
    if (!detail || !selectedShift.employee || selectedShift.is_sick_reported || selectedShift.open_status !== "NONE") {
      return [selectedShift];
    }
    const selStart = Date.parse(selectedShift.starts_at);
    const selEnd = Date.parse(selectedShift.ends_at);
    const matches = detail.shifts
      .filter(
        (s) =>
          s.local_date === selectedShift.local_date &&
          s.employee?.id === selectedShift.employee?.id &&
          !s.is_sick_reported &&
          s.open_status === "NONE" &&
          Date.parse(s.starts_at) >= selStart &&
          Date.parse(s.ends_at) <= selEnd
      )
      .sort((a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at));
    return matches.length > 0 ? matches : [selectedShift];
  }, [selectedShift, detail]);

  const activeSubShift = useMemo(() => {
    if (selectedUnderlyingShifts.length === 0) return selectedShift;
    return (
      selectedUnderlyingShifts.find((s) => s.id === activeSubShiftId) ??
      selectedUnderlyingShifts[0]
    );
  }, [selectedUnderlyingShifts, activeSubShiftId, selectedShift]);

  // Compute overlapping co-workers (GDPR-safe: name & competencies only) from day shifts
  const selectedCoWorkers = useMemo<
    Array<{ colleague: EmployeeColleagueSummary; timeLabel: string }>
  >(() => {
    if (!selectedShift) return [];
    if (!detail) {
      return selectedShift.co_workers.map((cw) => ({
        colleague: cw,
        timeLabel: "",
      }));
    }
    const selStart = Date.parse(selectedShift.starts_at);
    const selEnd = Date.parse(selectedShift.ends_at);
    const byEmpId = new Map<
      string,
      { colleague: EmployeeColleagueSummary; timeLabel: string }
    >();
    for (const other of detail.shifts) {
      if (
        other.local_date !== selectedShift.local_date ||
        !other.employee ||
        other.employee.id === selectedShift.employee?.id ||
        other.is_sick_reported
      ) {
        continue;
      }
      const oStart = Date.parse(other.starts_at);
      const oEnd = Date.parse(other.ends_at);
      if (oStart < selEnd && oEnd > selStart) {
        const existing = byEmpId.get(other.employee.id);
        const span = `${formatShiftTimeDa(other.starts_at)}–${formatShiftTimeDa(other.ends_at)}`;
        if (!existing) {
          byEmpId.set(other.employee.id, {
            colleague: other.employee,
            timeLabel: span,
          });
        } else {
          existing.timeLabel = `${existing.timeLabel}, ${span}`;
        }
      }
    }
    if (byEmpId.size === 0 && selectedShift.co_workers.length > 0) {
      return selectedShift.co_workers.map((cw) => ({
        colleague: cw,
        timeLabel: "",
      }));
    }
    return Array.from(byEmpId.values()).sort((a, b) =>
      a.colleague.full_name.localeCompare(b.colleague.full_name, "da")
    );
  }, [selectedShift, detail]);

  const handleSubmitSickFromDetail = async () => {
    if (selectedUnderlyingShifts.length === 0) return;
    setSickSubmitting(true);
    setSickErrorDa(null);
    try {
      const ids = selectedUnderlyingShifts.map((s) => s.id);
      const created = await createSickReport({
        shift_ids: ids,
        note: sickNote.trim() ? sickNote.trim() : null,
      });
      const isDirectApproved = created.every((r) => r.status === "GODKENDT");
      pushToast({
        titleDa: isDirectApproved
          ? "Sygemelding registreret"
          : "Sygemelding sendt til butikschefen",
        bodyDa: isDirectApproved
          ? "Vagten er nu markeret som sygemeldt."
          : "Din sygemelding afventer chefens godkendelse.",
        linkPath: "/utilgaengelighed",
        variant: "success",
      });
      closeShiftDetail();
      await loadSchedules({ silent: true });
      if (selectedScheduleId) {
        await loadDetail(selectedScheduleId, { silent: true });
      }
    } catch (err) {
      setSickErrorDa(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke indsende sygemeldingen. Prøv igen."
      );
    } finally {
      setSickSubmitting(false);
    }
  };

  const renderShiftItem = (shift: ShiftRead, compact = false) => {
    const isOwn = Boolean(user && shift.employee?.id === user.id);
    return (
      <div
        key={shift.id}
        className={
          isOwn && employeeFilter !== "MINE"
            ? "rounded-xl ring-2 ring-brand-600/40 ring-offset-1"
            : undefined
        }
      >
        <ShiftCard
          shift={shift}
          compact={compact}
          showChatLink={false}
          onClick={(clicked) => openShiftDetail(clicked)}
        />
        {isOwn && employeeFilter !== "MINE" && (
          <div className="mt-1 flex items-center gap-1 px-1 text-[11px] font-semibold text-brand-800">
            <UserCheck className="h-3 w-3 shrink-0" aria-hidden={true} />
            Din vagt
          </div>
        )}
      </div>
    );
  };

  const focusMonthPrefix = focusDate.slice(0, 7);
  const selectedDayShifts = shiftsByDate.get(focusDate) ?? [];

  return (
    <div className="space-y-5">
      {/* Top Quick-Switch & Live Status */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div
          role="tablist"
          aria-label="Vagtplanvisning"
          className="inline-flex w-full rounded-xl border border-stone-200 bg-white p-1 shadow-sm sm:w-auto"
        >
          <Link
            to="/min-vagtplan"
            role="tab"
            aria-selected={false}
            className="flex min-h-[40px] flex-1 items-center justify-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-medium text-stone-600 transition hover:bg-stone-100 hover:text-stone-900 sm:flex-none"
          >
            <Calendar className="h-4 w-4 shrink-0" aria-hidden={true} />
            Min vagtplan
          </Link>
          <span
            role="tab"
            aria-selected={true}
            className="flex min-h-[40px] flex-1 items-center justify-center gap-1.5 rounded-lg bg-brand-800 px-3.5 py-2 text-sm font-semibold text-white sm:flex-none"
          >
            <Users className="h-4 w-4 shrink-0" aria-hidden={true} />
            Vagtoversigt
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span
            className={[
              "inline-flex min-h-[36px] items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold",
              wsStatus === "connected"
                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                : "border-stone-200 bg-white text-stone-600",
            ].join(" ")}
          >
            <Radio
              className={`h-3.5 w-3.5 ${wsStatus === "connected" ? "text-emerald-600" : "text-stone-400"}`}
              aria-hidden={true}
            />
            {wsStatus === "connected"
              ? "Opdateres i realtid"
              : "Synkroniserer…"}
          </span>

          {isManager && (
            <Link
              to="/planlaegger"
              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-brand-200 bg-brand-50 px-3.5 py-2 text-xs font-semibold text-brand-900 transition hover:bg-brand-100"
            >
              <CalendarDays className="h-4 w-4" aria-hidden={true} />
              Redigér i planlægger
            </Link>
          )}

          <button
            type="button"
            onClick={() => {
              void loadSchedules({ silent: true });
              if (selectedScheduleId) {
                void loadDetail(selectedScheduleId, { silent: true });
              }
            }}
            disabled={isLoadingDetail}
            aria-label="Opdatér vagtoversigt"
            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-1.5 rounded-xl border border-stone-200 bg-white px-3 py-2 text-sm font-medium text-stone-700 shadow-sm transition hover:bg-stone-50 disabled:opacity-60"
          >
            <RefreshCw
              className={`h-4 w-4 ${isLoadingDetail ? "animate-spin" : ""}`}
              aria-hidden={true}
            />
            <span className="hidden sm:inline">Opdatér</span>
          </button>
        </div>
      </div>

      {/* Error State */}
      {errorDa && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-900"
        >
          <AlertTriangle
            className="mt-0.5 h-4 w-4 shrink-0 text-red-700"
            aria-hidden={true}
          />
          <div className="min-w-0 flex-1">
            <p className="font-semibold">Kunne ikke indlæse vagtoversigten</p>
            <p className="mt-0.5 text-xs text-red-800">{errorDa}</p>
          </div>
        </div>
      )}

      {isLoadingSchedules ? (
        <div className="space-y-3" aria-busy="true">
          <div className="h-16 animate-pulse rounded-2xl border border-stone-200 bg-white" />
          <div className="h-64 animate-pulse rounded-2xl border border-stone-200 bg-white" />
        </div>
      ) : schedules.length === 0 ? (
        <section className="rounded-2xl border border-dashed border-stone-300 bg-white p-8 text-center shadow-sm">
          <Users
            className="mx-auto h-10 w-10 text-stone-400"
            aria-hidden={true}
          />
          <h2 className="mt-3 text-base font-semibold text-stone-900">
            Ingen udgivet vagtplan endnu
          </h2>
          <p className="mx-auto mt-1 max-w-md text-sm text-stone-600">
            Så snart butikschefen udgiver vagtplanen, vises hele butiksteamets
            vagter her i realtid.
          </p>
        </section>
      ) : (
        <>
          {/* Schedule Selector, Colleague Filter & View Mode Controls */}
          <section className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm space-y-3">
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <div>
                <label
                  htmlFor="team-schedule-select"
                  className="block text-xs font-semibold text-stone-600"
                >
                  Udgivet vagtplan
                </label>
                <select
                  id="team-schedule-select"
                  value={selectedScheduleId ?? ""}
                  onChange={(e) => setSelectedScheduleId(e.target.value)}
                  className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm font-medium text-stone-900 focus:border-brand-700 focus:outline-none"
                >
                  {schedules.map((sched) => (
                    <option key={sched.id} value={sched.id}>
                      {sched.name} ({formatShortDateDa(sched.start_date)} –{" "}
                      {formatShortDateDa(sched.end_date)})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label
                  htmlFor="team-employee-filter"
                  className="block text-xs font-semibold text-stone-600"
                >
                  Filtrér efter medarbejder
                </label>
                <select
                  id="team-employee-filter"
                  value={employeeFilter}
                  onChange={(e) => setEmployeeFilter(e.target.value)}
                  className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm font-medium text-stone-900 focus:border-brand-700 focus:outline-none"
                >
                  <option value="MINE">Kun mine vagter</option>
                  <option value="ALL">Alle i teamet</option>
                  {teamMembers.map((member) => (
                    <option key={member.id} value={member.id}>
                      {member.fullName}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="flex flex-col gap-3 border-t border-stone-100 pt-3 sm:flex-row sm:items-center sm:justify-between">
              {/* View Mode Switcher */}
              <div className="inline-flex rounded-xl border border-stone-200 bg-stone-50 p-1">
                {(
                  [
                    { key: "DAY", label: "Dag" },
                    { key: "WEEK", label: "Uge" },
                    { key: "MONTH", label: "Måned" },
                  ] as const
                ).map((mode) => (
                  <button
                    key={mode.key}
                    type="button"
                    onClick={() => setViewMode(mode.key)}
                    className={[
                      "min-h-[40px] flex-1 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition sm:flex-none sm:text-sm",
                      viewMode === mode.key
                        ? "bg-brand-800 text-white shadow-sm"
                        : "text-stone-600 hover:bg-white hover:text-stone-900",
                    ].join(" ")}
                  >
                    {mode.label}
                  </button>
                ))}
              </div>

              {/* Date Range Navigation */}
              <div className="flex items-center justify-between gap-2 sm:justify-end">
                <button
                  type="button"
                  onClick={() => navigateRange(-1)}
                  aria-label="Forrige periode"
                  className="inline-flex h-11 w-11 items-center justify-center rounded-xl border border-stone-200 bg-white text-stone-700 hover:bg-stone-50"
                >
                  <ChevronLeft className="h-4 w-4" aria-hidden={true} />
                </button>
                <button
                  type="button"
                  onClick={jumpToToday}
                  className="min-h-[44px] rounded-xl border border-stone-200 bg-white px-3 text-xs font-semibold text-stone-800 hover:bg-stone-50"
                >
                  I dag
                </button>
                <span className="min-w-0 truncate text-center text-sm font-semibold text-stone-900 sm:min-w-[160px]">
                  {rangeLabel}
                </span>
                <button
                  type="button"
                  onClick={() => navigateRange(1)}
                  aria-label="Næste periode"
                  className="inline-flex h-11 w-11 items-center justify-center rounded-xl border border-stone-200 bg-white text-stone-700 hover:bg-stone-50"
                >
                  <ChevronRight className="h-4 w-4" aria-hidden={true} />
                </button>
              </div>
            </div>
          </section>

          {/* Schedule Content */}
          {isLoadingDetail || !detail ? (
            <div className="h-64 animate-pulse rounded-2xl border border-stone-200 bg-white" />
          ) : viewMode === "DAY" ? (
            /* DAY VIEW */
            <section
              aria-label={`Dagsvisning ${focusDate}`}
              className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm"
            >
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-stone-100 pb-3">
                <h2 className="text-base font-semibold text-stone-900">
                  {formatDayHeadingDa(focusDate)}
                </h2>
                <span className="rounded-full bg-stone-100 px-2.5 py-1 text-xs font-semibold text-stone-700">
                  {selectedDayShifts.length}{" "}
                  {selectedDayShifts.length === 1 ? "vagt" : "vagter"}
                </span>
              </div>

              {selectedDayShifts.length === 0 ? (
                <p className="py-8 text-center text-sm text-stone-500">
                  Ingen udgivne vagter denne dag.
                </p>
              ) : (
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  {selectedDayShifts.map((shift) => renderShiftItem(shift))}
                </div>
              )}
            </section>
          ) : viewMode === "WEEK" ? (
            /* WEEK VIEW */
            <section
              aria-label="Ugevisning for teamet"
              className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-7"
            >
              {weekDates.map((dateStr, idx) => {
                const dayShifts = shiftsByDate.get(dateStr) ?? [];
                const isToday = dateStr === todayIso;
                return (
                  <div
                    key={dateStr}
                    className={[
                      "flex flex-col rounded-2xl border bg-white p-3 shadow-sm",
                      isToday
                        ? "border-brand-500 ring-1 ring-brand-500/30"
                        : "border-stone-200",
                    ].join(" ")}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        setFocusDate(dateStr);
                        setViewMode("DAY");
                      }}
                      className="mb-2.5 flex min-h-[44px] items-center justify-between border-b border-stone-100 pb-2 text-left"
                    >
                      <div>
                        <p className="text-xs font-semibold uppercase tracking-wide text-stone-500">
                          {WEEKDAY_SHORT_DA[idx]}
                        </p>
                        <p className="text-sm font-semibold text-stone-900">
                          {formatShortDateDa(dateStr)}
                        </p>
                      </div>
                      <span
                        className={[
                          "rounded-full px-2 py-0.5 text-[11px] font-semibold",
                          isToday
                            ? "bg-brand-800 text-white"
                            : "bg-stone-100 text-stone-700",
                        ].join(" ")}
                      >
                        {dayShifts.length}
                      </span>
                    </button>

                    {dayShifts.length === 0 ? (
                      <p className="py-4 text-center text-xs text-stone-400">
                        Ingen vagter
                      </p>
                    ) : (
                      <div className="space-y-2">
                        {dayShifts.map((shift) => renderShiftItem(shift, true))}
                      </div>
                    )}
                  </div>
                );
              })}
            </section>
          ) : (
            /* MONTH VIEW (mobile-safe grid + selected day details panel) */
            <div className="space-y-4">
              <section
                aria-label="Månedsvisning for teamet"
                className="rounded-2xl border border-stone-200 bg-white p-3 shadow-sm sm:p-4"
              >
                <div className="grid grid-cols-7 gap-1 text-center text-[11px] font-semibold uppercase tracking-wide text-stone-500">
                  {WEEKDAY_SHORT_DA.map((dayName) => (
                    <div key={dayName} className="py-1.5">
                      {dayName}
                    </div>
                  ))}
                </div>

                <div className="mt-1 grid grid-cols-7 gap-1">
                  {monthDates.map((dateStr) => {
                    const dayShifts = shiftsByDate.get(dateStr) ?? [];
                    const inCurrentMonth =
                      dateStr.slice(0, 7) === focusMonthPrefix;
                    const isSelected = dateStr === focusDate;
                    const isToday = dateStr === todayIso;
                    const hasOwnShift = dayShifts.some(
                      (s) => user && s.employee?.id === user.id
                    );
                    const dayNum = Number(dateStr.slice(8, 10));

                    return (
                      <button
                        key={dateStr}
                        type="button"
                        onClick={() => setFocusDate(dateStr)}
                        aria-pressed={isSelected}
                        className={[
                          "flex min-h-[56px] flex-col items-start justify-between rounded-xl border p-1.5 text-left transition sm:min-h-[82px] sm:p-2",
                          isSelected
                            ? "border-brand-700 bg-brand-50/70 ring-1 ring-brand-700"
                            : isToday
                              ? "border-brand-300 bg-brand-50/30"
                              : "border-stone-200 bg-white hover:bg-stone-50",
                          !inCurrentMonth ? "opacity-45" : "",
                        ].join(" ")}
                      >
                        <div className="flex w-full items-center justify-between gap-1">
                          <span
                            className={[
                              "text-xs font-semibold",
                              isToday ? "text-brand-800" : "text-stone-900",
                            ].join(" ")}
                          >
                            {dayNum}
                          </span>
                          {hasOwnShift && (
                            <span
                              title="Du har vagt denne dag"
                              className="h-2 w-2 rounded-full bg-brand-700"
                            />
                          )}
                        </div>

                        {dayShifts.length > 0 && (
                          <div className="mt-1 w-full space-y-0.5">
                            <span className="inline-block rounded bg-stone-100 px-1.5 py-0.5 text-[10px] font-semibold text-stone-700 sm:hidden">
                              {dayShifts.length}
                            </span>
                            <div className="hidden space-y-0.5 sm:block">
                              {dayShifts.slice(0, 2).map((s) => (
                                <div
                                  key={s.id}
                                  style={{ borderLeftColor: s.color_hex }}
                                  className="truncate rounded border-l-2 bg-stone-50 px-1 py-0.5 text-[10px] font-medium text-stone-800"
                                >
                                  {s.employee
                                    ? s.employee.full_name.split(" ")[0]
                                    : "Ikke tildelt"}
                                </div>
                              ))}
                              {dayShifts.length > 2 && (
                                <p className="text-[10px] font-medium text-stone-500">
                                  +{dayShifts.length - 2} flere
                                </p>
                              )}
                            </div>
                          </div>
                        )}
                      </button>
                    );
                  })}
                </div>
              </section>

              {/* Selected Day Detail under Month Grid */}
              <section className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-stone-900">
                    Vagter d. {formatDayHeadingDa(focusDate)}
                  </h3>
                  <span className="rounded-full bg-stone-100 px-2.5 py-0.5 text-xs font-semibold text-stone-700">
                    {selectedDayShifts.length}{" "}
                    {selectedDayShifts.length === 1 ? "vagt" : "vagter"}
                  </span>
                </div>
                {selectedDayShifts.length === 0 ? (
                  <p className="py-4 text-center text-sm text-stone-500">
                    Ingen udgivne vagter valgte dato.
                  </p>
                ) : (
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    {selectedDayShifts.map((shift) => renderShiftItem(shift))}
                  </div>
                )}
              </section>
            </div>
          )}
        </>
      )}

      {/* Full Shift Detail Modal (<dialog>, T178) */}
      <dialog
        ref={detailDialogRef}
        aria-labelledby="shift-detail-dialog-title"
        onClose={closeShiftDetail}
        onPointerDown={(e) => {
          const dialog = detailDialogRef.current;
          if (!dialog) return;
          const r = dialog.getBoundingClientRect();
          detailPointerDownOutsideRef.current =
            e.clientX < r.left ||
            e.clientX > r.right ||
            e.clientY < r.top ||
            e.clientY > r.bottom;
        }}
        onPointerUp={(e) => {
          const dialog = detailDialogRef.current;
          if (!dialog || !detailPointerDownOutsideRef.current) return;
          const r = dialog.getBoundingClientRect();
          const outside =
            e.clientX < r.left ||
            e.clientX > r.right ||
            e.clientY < r.top ||
            e.clientY > r.bottom;
          detailPointerDownOutsideRef.current = false;
          if (outside) {
            closeShiftDetail();
          }
        }}
        className="origin-modal m-auto max-h-[90vh] w-[calc(100%-1.5rem)] max-w-xl overflow-y-auto rounded-3xl border border-stone-200 bg-white p-5 text-stone-900 shadow-2xl sm:p-6"
      >
        {selectedShift &&
          (() => {
            const primaryShift = activeSubShift ?? selectedShift;
            const isOwn = Boolean(
              user && selectedShift.employee?.id === user.id
            );
            const canOpenChat =
              isManager || isOwn || selectedShift.open_status !== "NONE";
            const canViewChecklist = isManager || isOwn;
            const nowMs = Date.now();
            const hasPendingSick = selectedUnderlyingShifts.some((s) =>
              activeSickShiftIds.has(s.id)
            );
            const canSwapOwnShift =
              isOwn &&
              !selectedShift.is_sick_reported &&
              !hasPendingSick &&
              new Date(primaryShift.starts_at).getTime() > nowMs;
            const canReportSick =
              isOwn &&
              !selectedShift.is_sick_reported &&
              !hasPendingSick &&
              new Date(selectedShift.ends_at).getTime() >= nowMs;
            const netHours = computeNetHours(selectedShift);

            return (
              <div className="space-y-4">
                {/* Header */}
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        style={
                          {
                            backgroundColor: `${selectedShift.color_hex}1A`,
                            color: selectedShift.color_hex,
                            "--shift-color": selectedShift.color_hex,
                          } as CSSProperties
                        }
                        className="shift-type-badge inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold"
                      >
                        {selectedShift.shift_type_name_da}
                      </span>
                      {isOwn && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-brand-100 px-2.5 py-0.5 text-xs font-semibold text-brand-900">
                          <UserCheck className="h-3 w-3" aria-hidden={true} />
                          Din vagt
                        </span>
                      )}
                    </div>
                    <h2
                      id="shift-detail-dialog-title"
                      className="mt-2 text-lg font-bold text-stone-950"
                    >
                      {formatDayHeadingDa(selectedShift.local_date)}
                    </h2>
                    <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm tabular-nums text-stone-700">
                      <span className="inline-flex items-center gap-1.5 font-semibold text-stone-900">
                        <Clock
                          className="h-4 w-4 text-brand-700"
                          aria-hidden={true}
                        />
                        {formatShiftTimeDa(selectedShift.starts_at)}–
                        {formatShiftTimeDa(selectedShift.ends_at)}
                      </span>
                      <span className="text-xs text-stone-600">
                        ({formatHoursDa(netHours)} netto)
                      </span>
                      <span className="inline-flex items-center gap-1 text-xs text-stone-600">
                        <Coffee className="h-3.5 w-3.5" aria-hidden={true} />
                        {selectedShift.break_minutes > 0
                          ? `Pause: ${selectedShift.break_minutes} min.`
                          : "Ingen pause"}
                      </span>
                    </div>
                  </div>
                  <button
                    type="button"
                    autoFocus
                    onClick={closeShiftDetail}
                    aria-label="Luk vagtdetaljer"
                    className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100"
                  >
                    <X className="h-5 w-5" aria-hidden={true} />
                  </button>
                </div>

                {/* Assigned Employee & Competencies */}
                <div className="rounded-2xl border border-stone-200 bg-stone-50 p-3.5">
                  <p className="text-xs font-semibold uppercase tracking-wide text-stone-500">
                    Medarbejder
                  </p>
                  {selectedShift.employee ? (
                    <div className="mt-1.5 flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-stone-900">
                        {selectedShift.employee.full_name}
                      </span>
                      {selectedShift.employee.competencies.map((comp) => {
                        const { label, Icon } = competencyMetaDa(comp);
                        return (
                          <span
                            key={comp}
                            className="inline-flex items-center gap-1 rounded-full bg-white px-2 py-0.5 text-[11px] font-medium text-stone-700 ring-1 ring-stone-200"
                          >
                            <Icon className="h-3 w-3" aria-hidden={true} />
                            {label}
                          </span>
                        );
                      })}
                    </div>
                  ) : (
                    <p className="mt-1 text-sm font-semibold text-red-800">
                      Ikke tildelt
                    </p>
                  )}
                  {selectedShift.notes && (
                    <p className="mt-2 text-xs text-stone-700">
                      <span className="font-semibold text-stone-800">Note: </span>
                      {selectedShift.notes}
                    </p>
                  )}
                </div>

                {/* Merged Shift Sub-selector (when contiguous shifts were visually combined) */}
                {selectedUnderlyingShifts.length > 1 && (
                  <div className="rounded-2xl border border-stone-200 bg-stone-50 p-3">
                    <p className="text-xs font-semibold text-stone-600">
                      Sammenhængende delvagter denne dag:
                    </p>
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {selectedUnderlyingShifts.map((sub) => (
                        <button
                          key={sub.id}
                          type="button"
                          onClick={() => setActiveSubShiftId(sub.id)}
                          className={[
                            "min-h-[36px] rounded-lg border px-2.5 py-1 text-xs font-semibold tabular-nums transition",
                            primaryShift.id === sub.id
                              ? "border-brand-700 bg-brand-800 text-white"
                              : "border-stone-300 bg-white text-stone-700 hover:bg-stone-100",
                          ].join(" ")}
                        >
                          {sub.shift_type_name_da} ·{" "}
                          {formatShiftTimeDa(sub.starts_at)}–
                          {formatShiftTimeDa(sub.ends_at)}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {/* Overlapping Co-Workers (GDPR-safe: name + competencies + shift time ONLY) */}
                <div className="rounded-2xl border border-stone-200 bg-white p-3.5">
                  <p className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-stone-500">
                    <Users className="h-3.5 w-3.5" aria-hidden={true} />
                    På vagt sammen med
                  </p>
                  {selectedCoWorkers.length === 0 ? (
                    <p className="mt-1.5 text-xs text-stone-500">
                      Ingen overlappende kolleger registreret på denne vagt.
                    </p>
                  ) : (
                    <ul className="mt-2 space-y-1.5">
                      {selectedCoWorkers.map(({ colleague, timeLabel }) => (
                        <li
                          key={colleague.id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-stone-200 bg-stone-50 px-3 py-2 text-xs"
                        >
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-semibold text-stone-900">
                              {colleague.full_name}
                            </span>
                            {colleague.competencies.map((comp) => {
                              const { label, Icon } = competencyMetaDa(comp);
                              return (
                                <span
                                  key={comp}
                                  className="inline-flex items-center gap-0.5 rounded-full bg-white px-1.5 py-0.5 text-[10px] font-medium text-stone-600 ring-1 ring-stone-200"
                                >
                                  <Icon
                                    className="h-2.5 w-2.5 shrink-0"
                                    aria-hidden={true}
                                  />
                                  {label}
                                </span>
                              );
                            })}
                          </div>
                          {timeLabel && (
                            <span className="font-medium tabular-nums text-stone-600">
                              {timeLabel}
                            </span>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                {/* Direct Actions: Vagtchat, Byt vagt, Meld syg */}
                {(canOpenChat || canSwapOwnShift || canReportSick) && (
                  <div className="flex flex-wrap gap-2">
                    {canOpenChat && (
                      <Link
                        to={`/chat?shiftId=${primaryShift.id}`}
                        className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl border border-brand-200 bg-brand-50 px-3.5 py-2 text-xs font-semibold text-brand-900 transition hover:bg-brand-100"
                      >
                        <MessageSquare className="h-4 w-4" aria-hidden={true} />
                        Vagtchat
                      </Link>
                    )}
                    {canSwapOwnShift && (
                      <Link
                        to={`/vagtbytte?tab=NEW&shiftId=${primaryShift.id}`}
                        className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-xs font-semibold text-stone-800 transition hover:bg-stone-50"
                      >
                        <ArrowLeftRight className="h-4 w-4" aria-hidden={true} />
                        Byt vagt
                      </Link>
                    )}
                    {canReportSick && (
                      <button
                        type="button"
                        onClick={() => {
                          setSickErrorDa(null);
                          setSickConfirmOpen((prev) => !prev);
                        }}
                        aria-expanded={sickConfirmOpen}
                        className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl border border-purple-300 bg-purple-50 px-3.5 py-2 text-xs font-semibold text-purple-950 transition hover:bg-purple-100"
                      >
                        <Thermometer className="h-4 w-4" aria-hidden={true} />
                        Meld syg
                      </button>
                    )}
                  </div>
                )}

                {/* Inline Acute Sickness Confirmation inside Detail Dialog */}
                {sickConfirmOpen && canReportSick && (
                  <div className="space-y-3 rounded-2xl border border-purple-200 bg-purple-50/70 p-4">
                    <p className="text-xs font-semibold text-purple-950">
                      Er du sikker på, at du vil sygemelde dig denne vagt?
                    </p>
                    {sickErrorDa && (
                      <div
                        role="alert"
                        className="rounded-xl border border-red-200 bg-red-50 p-2.5 text-xs text-red-900"
                      >
                        {sickErrorDa}
                      </div>
                    )}
                    <div>
                      <label
                        htmlFor="detail-sick-note"
                        className="block text-xs font-semibold text-stone-700"
                      >
                        Valgfri besked til butikschefen
                      </label>
                      <textarea
                        id="detail-sick-note"
                        rows={2}
                        maxLength={500}
                        value={sickNote}
                        onChange={(e) => setSickNote(e.target.value)}
                        placeholder="Fx Feber – melder tilbage i morgen."
                        className="mt-1 w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-xs text-stone-900 focus:border-brand-700 focus:outline-none"
                      />
                      <p className="mt-1 flex items-center gap-1 text-[11px] text-stone-600">
                        <Lock className="h-3 w-3 shrink-0" aria-hidden={true} />
                        Kun synlig for dig og butikschefen.
                      </p>
                    </div>
                    <div className="flex justify-end gap-2">
                      <button
                        type="button"
                        disabled={sickSubmitting}
                        onClick={() => setSickConfirmOpen(false)}
                        className="min-h-[40px] rounded-xl border border-stone-300 bg-white px-3 py-1.5 text-xs font-semibold text-stone-700 hover:bg-stone-50"
                      >
                        Annuller
                      </button>
                      <button
                        type="button"
                        disabled={sickSubmitting}
                        onClick={() => void handleSubmitSickFromDetail()}
                        className="inline-flex min-h-[40px] items-center gap-1.5 rounded-xl bg-purple-800 px-4 py-1.5 text-xs font-semibold text-white hover:bg-purple-900 disabled:opacity-60"
                      >
                        <Thermometer className="h-3.5 w-3.5" aria-hidden={true} />
                        {sickSubmitting ? "Sender…" : "Bekræft sygemelding"}
                      </button>
                    </div>
                  </div>
                )}

                {/* Shift Checklist & Handover Notes (authorized only: manager or shift owner) */}
                {canViewChecklist && (
                  <div className="border-t border-stone-200 pt-3">
                    <ShiftChecklistHandoverPanel shift={primaryShift} compact />
                  </div>
                )}
              </div>
            );
          })()}
      </dialog>
    </div>
  );
}
