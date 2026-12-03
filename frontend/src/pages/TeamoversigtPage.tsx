/**
 * Real-time "Teamoversigt" page (T064, US-07, FR-014).
 *
 * Features:
 * - Shows all active published (`UDGIVET`) store schedules across Day, Week, and Month views.
 * - GDPR-safe: displays employee names and competency badges ONLY (zero wages, zero phone
 *   numbers, zero private emails).
 * - Highlights caller's own shifts with a clear "Din vagt" badge and supports quick filtering
 *   by team member.
 * - Auto-refreshes in real time via `/ws` on `schedule.published`, `shift.updated`, and
 *   `swap.updated` events.
 * - Responsive mobile-first layout down to 375px with zero horizontal overflow.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  Calendar,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  Radio,
  RefreshCw,
  UserCheck,
  Users,
} from "lucide-react";
import {
  ApiError,
  fetchScheduleDetail,
  fetchSchedules,
} from "../api/client";
import type { ScheduleDetail, ScheduleSummary, ShiftRead } from "../api/types";
import { ShiftCard } from "../components/ShiftCard";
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

export function TeamoversigtPage() {
  const { user, isManager } = useAuth();
  const { subscribeWsEvent, wsStatus } = useNotifications();

  const todayIso = getTodayCopenhagenIso();

  const [schedules, setSchedules] = useState<ScheduleSummary[]>([]);
  const [selectedScheduleId, setSelectedScheduleId] = useState<string | null>(
    null
  );
  const [detail, setDetail] = useState<ScheduleDetail | null>(null);
  const [viewMode, setViewMode] = useState<ViewMode>("WEEK");
  const [focusDate, setFocusDate] = useState<string>(todayIso);
  const [employeeFilter, setEmployeeFilter] = useState<string>("ALL");

  const [isLoadingSchedules, setIsLoadingSchedules] = useState(true);
  const [isLoadingDetail, setIsLoadingDetail] = useState(false);
  const [errorDa, setErrorDa] = useState<string | null>(null);

  const loadSchedules = useCallback(async (opts?: { silent?: boolean }) => {
    if (!opts?.silent) {
      setIsLoadingSchedules(true);
    }
    setErrorDa(null);
    try {
      const all = await fetchSchedules();
      const published = all.filter((s) => s.status === "UDGIVET");
      setSchedules(published);
      setSelectedScheduleId((prev) => {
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
  }, [todayIso]);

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
            : "Kunne ikke indlæse teamoversigten for vagtplanen."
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
  }, [detail, todayIso]);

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

  const renderShiftItem = (shift: ShiftRead, compact = false) => {
    const isOwn = Boolean(user && shift.employee?.id === user.id);
    const canOpenChat =
      isManager || isOwn || shift.open_status !== "NONE";
    return (
      <div
        key={shift.id}
        className={
          isOwn
            ? "rounded-xl ring-2 ring-brand-600/40 ring-offset-1"
            : undefined
        }
      >
        <ShiftCard
          shift={shift}
          compact={compact}
          showChatLink={canOpenChat}
        />
        {isOwn && (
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
            Teamoversigt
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
            aria-label="Opdatér teamoversigt"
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
            <p className="font-semibold">Kunne ikke indlæse teamoversigten</p>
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
                  <option value="ALL">Alle i teamet</option>
                  <option value="MINE">Kun mine vagter</option>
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
    </div>
  );
}
