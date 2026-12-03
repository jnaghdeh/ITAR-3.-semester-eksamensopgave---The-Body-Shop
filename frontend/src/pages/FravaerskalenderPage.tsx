/**
 * Consolidated Danish *Fraværskalender* for *Butikschef* (`US-09`, T126, FR-017).
 *
 * Implements:
 * - Monthly team absence timeline combining *Ferieønsker*, *Godkendt ferie*,
 *   *Utilgængelighed*, and *Sygdom* across all employees
 * - Keyholder (`AABNE_LUKKEANSVARLIG`) overlap warning banner & highlighted dates
 * - 1-click *Godkend* / *Afvis* vacation review actions with optional note
 * - Conflicting-shifts confirmation modal on `409 VACATION_SHIFT_CONFLICT` listing
 *   every overlapping draft/published shift before unassigning them
 */

import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ComponentType,
  type FormEvent,
} from "react";
import {
  AlertCircle,
  AlertTriangle,
  CalendarOff,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  KeyRound,
  Palmtree,
  RefreshCw,
  Thermometer,
  X,
  XCircle,
} from "lucide-react";
import {
  ApiError,
  fetchEmployees,
  fetchTeamAbsenceCalendar,
  reviewVacationWish,
} from "../api/client";
import type {
  EmployeeManagerDetail,
  ShiftRead,
  TeamAbsenceCalendarResponse,
  UnavailabilityRead,
} from "../api/types";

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

type AbsenceFilter = "ALL" | "PENDING_VACATION" | "APPROVED_VACATION" | "UNAVAILABLE" | "SICK";

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

function getCurrentMonthYm(): string {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: STORE_TIMEZONE,
    year: "numeric",
    month: "2-digit",
  }).formatToParts(new Date());
  const byType = Object.fromEntries(parts.map((p) => [p.type, p.value]));
  return `${byType.year}-${byType.month}`;
}

function shiftMonthYm(ym: string, delta: number): string {
  const [yStr, mStr] = ym.split("-");
  const d = new Date(Date.UTC(Number(yStr), Number(mStr) - 1 + delta, 1));
  return `${d.getUTCFullYear()}-${pad2(d.getUTCMonth() + 1)}`;
}

function getMonthBounds(ym: string): {
  startDate: string;
  endDate: string;
  days: string[];
  labelDa: string;
} {
  const [yStr, mStr] = ym.split("-");
  const year = Number(yStr);
  const month = Number(mStr);
  const lastDayNum = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const days: string[] = [];
  for (let day = 1; day <= lastDayNum; day += 1) {
    days.push(`${year}-${pad2(month)}-${pad2(day)}`);
  }
  const monthName = DANISH_MONTHS[month - 1] ?? mStr;
  return {
    startDate: days[0],
    endDate: days[days.length - 1],
    days,
    labelDa: `${monthName.charAt(0).toUpperCase()}${monthName.slice(1)} ${year}`,
  };
}

function toCopenhagenIsoDate(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: STORE_TIMEZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(d);
  const byType = Object.fromEntries(parts.map((p) => [p.type, p.value]));
  return `${byType.year}-${byType.month}-${byType.day}`;
}

function formatDateDa(isoOrDate: string): string {
  const raw = isoOrDate.length === 10 ? `${isoOrDate}T12:00:00Z` : isoOrDate;
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return isoOrDate;
  return new Intl.DateTimeFormat("da-DK", {
    timeZone: STORE_TIMEZONE,
    weekday: "short",
    day: "numeric",
    month: "short",
  }).format(d);
}

function formatTimeDa(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "--:--";
  return new Intl.DateTimeFormat("da-DK", {
    timeZone: STORE_TIMEZONE,
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(d);
}

function recordCoversDate(rec: UnavailabilityRead, isoDate: string): boolean {
  const startDay = toCopenhagenIsoDate(rec.starts_at);
  const endMinus = new Date(new Date(rec.ends_at).getTime() - 1000);
  const endDay = toCopenhagenIsoDate(endMinus.toISOString());
  if (!startDay || !endDay) return false;
  return isoDate >= startDay && isoDate <= endDay;
}

function extractConflictingShifts(err: ApiError): ShiftRead[] {
  const raw = err.rawBody as Record<string, unknown> | null;
  if (raw && Array.isArray(raw.conflicting_shifts)) {
    return raw.conflicting_shifts as ShiftRead[];
  }
  return [];
}

interface RecordBadgeMeta {
  label: string;
  badgeClass: string;
  cellClass: string;
  shortCode: string;
  Icon: ComponentType<{ className?: string; "aria-hidden"?: boolean }>;
}

function getRecordMeta(rec: UnavailabilityRead): RecordBadgeMeta {
  if (rec.record_type === "FERIEOENSKE") {
    if (rec.status === "GODKENDT") {
      return {
        label: "Godkendt ferie",
        badgeClass: "border-emerald-300 bg-emerald-50 text-emerald-900",
        cellClass: "bg-emerald-500 text-white",
        shortCode: "F",
        Icon: Palmtree,
      };
    }
    if (rec.status === "AFVIST") {
      return {
        label: "Afvist ferieønske",
        badgeClass: "border-stone-300 bg-stone-100 text-stone-600",
        cellClass: "bg-stone-300 text-stone-700",
        shortCode: "×",
        Icon: XCircle,
      };
    }
    return {
      label: "Afventer ferie",
      badgeClass: "border-amber-300 bg-amber-50 text-amber-950",
      cellClass: "timeline-cell-pending-vac bg-amber-400 text-stone-950",
      shortCode: "F?",
      Icon: Clock,
    };
  }
  if (rec.status === "AFVENTER") {
    return {
      label: "Afventer utilgængelighed",
      badgeClass: "border-purple-300 bg-purple-50 text-purple-950",
      cellClass: "timeline-cell-pending-unavail bg-purple-600 text-white",
      shortCode: "U?",
      Icon: Clock,
    };
  }
  if (rec.status === "AFVIST") {
    return {
      label: "Afvist utilgængelighed",
      badgeClass: "border-stone-300 bg-stone-100 text-stone-600",
      cellClass: "bg-stone-300 text-stone-700",
      shortCode: "×",
      Icon: XCircle,
    };
  }
  return {
    label: rec.status === "GODKENDT" ? "Godkendt utilgængelig" : "Utilgængelig",
    badgeClass: "border-sky-300 bg-sky-50 text-sky-950",
    cellClass: "bg-sky-400 text-white",
    shortCode: "U",
    Icon: CalendarOff,
  };
}

export function FravaerskalenderPage() {
  const currentYm = useMemo(() => getCurrentMonthYm(), []);
  const [selectedYm, setSelectedYm] = useState<string>(currentYm);
  const [filter, setFilter] = useState<AbsenceFilter>("ALL");

  const monthBounds = useMemo(() => getMonthBounds(selectedYm), [selectedYm]);

  const [calendar, setCalendar] = useState<TeamAbsenceCalendarResponse | null>(null);
  const [employees, setEmployees] = useState<EmployeeManagerDetail[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionFeedback, setActionFeedback] = useState<string | null>(null);
  const [busyRecordId, setBusyRecordId] = useState<string | null>(null);

  // Reject modal state
  const [rejectTarget, setRejectTarget] = useState<UnavailabilityRead | null>(null);
  const [rejectNote, setRejectNote] = useState("");
  const [rejectError, setRejectError] = useState<string | null>(null);
  const [isSubmittingReject, setIsSubmittingReject] = useState(false);

  // Conflicting-shifts approval modal state (409 VACATION_SHIFT_CONFLICT)
  const [conflictModal, setConflictModal] = useState<{
    record: UnavailabilityRead;
    shifts: ShiftRead[];
    detail: string;
  } | null>(null);
  const [isConfirmingConflict, setIsConfirmingConflict] = useState(false);

  const loadData = useCallback(
    async (signal?: AbortSignal) => {
      setIsLoading(true);
      setLoadError(null);
      try {
        const [calData, empList] = await Promise.all([
          fetchTeamAbsenceCalendar(
            {
              start_date: monthBounds.startDate,
              end_date: monthBounds.endDate,
            },
            signal
          ),
          fetchEmployees(signal),
        ]);
        if (signal?.aborted) return;
        setCalendar(calData);
        setEmployees(empList);
      } catch (err) {
        if (signal?.aborted) return;
        setLoadError(
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke indlæse fraværskalenderen. Prøv igen om et øjeblik."
        );
      } finally {
        if (!signal?.aborted) setIsLoading(false);
      }
    },
    [monthBounds.startDate, monthBounds.endDate]
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadData(controller.signal);
    return () => controller.abort();
  }, [loadData]);

  const employeesById = useMemo(
    () => new Map(employees.map((e) => [e.id, e])),
    [employees]
  );

  const overlapDateSet = useMemo(
    () => new Set(calendar?.keyholder_overlap_dates ?? []),
    [calendar]
  );

  const unavailabilityRecords = useMemo(
    () => calendar?.unavailability_records ?? [],
    [calendar]
  );

  const sickReports = useMemo(() => calendar?.sick_reports ?? [], [calendar]);

  const pendingReviews = useMemo(
    () => unavailabilityRecords.filter((r) => r.status === "AFVENTER"),
    [unavailabilityRecords]
  );

  const filteredRecords = useMemo(() => {
    if (filter === "PENDING_VACATION") return pendingReviews;
    if (filter === "APPROVED_VACATION") {
      return unavailabilityRecords.filter(
        (r) => r.record_type === "FERIEOENSKE" && r.status === "GODKENDT"
      );
    }
    if (filter === "UNAVAILABLE") {
      return unavailabilityRecords.filter(
        (r) => r.record_type === "UTILGAENGELIGHED"
      );
    }
    if (filter === "SICK") return [];
    return unavailabilityRecords;
  }, [filter, pendingReviews, unavailabilityRecords]);

  // Employees shown in timeline (all active employees + anyone with absence in month)
  const timelineEmployees = useMemo(() => {
    const idsWithRecords = new Set<string>([
      ...unavailabilityRecords.map((r) => r.employee_id),
      ...sickReports.map((s) => s.employee_id),
    ]);
    return employees
      .filter((e) => e.is_active || idsWithRecords.has(e.id))
      .sort((a, b) => a.full_name.localeCompare(b.full_name, "da"));
  }, [employees, unavailabilityRecords, sickReports]);

  async function handleApproveVacation(
    record: UnavailabilityRead,
    confirmUnassign = false
  ) {
    if (confirmUnassign) {
      setIsConfirmingConflict(true);
    } else {
      setBusyRecordId(record.id);
    }
    setActionError(null);
    setActionFeedback(null);

    try {
      await reviewVacationWish(record.id, {
        decision: "GODKEND",
        confirm_unassign_conflicting_shifts: confirmUnassign,
      });
      setConflictModal(null);
      const itemLabel =
        record.record_type === "FERIEOENSKE"
          ? "Ferieønsket"
          : "Utilgængeligheden";
      setActionFeedback(
        `${itemLabel} for ${record.employee_name ?? "medarbejder"} er godkendt, og tidsrummet er nu låst i vagtplanlæggeren.`
      );
      await loadData();
    } catch (err) {
      if (
        err instanceof ApiError &&
        err.status === 409 &&
        err.code === "VACATION_SHIFT_CONFLICT"
      ) {
        setConflictModal({
          record,
          shifts: extractConflictingShifts(err),
          detail: err.detail,
        });
      } else {
        setActionError(
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke godkende anmodningen. Prøv igen."
        );
      }
    } finally {
      setBusyRecordId(null);
      setIsConfirmingConflict(false);
    }
  }

  async function handleRejectSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!rejectTarget) return;
    setRejectError(null);
    setIsSubmittingReject(true);

    try {
      await reviewVacationWish(rejectTarget.id, {
        decision: "AFVIS",
        note: rejectNote.trim() || null,
      });
      const itemLabel =
        rejectTarget.record_type === "FERIEOENSKE"
          ? "Ferieønsket"
          : "Utilgængeligheden";
      const empName = rejectTarget.employee_name ?? "medarbejder";
      setRejectTarget(null);
      setRejectNote("");
      setActionFeedback(
        `${itemLabel} for ${empName} er afvist, og medarbejderen er notificeret.`
      );
      await loadData();
    } catch (err) {
      setRejectError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke afvise anmodningen. Prøv igen."
      );
    } finally {
      setIsSubmittingReject(false);
    }
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6 pb-10">
      {/* Header */}
      <header className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-brand-900">
            Fraværskalender
          </h1>
          <p className="mt-1 text-sm text-stone-600">
            Samlet overblik over ferieønsker, godkendt ferie, utilgængelighed og
            sygdom på tværs af hele butiksteamet — inkl. advarsel ved
            nøglebærer-overlap.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadData()}
          disabled={isLoading}
          className="inline-flex min-h-[44px] items-center gap-2 self-start rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50 disabled:opacity-60"
        >
          <RefreshCw
            className={`h-4 w-4 ${isLoading ? "animate-spin" : ""}`}
            aria-hidden={true}
          />
          Opdatér
        </button>
      </header>

      {/* Month Navigator & Filter Tabs */}
      <section className="flex flex-col gap-3 rounded-2xl border border-stone-200 bg-white p-4 shadow-sm lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setSelectedYm((prev) => shiftMonthYm(prev, -1))}
            aria-label="Forrige måned"
            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-xl border border-stone-300 bg-white text-stone-700 hover:bg-stone-50"
          >
            <ChevronLeft className="h-5 w-5" aria-hidden={true} />
          </button>
          <div className="min-w-[160px] text-center">
            <p className="text-xs font-medium uppercase tracking-wide text-stone-500">
              Måned
            </p>
            <p className="text-base font-semibold text-brand-900">
              {monthBounds.labelDa}
            </p>
          </div>
          <button
            type="button"
            onClick={() => setSelectedYm((prev) => shiftMonthYm(prev, 1))}
            aria-label="Næste måned"
            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-xl border border-stone-300 bg-white text-stone-700 hover:bg-stone-50"
          >
            <ChevronRight className="h-5 w-5" aria-hidden={true} />
          </button>
          {selectedYm !== currentYm && (
            <button
              type="button"
              onClick={() => setSelectedYm(currentYm)}
              className="inline-flex min-h-[44px] items-center rounded-xl border border-brand-200 bg-brand-50 px-3 py-2 text-xs font-semibold text-brand-900 hover:bg-brand-100"
            >
              Denne måned
            </button>
          )}
        </div>

        <div
          role="tablist"
          aria-label="Filtrér fravær"
          className="flex flex-wrap items-center gap-1.5"
        >
          {(
            [
              {
                id: "ALL",
                label: `Alle (${unavailabilityRecords.length + sickReports.length})`,
              },
              {
                id: "PENDING_VACATION",
                label: `Afventer godkendelse (${pendingReviews.length})`,
              },
              {
                id: "APPROVED_VACATION",
                label: `Godkendt ferie (${unavailabilityRecords.filter((r) => r.record_type === "FERIEOENSKE" && r.status === "GODKENDT").length})`,
              },
              {
                id: "UNAVAILABLE",
                label: `Utilgængelig (${unavailabilityRecords.filter((r) => r.record_type === "UTILGAENGELIGHED").length})`,
              },
              { id: "SICK", label: `Sygdom (${sickReports.length})` },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={filter === tab.id}
              onClick={() => setFilter(tab.id)}
              className={`inline-flex min-h-[40px] items-center rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                filter === tab.id
                  ? "bg-brand-800 text-white shadow-sm"
                  : "border border-stone-200 bg-stone-50 text-stone-700 hover:bg-stone-100"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </section>

      {/* Banners */}
      {actionFeedback && (
        <div
          role="status"
          className="flex items-start justify-between gap-3 rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900"
        >
          <div className="flex items-start gap-2.5">
            <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-700" aria-hidden={true} />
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
            <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-700" aria-hidden={true} />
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

      {/* Keyholder Overlap Warning Banner */}
      {overlapDateSet.size > 0 && (
        <section
          aria-label="Advarsel om nøglebærer-overlap"
          className="rounded-2xl border-2 border-amber-300 bg-amber-50 p-4 shadow-sm"
        >
          <div className="flex items-start gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-amber-200 text-amber-950">
              <KeyRound className="h-5 w-5" aria-hidden={true} />
            </div>
            <div>
              <h2 className="text-sm font-bold text-amber-950">
                Nøglebærer-overlap registreret på {overlapDateSet.size}{" "}
                {overlapDateSet.size === 1 ? "dato" : "datoer"}
              </h2>
              <p className="mt-0.5 text-xs text-amber-900">
                Flere åbne-/lukkeansvarlige har overlappende fravær eller
                ferieønsker på disse dage — kontrollér dækningen før godkendelse:
              </p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {Array.from(overlapDateSet).map((d) => (
                  <span
                    key={d}
                    className="inline-flex items-center gap-1 rounded-full border border-amber-400 bg-white px-2.5 py-0.5 text-xs font-semibold text-amber-950"
                  >
                    <AlertTriangle className="h-3 w-3 text-amber-700" aria-hidden={true} />
                    {formatDateDa(d)}
                  </span>
                ))}
              </div>
            </div>
          </div>
        </section>
      )}

      {loadError ? (
        <div
          role="alert"
          className="rounded-2xl border border-rose-200 bg-rose-50 p-5 text-sm text-rose-900"
        >
          <p className="font-semibold">Kunne ikke hente fraværskalender</p>
          <p className="mt-1">{loadError}</p>
        </div>
      ) : isLoading ? (
        <div className="rounded-2xl border border-stone-200 bg-white p-10 text-center">
          <div className="mx-auto mb-3 h-7 w-7 animate-spin rounded-full border-2 border-brand-200 border-t-brand-800" />
          <p className="text-sm text-stone-600">Henter fraværskalender…</p>
        </div>
      ) : (
        <>
          {/* Consolidated Team Timeline Grid */}
          <section
            aria-label="Månedlig fraværstidslinje"
            className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm sm:p-5"
          >
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-bold text-brand-900">
                Team-tidslinje ({monthBounds.labelDa})
              </h2>
              <div className="flex flex-wrap items-center gap-2 text-[11px] font-medium text-stone-600">
                <span className="inline-flex items-center gap-1">
                  <span className="timeline-cell-pending-vac inline-block h-3 w-3 rounded bg-amber-400" />
                  Afventer ferie (F?)
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="timeline-cell-pending-unavail inline-block h-3 w-3 rounded bg-purple-600" />
                  Afventer utilg. (U?)
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="inline-block h-3 w-3 rounded bg-emerald-500" />
                  Godkendt ferie (F)
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="inline-block h-3 w-3 rounded bg-sky-400" />
                  Utilgængelig (U)
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="inline-block h-3 w-3 rounded border border-amber-500 bg-amber-100" />
                  Nøglebærer-overlap
                </span>
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-xs">
                <thead>
                  <tr className="border-b border-stone-200">
                    <th className="sticky left-0 z-10 min-w-[160px] bg-white py-2 pr-3 text-left font-semibold text-stone-700">
                      Medarbejder
                    </th>
                    {monthBounds.days.map((dayStr) => {
                      const dayNum = Number(dayStr.slice(8, 10));
                      const isOverlap = overlapDateSet.has(dayStr);
                      return (
                        <th
                          key={dayStr}
                          title={
                            isOverlap
                              ? `${formatDateDa(dayStr)} – Nøglebærer-overlap!`
                              : formatDateDa(dayStr)
                          }
                          className={`min-w-[26px] px-0.5 py-2 text-center text-[11px] font-semibold tabular-nums ${
                            isOverlap
                              ? "bg-amber-100 text-amber-950"
                              : "text-stone-500"
                          }`}
                        >
                          {dayNum}
                        </th>
                      );
                    })}
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {timelineEmployees.map((emp) => {
                    const isKeyholder = emp.competencies.includes(
                      "AABNE_LUKKEANSVARLIG"
                    );
                    const empRecords = unavailabilityRecords.filter(
                      (r) => r.employee_id === emp.id && r.status !== "AFVIST"
                    );
                    return (
                      <tr key={emp.id}>
                        <td className="sticky left-0 z-10 bg-white py-2 pr-3 font-medium text-stone-900">
                          <div className="flex items-center gap-1.5">
                            <span className="truncate">{emp.full_name}</span>
                            {isKeyholder && (
                              <span
                                title="Åbne-/lukkeansvarlig (nøglebærer)"
                                className="inline-flex shrink-0 items-center rounded bg-amber-100 px-1 py-0.5 text-[10px] font-semibold text-amber-900"
                              >
                                <KeyRound className="h-2.5 w-2.5" aria-hidden={true} />
                              </span>
                            )}
                          </div>
                        </td>
                        {monthBounds.days.map((dayStr) => {
                          const match = empRecords.find((r) =>
                            recordCoversDate(r, dayStr)
                          );
                          const isOverlap = overlapDateSet.has(dayStr);
                          if (!match) {
                            return (
                              <td
                                key={dayStr}
                                className={`px-0.5 py-1.5 text-center ${
                                  isOverlap ? "bg-amber-50/70" : ""
                                }`}
                              >
                                <span className="inline-block h-5 w-5 rounded bg-stone-50" />
                              </td>
                            );
                          }
                          const meta = getRecordMeta(match);
                          return (
                            <td
                              key={dayStr}
                              className={`px-0.5 py-1.5 text-center ${
                                isOverlap ? "bg-amber-100/70" : ""
                              }`}
                            >
                              <span
                                title={`${emp.full_name}: ${meta.label} (${formatDateDa(dayStr)})`}
                                className={`inline-flex h-5 w-5 items-center justify-center rounded text-[10px] font-bold ${meta.cellClass}`}
                              >
                                {meta.shortCode}
                              </span>
                            </td>
                          );
                        })}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          {/* Actionable Records List */}
          <section aria-label="Fraværsregistreringer og ferieønsker" className="space-y-3">
            {filteredRecords.length === 0 &&
            (filter !== "ALL" && filter !== "SICK"
              ? true
              : sickReports.length === 0) ? (
              <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-8 text-center shadow-sm">
                <CalendarOff
                  className="mx-auto h-8 w-8 text-stone-400"
                  aria-hidden={true}
                />
                <h2 className="mt-3 text-base font-semibold text-brand-900">
                  Ingen fravær eller ferieønsker i {monthBounds.labelDa.toLowerCase()}
                </h2>
                <p className="mt-1 text-sm text-stone-600">
                  Når medarbejdere indsender ferieønsker, utilgængelighed eller
                  sygemeldinger i perioden, vises de samlet her.
                </p>
              </div>
            ) : (
              <>
                {filteredRecords.map((rec) => {
                  const meta = getRecordMeta(rec);
                  const BadgeIcon = meta.Icon;
                  const emp = employeesById.get(rec.employee_id);
                  const isKeyholder = emp?.competencies.includes(
                    "AABNE_LUKKEANSVARLIG"
                  );
                  const canReview =
                    rec.record_type === "FERIEOENSKE" ||
                    rec.record_type === "UTILGAENGELIGHED";

                  return (
                    <article
                      key={rec.id}
                      className="flex flex-col justify-between gap-4 rounded-2xl border border-stone-200 bg-white p-4 shadow-sm sm:flex-row sm:items-center sm:p-5"
                    >
                      <div className="space-y-1.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="text-base font-semibold text-brand-900">
                            {rec.employee_name ?? emp?.full_name ?? "Medarbejder"}
                          </h3>
                          {isKeyholder && (
                            <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-900">
                              <KeyRound className="h-3 w-3" aria-hidden={true} />
                              Nøglebærer
                            </span>
                          )}
                          <span
                            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${meta.badgeClass}`}
                          >
                            <BadgeIcon className="h-3.5 w-3.5" aria-hidden={true} />
                            {meta.label}
                          </span>
                        </div>

                        <p className="text-sm font-medium text-stone-800">
                          {formatDateDa(rec.starts_at)} kl.{" "}
                          <span className="tabular-nums">
                            {formatTimeDa(rec.starts_at)}
                          </span>{" "}
                          – {formatDateDa(rec.ends_at)} kl.{" "}
                          <span className="tabular-nums">
                            {formatTimeDa(rec.ends_at)}
                          </span>
                        </p>

                        {rec.note && (
                          <p className="text-xs text-stone-600">
                            Note: “{rec.note}”
                          </p>
                        )}
                      </div>

                      {canReview && (
                        <div className="flex flex-wrap items-center gap-2">
                          {rec.status !== "GODKENDT" && (
                            <button
                              type="button"
                              onClick={() => void handleApproveVacation(rec, false)}
                              disabled={busyRecordId === rec.id}
                              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl bg-emerald-700 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-emerald-800 disabled:opacity-60"
                            >
                              <Check className="h-4 w-4" aria-hidden={true} />
                              {busyRecordId === rec.id
                                ? "Godkender…"
                                : "Godkend"}
                            </button>
                          )}
                          {rec.status !== "AFVIST" && (
                            <button
                              type="button"
                              onClick={() => {
                                setRejectTarget(rec);
                                setRejectNote("");
                                setRejectError(null);
                              }}
                              disabled={busyRecordId === rec.id}
                              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2 text-xs font-semibold text-rose-900 hover:bg-rose-100 disabled:opacity-60"
                            >
                              <XCircle className="h-4 w-4" aria-hidden={true} />
                              Afvis
                            </button>
                          )}
                        </div>
                      )}
                    </article>
                  );
                })}

                {(filter === "ALL" || filter === "SICK") &&
                  sickReports.map((sr) => (
                    <article
                      key={sr.id}
                      className="flex flex-col justify-between gap-3 rounded-2xl border border-rose-200 bg-rose-50/40 p-4 shadow-sm sm:flex-row sm:items-center sm:p-5"
                    >
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="text-base font-semibold text-stone-900">
                            {sr.employee_name ?? "Medarbejder"}
                          </h3>
                          <span className="inline-flex items-center gap-1 rounded-full border border-rose-300 bg-rose-100 px-2.5 py-0.5 text-xs font-semibold text-rose-950">
                            <Thermometer className="h-3.5 w-3.5" aria-hidden={true} />
                            Sygemelding ({sr.status === "GODKENDT" ? "Godkendt" : sr.status === "AFVIST" ? "Afvist" : "Afventer chef"})
                          </span>
                        </div>
                        <p className="text-xs text-stone-600">
                          Indmeldt {formatDateDa(sr.reported_at)} kl.{" "}
                          <span className="tabular-nums">
                            {formatTimeDa(sr.reported_at)}
                          </span>
                          {sr.note ? ` · “${sr.note}”` : ""}
                        </p>
                      </div>
                    </article>
                  ))}
              </>
            )}
          </section>
        </>
      )}

      {/* Reject Vacation Modal */}
      {rejectTarget && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="reject-vacation-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-stone-950/50 p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget && !isSubmittingReject) {
              setRejectTarget(null);
            }
          }}
        >
          <div className="origin-modal w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h2
                  id="reject-vacation-title"
                  className="text-lg font-semibold text-brand-900"
                >
                  {rejectTarget.record_type === "FERIEOENSKE"
                    ? "Afvis ferieønske"
                    : "Afvis utilgængelighed"}
                </h2>
                <p className="mt-0.5 text-xs text-stone-600">
                  {rejectTarget.employee_name ?? "Medarbejder"} ·{" "}
                  {formatDateDa(rejectTarget.starts_at)} –{" "}
                  {formatDateDa(rejectTarget.ends_at)}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setRejectTarget(null)}
                disabled={isSubmittingReject}
                aria-label="Luk vindue"
                className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-xl text-stone-600 hover:bg-stone-100"
              >
                <X className="h-5 w-5" aria-hidden={true} />
              </button>
            </div>

            {rejectError && (
              <div
                role="alert"
                className="mt-3 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900"
              >
                {rejectError}
              </div>
            )}

            <form
              onSubmit={(e) => void handleRejectSubmit(e)}
              className="mt-4 space-y-4"
            >
              <div>
                <label
                  htmlFor="reject-note"
                  className="block text-sm font-medium text-stone-700"
                >
                  Begrundelse til medarbejderen (valgfri)
                </label>
                <textarea
                  id="reject-note"
                  rows={3}
                  placeholder="F.eks. To nøglebærere har allerede godkendt ferie i samme uge."
                  value={rejectNote}
                  onChange={(e) => setRejectNote(e.target.value)}
                  className="mt-1.5 w-full rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </div>

              <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  onClick={() => setRejectTarget(null)}
                  disabled={isSubmittingReject}
                  className="inline-flex min-h-[44px] items-center justify-center rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50"
                >
                  Annuller
                </button>
                <button
                  type="submit"
                  disabled={isSubmittingReject}
                  className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl bg-rose-700 px-5 py-2 text-sm font-semibold text-white hover:bg-rose-800 disabled:opacity-60"
                >
                  <XCircle className="h-4 w-4" aria-hidden={true} />
                  {isSubmittingReject ? "Afviser…" : "Afvis ferieønske"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Conflicting Shifts Confirmation Modal (409 VACATION_SHIFT_CONFLICT) */}
      {conflictModal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="conflict-shifts-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-stone-950/50 p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget && !isConfirmingConflict) {
              setConflictModal(null);
            }
          }}
        >
          <div className="origin-modal w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-100 text-amber-900">
                <AlertTriangle className="h-5 w-5" aria-hidden={true} />
              </div>
              <div>
                <h2
                  id="conflict-shifts-title"
                  className="text-lg font-semibold text-brand-900"
                >
                  Overlappende vagter fundet
                </h2>
                <p className="mt-1 text-sm text-stone-600">
                  {conflictModal.detail}
                </p>
              </div>
            </div>

            <ul className="mt-4 max-h-56 space-y-2 overflow-y-auto rounded-xl border border-amber-200 bg-amber-50/70 p-3 text-xs">
              {conflictModal.shifts.map((shift) => (
                <li
                  key={shift.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-white px-3 py-2 text-stone-800"
                >
                  <span className="font-semibold">
                    {formatDateDa(shift.local_date)} · {shift.shift_type_name_da}
                  </span>
                  <span className="tabular-nums text-stone-600">
                    {formatTimeDa(shift.starts_at)} – {formatTimeDa(shift.ends_at)}
                  </span>
                </li>
              ))}
            </ul>

            <p className="mt-3 text-xs text-stone-600">
              Hvis du fortsætter, fjernes medarbejderen fra ovenstående{" "}
              {conflictModal.shifts.length === 1 ? "vagt" : "vagter"} (eventuelle
              afventende vagtbytter annulleres, og udgivne vagter opdateres i
              kalendersynk).
            </p>

            <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <button
                type="button"
                onClick={() => setConflictModal(null)}
                disabled={isConfirmingConflict}
                className="inline-flex min-h-[44px] items-center justify-center rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50"
              >
                Annuller
              </button>
              <button
                type="button"
                onClick={() =>
                  void handleApproveVacation(conflictModal.record, true)
                }
                disabled={isConfirmingConflict}
                className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl bg-amber-700 px-5 py-2 text-sm font-semibold text-white hover:bg-amber-800 disabled:opacity-60"
              >
                <Check className="h-4 w-4" aria-hidden={true} />
                {isConfirmingConflict
                  ? "Godkender & fjerner tildeling…"
                  : "Bekræft & fjern vagttildeling"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
