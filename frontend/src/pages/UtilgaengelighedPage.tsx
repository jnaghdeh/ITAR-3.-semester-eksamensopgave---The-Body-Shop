/**
 * Unavailability & vacation wishes + planning period page (`US-03`, T037).
 *
 * Implements FR-006, FR-007, FR-008, and CHK016:
 * - 100 % Danish mobile-first UI (`>= 375px` without horizontal scroll, `>= 44px` touch targets).
 * - Butikschef can open new planning periods (notifying all active staff of the deadline),
 *   view all staff registrations, and record/edit/withdraw agreed late changes on any
 *   employee's behalf even after the deadline.
 * - Butiksmedarbejder sees active deadlines, submits/edits/withdraws unavailability and
 *   vacation wishes prior to the deadline, and sees clear Danish lock guidance once passed.
 */

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  AlertCircle,
  CalendarClock,
  CalendarOff,
  CheckCircle2,
  Clock,
  Lock,
  Palmtree,
  Pencil,
  Plus,
  RefreshCw,
  Trash2,
  UserCheck,
  X,
} from "lucide-react";
import {
  ApiError,
  createPlanningPeriod,
  createUnavailability,
  deleteUnavailability,
  fetchEmployees,
  fetchPlanningPeriods,
  fetchUnavailability,
  updateUnavailability,
} from "../api/client";
import type {
  EmployeeManagerDetail,
  PlanningPeriodRead,
  UnavailabilityRead,
  UnavailabilityStatus,
  UnavailabilityType,
} from "../api/types";
import { useAuth } from "../context/AuthContext";

interface WishFormState {
  employee_id: string;
  planning_period_id: string;
  record_type: UnavailabilityType;
  start_date: string;
  start_time: string;
  end_date: string;
  end_time: string;
  all_day: boolean;
  note: string;
}

interface PeriodFormState {
  name: string;
  start_date: string;
  end_date: string;
  deadline_date: string;
  deadline_time: string;
}

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

function todayDateInput(): string {
  const now = new Date();
  return `${now.getFullYear()}-${pad2(now.getMonth() + 1)}-${pad2(now.getDate())}`;
}

function isoToLocalParts(iso: string): { date: string; time: string } {
  const d = new Date(iso);
  return {
    date: `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`,
    time: `${pad2(d.getHours())}:${pad2(d.getMinutes())}`,
  };
}

function localDateTimeToIso(dateStr: string, timeStr: string): string {
  const [y, m, d] = dateStr.split("-").map(Number);
  const [hh, mm] = timeStr.split(":").map(Number);
  return new Date(y, m - 1, d, hh, mm, 0, 0).toISOString();
}

function formatDateDa(dateStr: string): string {
  const [y, m, d] = dateStr.split("-").map(Number);
  return new Intl.DateTimeFormat("da-DK", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  }).format(new Date(y, m - 1, d));
}

function formatDateTimeDa(iso: string): string {
  try {
    return new Intl.DateTimeFormat("da-DK", {
      timeZone: "Europe/Copenhagen",
      day: "2-digit",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}

function isPeriodLocked(period: PlanningPeriodRead): boolean {
  if (period.status !== "OPEN_FOR_WISHES") {
    return true;
  }
  return new Date(period.wish_deadline_at).getTime() <= Date.now();
}

function isRecordLockedForEmployee(
  record: UnavailabilityRead,
  periods: PlanningPeriodRead[]
): boolean {
  if (record.status === "GODKENDT" || record.status === "AFVIST") {
    return true;
  }
  if (record.planning_period_id) {
    const linked = periods.find((p) => p.id === record.planning_period_id);
    if (linked && isPeriodLocked(linked)) {
      return true;
    }
  }
  const startParts = isoToLocalParts(record.starts_at);
  const endDateObj = new Date(new Date(record.ends_at).getTime() - 1);
  const endParts = isoToLocalParts(endDateObj.toISOString());
  for (const period of periods) {
    if (
      period.start_date <= endParts.date &&
      period.end_date >= startParts.date &&
      isPeriodLocked(period)
    ) {
      return true;
    }
  }
  return false;
}

function PeriodStatusBadge({ period }: { period: PlanningPeriodRead }) {
  if (period.status === "PUBLISHED") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-900">
        <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden={true} />
        Udgivet
      </span>
    );
  }
  if (isPeriodLocked(period)) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-950">
        <Lock className="h-3 w-3 shrink-0" aria-hidden={true} />
        Låst (deadline udløbet)
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-brand-200 bg-brand-50 px-2.5 py-0.5 text-xs font-medium text-brand-900">
      <Clock className="h-3 w-3 shrink-0" aria-hidden={true} />
      Åben for ønsker
    </span>
  );
}

function RecordTypeBadge({ type }: { type: UnavailabilityType }) {
  if (type === "FERIEOENSKE") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-sky-200 bg-sky-50 px-2.5 py-0.5 text-xs font-semibold text-sky-900">
        <Palmtree className="h-3 w-3 shrink-0" aria-hidden={true} />
        Ferieønske
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-stone-300 bg-stone-100 px-2.5 py-0.5 text-xs font-semibold text-stone-800">
      <CalendarOff className="h-3 w-3 shrink-0" aria-hidden={true} />
      Utilgængelighed
    </span>
  );
}

function RecordStatusBadge({ status }: { status: UnavailabilityStatus }) {
  switch (status) {
    case "GODKENDT":
      return (
        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-900">
          <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden={true} />
          Godkendt
        </span>
      );
    case "AFVIST":
      return (
        <span className="inline-flex items-center gap-1 rounded-full border border-red-200 bg-red-50 px-2.5 py-0.5 text-xs font-medium text-red-900">
          <AlertCircle className="h-3 w-3 shrink-0" aria-hidden={true} />
          Afvist
        </span>
      );
    case "AFVENTER":
      return (
        <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-950">
          <Clock className="h-3 w-3 shrink-0" aria-hidden={true} />
          Afventer
        </span>
      );
    case "REGISTRERET":
    default:
      return (
        <span className="inline-flex items-center gap-1 rounded-full border border-brand-200 bg-brand-50 px-2.5 py-0.5 text-xs font-medium text-brand-900">
          <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden={true} />
          Registreret
        </span>
      );
  }
}

export function UtilgaengelighedPage() {
  const { user, isManager } = useAuth();

  const [periods, setPeriods] = useState<PlanningPeriodRead[]>([]);
  const [records, setRecords] = useState<UnavailabilityRead[]>([]);
  const [staff, setStaff] = useState<EmployeeManagerDetail[]>([]);
  const [selectedPeriodId, setSelectedPeriodId] = useState<string>("ALL");

  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [feedbackBanner, setFeedbackBanner] = useState<string | null>(null);

  // Create / Edit unavailability modal
  const [wishModalOpen, setWishModalOpen] = useState(false);
  const [editingRecord, setEditingRecord] = useState<UnavailabilityRead | null>(
    null
  );
  const [wishForm, setWishForm] = useState<WishFormState>(() => ({
    employee_id: "",
    planning_period_id: "",
    record_type: "UTILGAENGELIGHED",
    start_date: todayDateInput(),
    start_time: "08:00",
    end_date: todayDateInput(),
    end_time: "19:00",
    all_day: false,
    note: "",
  }));
  const [wishError, setWishError] = useState<string | null>(null);
  const [wishSubmitting, setWishSubmitting] = useState(false);

  // Confirm withdraw modal
  const [deleteTarget, setDeleteTarget] = useState<UnavailabilityRead | null>(
    null
  );
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [deleteSubmitting, setDeleteSubmitting] = useState(false);

  // Manager open planning period modal
  const [periodModalOpen, setPeriodModalOpen] = useState(false);
  const [periodForm, setPeriodForm] = useState<PeriodFormState>(() => {
    const today = todayDateInput();
    return {
      name: "",
      start_date: today,
      end_date: today,
      deadline_date: today,
      deadline_time: "23:59",
    };
  });
  const [periodError, setPeriodError] = useState<string | null>(null);
  const [periodSubmitting, setPeriodSubmitting] = useState(false);

  const loadData = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      setLoadError(null);
      try {
        const [periodsData, recordsData, staffData] = await Promise.all([
          fetchPlanningPeriods(signal),
          fetchUnavailability(undefined, signal),
          isManager ? fetchEmployees(signal) : Promise.resolve([]),
        ]);
        setPeriods(periodsData);
        setRecords(recordsData);
        setStaff(staffData.filter((emp) => emp.is_active));
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        setLoadError(
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke indlæse planlægningsperioder og utilgængelighed."
        );
      } finally {
        setLoading(false);
      }
    },
    [isManager]
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadData(controller.signal);
    return () => controller.abort();
  }, [loadData]);

  // Escape dismissal for open modals
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") {
        return;
      }
      if (deleteTarget && !deleteSubmitting) {
        setDeleteTarget(null);
        setDeleteError(null);
      } else if (periodModalOpen && !periodSubmitting) {
        setPeriodModalOpen(false);
        setPeriodError(null);
      } else if (wishModalOpen && !wishSubmitting) {
        setWishModalOpen(false);
        setWishError(null);
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [
    deleteSubmitting,
    deleteTarget,
    periodModalOpen,
    periodSubmitting,
    wishModalOpen,
    wishSubmitting,
  ]);

  const selectedPeriod = useMemo(
    () =>
      selectedPeriodId === "ALL"
        ? null
        : periods.find((p) => p.id === selectedPeriodId) ?? null,
    [periods, selectedPeriodId]
  );

  const openPeriod = useMemo(
    () => periods.find((p) => !isPeriodLocked(p)) ?? null,
    [periods]
  );

  const visibleRecords = useMemo(() => {
    if (selectedPeriodId === "ALL") {
      return records;
    }
    return records.filter((rec) => rec.planning_period_id === selectedPeriodId);
  }, [records, selectedPeriodId]);

  const openCreateWishModal = () => {
    const defaultPeriod =
      selectedPeriod && (isManager || !isPeriodLocked(selectedPeriod))
        ? selectedPeriod
        : openPeriod;
    const defaultDate = defaultPeriod
      ? defaultPeriod.start_date
      : todayDateInput();
    const defaultEmployeeId = isManager
      ? staff[0]?.id ?? user?.id ?? ""
      : user?.id ?? "";

    setEditingRecord(null);
    setWishForm({
      employee_id: defaultEmployeeId,
      planning_period_id: defaultPeriod?.id ?? "",
      record_type: "UTILGAENGELIGHED",
      start_date: defaultDate,
      start_time: "08:00",
      end_date: defaultDate,
      end_time: "19:00",
      all_day: false,
      note: "",
    });
    setWishError(null);
    setWishModalOpen(true);
  };

  const openEditWishModal = (record: UnavailabilityRead) => {
    const startParts = isoToLocalParts(record.starts_at);
    const endParts = isoToLocalParts(record.ends_at);
    const allDay = startParts.time === "00:00" && endParts.time === "23:59";
    setEditingRecord(record);
    setWishForm({
      employee_id: record.employee_id,
      planning_period_id: record.planning_period_id ?? "",
      record_type: record.record_type,
      start_date: startParts.date,
      start_time: startParts.time,
      end_date: endParts.date,
      end_time: endParts.time,
      all_day: allDay,
      note: record.note ?? "",
    });
    setWishError(null);
    setWishModalOpen(true);
  };

  const handleOpenPeriodSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setPeriodError(null);

    if (periodForm.name.trim().length < 2) {
      setPeriodError("Indtast et navn på mindst 2 tegn (fx Januar 2027).");
      return;
    }
    if (periodForm.end_date < periodForm.start_date) {
      setPeriodError("Slutdato skal være samme dag som eller efter startdato.");
      return;
    }

    setPeriodSubmitting(true);
    try {
      const created = await createPlanningPeriod({
        name: periodForm.name.trim(),
        start_date: periodForm.start_date,
        end_date: periodForm.end_date,
        wish_deadline_at: localDateTimeToIso(
          periodForm.deadline_date,
          periodForm.deadline_time
        ),
      });
      setPeriods((prev) => [created, ...prev]);
      setSelectedPeriodId(created.id);
      setPeriodModalOpen(false);
      setFeedbackBanner(
        `Planlægningsperioden "${created.name}" er åbnet, og alle aktive medarbejdere har modtaget en deadline-notifikation.`
      );
    } catch (err) {
      setPeriodError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke oprette planlægningsperioden. Prøv igen."
      );
    } finally {
      setPeriodSubmitting(false);
    }
  };

  const handleWishSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setWishError(null);

    const startTime = wishForm.all_day ? "00:00" : wishForm.start_time;
    const endTime = wishForm.all_day ? "23:59" : wishForm.end_time;
    const startsAtIso = localDateTimeToIso(wishForm.start_date, startTime);
    const endsAtIso = localDateTimeToIso(wishForm.end_date, endTime);

    if (new Date(endsAtIso).getTime() <= new Date(startsAtIso).getTime()) {
      setWishError("Sluttidspunktet skal ligge efter starttidspunktet.");
      return;
    }

    setWishSubmitting(true);
    try {
      if (editingRecord) {
        const updated = await updateUnavailability(editingRecord.id, {
          record_type: wishForm.record_type,
          starts_at: startsAtIso,
          ends_at: endsAtIso,
          note: wishForm.note.trim() ? wishForm.note.trim() : null,
        });
        setRecords((prev) =>
          prev.map((item) => (item.id === updated.id ? updated : item))
        );
        setFeedbackBanner("Registreringen blev opdateret.");
      } else {
        const created = await createUnavailability({
          employee_id: isManager ? wishForm.employee_id || null : undefined,
          planning_period_id: wishForm.planning_period_id || null,
          record_type: wishForm.record_type,
          starts_at: startsAtIso,
          ends_at: endsAtIso,
          note: wishForm.note.trim() ? wishForm.note.trim() : null,
        });
        setRecords((prev) =>
          [...prev, created].sort(
            (a, b) =>
              new Date(a.starts_at).getTime() - new Date(b.starts_at).getTime()
          )
        );
        setFeedbackBanner(
          created.record_type === "FERIEOENSKE"
            ? "Ferieønske er indsendt og afventer butikschefens vurdering."
            : "Utilgængelighed er registreret."
        );
      }
      setWishModalOpen(false);
      setEditingRecord(null);
    } catch (err) {
      setWishError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke gemme registreringen. Prøv igen."
      );
    } finally {
      setWishSubmitting(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) {
      return;
    }
    setDeleteSubmitting(true);
    setDeleteError(null);
    try {
      await deleteUnavailability(deleteTarget.id);
      setRecords((prev) => prev.filter((item) => item.id !== deleteTarget.id));
      setDeleteTarget(null);
      setFeedbackBanner("Registreringen er trukket tilbage.");
    } catch (err) {
      setDeleteError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke trække registreringen tilbage. Prøv igen."
      );
    } finally {
      setDeleteSubmitting(false);
    }
  };

  const selectedPeriodLockedForEmployee =
    !isManager && selectedPeriod !== null && isPeriodLocked(selectedPeriod);

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-xl font-semibold text-stone-900">
            Utilgængelighed og ferieønsker
          </h2>
          <p className="mt-1 text-sm text-stone-600">
            {isManager
              ? "Åbn planlægningsperioder med indmeldingsdeadline, se teamets ønsker og registrér aftalte ændringer efter deadline."
              : "Indmeld eksamener, fritidsaktiviteter og ferieønsker inden planlægningsdeadlinen."}
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          {isManager && (
            <button
              type="button"
              onClick={() => {
                setPeriodError(null);
                setPeriodModalOpen(true);
              }}
              className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-xl border border-brand-800 bg-white px-4 py-2 text-sm font-semibold text-brand-900 transition hover:bg-brand-50"
            >
              <CalendarClock className="h-4 w-4 shrink-0" aria-hidden={true} />
              Åbn planlægningsperiode
            </button>
          )}
          <button
            type="button"
            onClick={openCreateWishModal}
            className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-xl bg-brand-900 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-800"
          >
            <Plus className="h-4 w-4 shrink-0" aria-hidden={true} />
            {isManager ? "Registrér for medarbejder" : "Ny indmelding"}
          </button>
        </div>
      </div>

      {/* Confirmation Banner */}
      {feedbackBanner && (
        <div
          role="status"
          className="flex items-start justify-between gap-3 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-950"
        >
          <div className="flex items-start gap-2.5">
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

      {/* Active / Recent Planning Periods & Deadlines */}
      <section aria-labelledby="planning-periods-heading" className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h3
            id="planning-periods-heading"
            className="text-sm font-semibold uppercase tracking-wide text-stone-600"
          >
            Planlægningsperioder &amp; deadlines
          </h3>
          {selectedPeriodId !== "ALL" && (
            <button
              type="button"
              onClick={() => setSelectedPeriodId("ALL")}
              className="min-h-[36px] text-xs font-semibold text-brand-800 underline hover:text-brand-950"
            >
              Vis alle perioder
            </button>
          )}
        </div>

        {loading ? (
          <div className="rounded-2xl border border-stone-200 bg-white p-8 text-center shadow-sm">
            <div className="mx-auto mb-3 h-7 w-7 animate-spin rounded-full border-2 border-brand-200 border-t-brand-800" />
            <p className="text-sm text-stone-600">
              Indlæser planlægningsperioder…
            </p>
          </div>
        ) : loadError ? (
          <div
            role="alert"
            className="rounded-2xl border border-red-200 bg-red-50 p-5 text-red-900"
          >
            <div className="flex items-start gap-3">
              <AlertCircle className="mt-0.5 h-5 w-5 shrink-0" aria-hidden={true} />
              <div className="flex-1">
                <p className="text-sm font-semibold">Kunne ikke hente data</p>
                <p className="mt-1 text-sm">{loadError}</p>
                <button
                  type="button"
                  onClick={() => void loadData()}
                  className="mt-3 inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-red-300 bg-white px-3.5 py-2 text-sm font-medium text-red-900 hover:bg-red-100"
                >
                  <RefreshCw className="h-4 w-4" aria-hidden={true} />
                  Prøv igen
                </button>
              </div>
            </div>
          </div>
        ) : periods.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-6 text-center">
            <CalendarClock
              className="mx-auto h-7 w-7 text-stone-400"
              aria-hidden={true}
            />
            <p className="mt-2 text-sm font-semibold text-stone-900">
              Ingen planlægningsperioder endnu
            </p>
            <p className="mt-1 text-xs text-stone-600">
              {isManager
                ? 'Klik på "Åbn planlægningsperiode" for at åbne en ny periode og give teamet besked om deadlinen.'
                : "Butikschefen har endnu ikke åbnet en planlægningsperiode. Du kan stadig indmelde fremtidige ønsker."}
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {periods.map((period) => {
              const isSelected = selectedPeriodId === period.id;
              return (
                <button
                  key={period.id}
                  type="button"
                  onClick={() =>
                    setSelectedPeriodId(isSelected ? "ALL" : period.id)
                  }
                  className={[
                    "flex min-h-[112px] flex-col justify-between rounded-2xl border p-4 text-left transition",
                    isSelected
                      ? "border-brand-700 bg-brand-50/50 ring-2 ring-brand-200"
                      : "border-stone-200 bg-white shadow-sm hover:border-brand-300",
                  ].join(" ")}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate text-base font-semibold text-stone-900">
                        {period.name}
                      </p>
                      <p className="mt-0.5 text-xs text-stone-600">
                        {formatDateDa(period.start_date)} –{" "}
                        {formatDateDa(period.end_date)}
                      </p>
                    </div>
                    <PeriodStatusBadge period={period} />
                  </div>
                  <p className="mt-3 text-xs font-medium text-stone-700">
                    Deadline:{" "}
                    <span className="font-semibold text-stone-900">
                      {formatDateTimeDa(period.wish_deadline_at)}
                    </span>
                  </p>
                </button>
              );
            })}
          </div>
        )}
      </section>

      {/* Locked Deadline Guidance Banner for Employees */}
      {selectedPeriodLockedForEmployee && selectedPeriod && (
        <div
          role="alert"
          className="flex items-start gap-3 rounded-2xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950"
        >
          <Lock className="mt-0.5 h-5 w-5 shrink-0 text-amber-800" aria-hidden={true} />
          <div>
            <p className="font-semibold">
              Indmelding for {selectedPeriod.name} er låst
            </p>
            <p className="mt-0.5 text-amber-900">
              Deadlinen ({formatDateTimeDa(selectedPeriod.wish_deadline_at)}) er
              udløbet. Har du brug for ændringer, skal de aftales direkte med
              butikschefen, som kan registrere dem for dig.
            </p>
          </div>
        </div>
      )}

      {/* Unavailability & Vacation Wishes List */}
      {!loading && !loadError && (
        <section aria-labelledby="wishes-list-heading" className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3
              id="wishes-list-heading"
              className="text-sm font-semibold uppercase tracking-wide text-stone-600"
            >
              {isManager
                ? `Teamets registreringer (${visibleRecords.length})`
                : `Mine registreringer (${visibleRecords.length})`}
            </h3>
            {selectedPeriod && (
              <span className="rounded-full bg-stone-100 px-3 py-1 text-xs font-medium text-stone-700">
                Filtreret: {selectedPeriod.name}
              </span>
            )}
          </div>

          {visibleRecords.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-8 text-center">
              <CalendarOff
                className="mx-auto h-8 w-8 text-stone-400"
                aria-hidden={true}
              />
              <p className="mt-3 text-sm font-semibold text-stone-900">
                Ingen registreringer endnu
              </p>
              <p className="mt-1 text-sm text-stone-600">
                {isManager
                  ? "Der er ingen utilgængeligheds- eller ferieønsker i denne visning endnu."
                  : 'Klik på "Ny indmelding" for at registrere utilgængelighed eller et ferieønske inden deadlinen.'}
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {visibleRecords.map((rec) => {
                const locked =
                  !isManager && isRecordLockedForEmployee(rec, periods);
                const linkedPeriod = periods.find(
                  (p) => p.id === rec.planning_period_id
                );
                const recordedByManagerOnBehalf =
                  rec.recorded_by !== rec.employee_id;

                return (
                  <article
                    key={rec.id}
                    className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm"
                  >
                    <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                      <div className="min-w-0 space-y-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <RecordTypeBadge type={rec.record_type} />
                          <RecordStatusBadge status={rec.status} />
                          {linkedPeriod && (
                            <span className="rounded-full bg-stone-100 px-2.5 py-0.5 text-xs font-medium text-stone-700">
                              {linkedPeriod.name}
                            </span>
                          )}
                          {recordedByManagerOnBehalf && (
                            <span className="inline-flex items-center gap-1 rounded-full border border-brand-200 bg-brand-50 px-2.5 py-0.5 text-xs font-medium text-brand-900">
                              <UserCheck
                                className="h-3 w-3 shrink-0"
                                aria-hidden={true}
                              />
                              Registreret af butikschef
                            </span>
                          )}
                        </div>

                        {isManager && rec.employee_name && (
                          <p className="text-sm font-semibold text-stone-900">
                            {rec.employee_name}
                          </p>
                        )}

                        <p className="text-sm font-medium text-stone-800">
                          {formatDateTimeDa(rec.starts_at)} –{" "}
                          {formatDateTimeDa(rec.ends_at)}
                        </p>

                        {rec.note && (
                          <p className="text-sm text-stone-600">{rec.note}</p>
                        )}
                      </div>

                      <div className="flex shrink-0 flex-wrap items-center gap-2">
                        {locked ? (
                          <span className="inline-flex min-h-[40px] items-center gap-1.5 rounded-xl border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs font-medium text-amber-900">
                            <Lock className="h-3.5 w-3.5" aria-hidden={true} />
                            Låst · Kontakt butikschef
                          </span>
                        ) : (
                          <>
                            <button
                              type="button"
                              onClick={() => openEditWishModal(rec)}
                              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-xs font-semibold text-stone-800 transition hover:bg-stone-50"
                            >
                              <Pencil className="h-3.5 w-3.5" aria-hidden={true} />
                              Redigér
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setDeleteTarget(rec);
                                setDeleteError(null);
                              }}
                              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2 text-xs font-semibold text-red-800 transition hover:bg-red-100"
                            >
                              <Trash2 className="h-3.5 w-3.5" aria-hidden={true} />
                              Træk tilbage
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* Manager Open Planning Period Modal */}
      {periodModalOpen && isManager && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="open-period-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          <div
            className="fixed inset-0 bg-stone-950/50"
            onClick={() => {
              if (!periodSubmitting) {
                setPeriodModalOpen(false);
                setPeriodError(null);
              }
            }}
          />
          <div className="relative max-h-[90vh] w-full max-w-md overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3
                  id="open-period-modal-title"
                  className="text-lg font-semibold text-stone-900"
                >
                  Åbn ny planlægningsperiode
                </h3>
                <p className="mt-1 text-xs text-stone-600">
                  Alle aktive medarbejdere modtager automatisk en notifikation
                  med deadlinen for ønsker.
                </p>
              </div>
              <button
                type="button"
                disabled={periodSubmitting}
                onClick={() => {
                  setPeriodModalOpen(false);
                  setPeriodError(null);
                }}
                aria-label="Luk"
                className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100"
              >
                <X className="h-5 w-5" aria-hidden={true} />
              </button>
            </div>

            {periodError && (
              <div
                role="alert"
                className="mt-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 text-sm text-red-900"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden={true} />
                <span>{periodError}</span>
              </div>
            )}

            <form onSubmit={handleOpenPeriodSubmit} className="mt-5 space-y-4">
              <div>
                <label
                  htmlFor="pp-name"
                  className="block text-sm font-medium text-stone-800"
                >
                  Navn på periode
                </label>
                <input
                  id="pp-name"
                  type="text"
                  required
                  minLength={2}
                  value={periodForm.name}
                  onChange={(e) =>
                    setPeriodForm((prev) => ({ ...prev, name: e.target.value }))
                  }
                  placeholder="Fx Februar 2027"
                  className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3.5 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor="pp-start"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Startdato
                  </label>
                  <input
                    id="pp-start"
                    type="date"
                    required
                    value={periodForm.start_date}
                    onChange={(e) =>
                      setPeriodForm((prev) => ({
                        ...prev,
                        start_date: e.target.value,
                      }))
                    }
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  />
                </div>
                <div>
                  <label
                    htmlFor="pp-end"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Slutdato
                  </label>
                  <input
                    id="pp-end"
                    type="date"
                    required
                    value={periodForm.end_date}
                    onChange={(e) =>
                      setPeriodForm((prev) => ({
                        ...prev,
                        end_date: e.target.value,
                      }))
                    }
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor="pp-deadline-date"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Deadline-dato
                  </label>
                  <input
                    id="pp-deadline-date"
                    type="date"
                    required
                    value={periodForm.deadline_date}
                    onChange={(e) =>
                      setPeriodForm((prev) => ({
                        ...prev,
                        deadline_date: e.target.value,
                      }))
                    }
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  />
                </div>
                <div>
                  <label
                    htmlFor="pp-deadline-time"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Deadline-klokkeslæt
                  </label>
                  <input
                    id="pp-deadline-time"
                    type="time"
                    required
                    value={periodForm.deadline_time}
                    onChange={(e) =>
                      setPeriodForm((prev) => ({
                        ...prev,
                        deadline_time: e.target.value,
                      }))
                    }
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  />
                </div>
              </div>

              <div className="flex flex-col-reverse gap-2 pt-2 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  disabled={periodSubmitting}
                  onClick={() => {
                    setPeriodModalOpen(false);
                    setPeriodError(null);
                  }}
                  className="min-h-[44px] rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50"
                >
                  Annullér
                </button>
                <button
                  type="submit"
                  disabled={periodSubmitting}
                  className="min-h-[44px] rounded-xl bg-brand-900 px-5 py-2 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-60"
                >
                  {periodSubmitting ? "Åbner…" : "Åbn periode og send besked"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Submit / Edit Unavailability Modal */}
      {wishModalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="wish-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          <div
            className="fixed inset-0 bg-stone-950/50"
            onClick={() => {
              if (!wishSubmitting) {
                setWishModalOpen(false);
                setWishError(null);
              }
            }}
          />
          <div className="relative max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3
                  id="wish-modal-title"
                  className="text-lg font-semibold text-stone-900"
                >
                  {editingRecord
                    ? "Redigér registrering"
                    : isManager
                      ? "Registrér på vegne af medarbejder"
                      : "Indmeld utilgængelighed eller ferieønske"}
                </h3>
                <p className="mt-1 text-xs text-stone-600">
                  {isManager
                    ? "Som butikschef kan du også registrere eller tilpasse aftalte ændringer efter deadlinen."
                    : "Kan redigeres eller trækkes tilbage indtil planlægningsdeadlinen udløber."}
                </p>
              </div>
              <button
                type="button"
                disabled={wishSubmitting}
                onClick={() => {
                  setWishModalOpen(false);
                  setWishError(null);
                }}
                aria-label="Luk formular"
                className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100"
              >
                <X className="h-5 w-5" aria-hidden={true} />
              </button>
            </div>

            {wishError && (
              <div
                role="alert"
                className="mt-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 text-sm text-red-900"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden={true} />
                <span>{wishError}</span>
              </div>
            )}

            <form onSubmit={handleWishSubmit} className="mt-5 space-y-4">
              {isManager && !editingRecord && (
                <div>
                  <label
                    htmlFor="wish-employee"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Medarbejder
                  </label>
                  <select
                    id="wish-employee"
                    value={wishForm.employee_id}
                    onChange={(e) =>
                      setWishForm((prev) => ({
                        ...prev,
                        employee_id: e.target.value,
                      }))
                    }
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3.5 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  >
                    {staff.map((emp) => (
                      <option key={emp.id} value={emp.id}>
                        {emp.full_name} ({emp.email})
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {!editingRecord && periods.length > 0 && (
                <div>
                  <label
                    htmlFor="wish-period"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Planlægningsperiode (valgfri)
                  </label>
                  <select
                    id="wish-period"
                    value={wishForm.planning_period_id}
                    onChange={(e) =>
                      setWishForm((prev) => ({
                        ...prev,
                        planning_period_id: e.target.value,
                      }))
                    }
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3.5 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  >
                    <option value="">Ingen specifik periode</option>
                    {periods.map((period) => (
                      <option key={period.id} value={period.id}>
                        {period.name}
                        {isPeriodLocked(period) ? " (Låst)" : " (Åben)"}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <div>
                <label
                  htmlFor="wish-type"
                  className="block text-sm font-medium text-stone-800"
                >
                  Type
                </label>
                <select
                  id="wish-type"
                  value={wishForm.record_type}
                  onChange={(e) =>
                    setWishForm((prev) => ({
                      ...prev,
                      record_type: e.target.value as UnavailabilityType,
                    }))
                  }
                  className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3.5 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                >
                  <option value="UTILGAENGELIGHED">
                    Utilgængelighed (fx eksamen, studie, privat aftale)
                  </option>
                  <option value="FERIEOENSKE">
                    Ferieønske (afventer butikschefens godkendelse)
                  </option>
                </select>
              </div>

              <label className="flex min-h-[44px] cursor-pointer items-center gap-2.5 rounded-xl border border-stone-200 bg-stone-50 px-3.5 py-2 text-sm text-stone-800">
                <input
                  type="checkbox"
                  checked={wishForm.all_day}
                  onChange={(e) =>
                    setWishForm((prev) => ({
                      ...prev,
                      all_day: e.target.checked,
                    }))
                  }
                  className="h-4 w-4 rounded border-stone-300 text-brand-800 focus:ring-brand-700"
                />
                <span>Hele dagen (00:00 – 23:59)</span>
              </label>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor="wish-start-date"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Fra dato
                  </label>
                  <input
                    id="wish-start-date"
                    type="date"
                    required
                    value={wishForm.start_date}
                    onChange={(e) =>
                      setWishForm((prev) => ({
                        ...prev,
                        start_date: e.target.value,
                        end_date:
                          prev.end_date < e.target.value
                            ? e.target.value
                            : prev.end_date,
                      }))
                    }
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  />
                </div>
                {!wishForm.all_day && (
                  <div>
                    <label
                      htmlFor="wish-start-time"
                      className="block text-sm font-medium text-stone-800"
                    >
                      Fra kl.
                    </label>
                    <input
                      id="wish-start-time"
                      type="time"
                      required
                      value={wishForm.start_time}
                      onChange={(e) =>
                        setWishForm((prev) => ({
                          ...prev,
                          start_time: e.target.value,
                        }))
                      }
                      className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                    />
                  </div>
                )}
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor="wish-end-date"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Til dato
                  </label>
                  <input
                    id="wish-end-date"
                    type="date"
                    required
                    value={wishForm.end_date}
                    onChange={(e) =>
                      setWishForm((prev) => ({
                        ...prev,
                        end_date: e.target.value,
                      }))
                    }
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  />
                </div>
                {!wishForm.all_day && (
                  <div>
                    <label
                      htmlFor="wish-end-time"
                      className="block text-sm font-medium text-stone-800"
                    >
                      Til kl.
                    </label>
                    <input
                      id="wish-end-time"
                      type="time"
                      required
                      value={wishForm.end_time}
                      onChange={(e) =>
                        setWishForm((prev) => ({
                          ...prev,
                          end_time: e.target.value,
                        }))
                      }
                      className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                    />
                  </div>
                )}
              </div>

              <div>
                <label
                  htmlFor="wish-note"
                  className="block text-sm font-medium text-stone-800"
                >
                  Bemærkning (valgfri)
                </label>
                <textarea
                  id="wish-note"
                  rows={2}
                  value={wishForm.note}
                  onChange={(e) =>
                    setWishForm((prev) => ({ ...prev, note: e.target.value }))
                  }
                  placeholder="Fx CBS skriftlig eksamen eller familieferie"
                  className="mt-1 w-full rounded-xl border border-stone-300 px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </div>

              <div className="flex flex-col-reverse gap-2 pt-2 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  disabled={wishSubmitting}
                  onClick={() => {
                    setWishModalOpen(false);
                    setWishError(null);
                  }}
                  className="min-h-[44px] rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50"
                >
                  Annullér
                </button>
                <button
                  type="submit"
                  disabled={wishSubmitting}
                  className="min-h-[44px] rounded-xl bg-brand-900 px-5 py-2 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-60"
                >
                  {wishSubmitting
                    ? "Gemmer…"
                    : editingRecord
                      ? "Gem ændringer"
                      : "Gem registrering"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Confirm Withdraw Modal */}
      {deleteTarget && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="delete-wish-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          <div
            className="fixed inset-0 bg-stone-950/50"
            onClick={() => {
              if (!deleteSubmitting) {
                setDeleteTarget(null);
                setDeleteError(null);
              }
            }}
          />
          <div className="relative w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <h3
              id="delete-wish-modal-title"
              className="text-base font-semibold text-stone-900"
            >
              Træk registrering tilbage?
            </h3>
            <p className="mt-1.5 text-sm text-stone-600">
              Er du sikker på, at du vil fjerne registreringen for{" "}
              <span className="font-semibold text-stone-900">
                {formatDateTimeDa(deleteTarget.starts_at)} –{" "}
                {formatDateTimeDa(deleteTarget.ends_at)}
              </span>
              ?
            </p>

            {deleteError && (
              <div
                role="alert"
                className="mt-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 text-sm text-red-900"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden={true} />
                <span>{deleteError}</span>
              </div>
            )}

            <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <button
                type="button"
                disabled={deleteSubmitting}
                onClick={() => {
                  setDeleteTarget(null);
                  setDeleteError(null);
                }}
                className="min-h-[44px] rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50"
              >
                Annullér
              </button>
              <button
                type="button"
                disabled={deleteSubmitting}
                onClick={() => void handleConfirmDelete()}
                className="min-h-[44px] rounded-xl bg-red-700 px-4 py-2 text-sm font-semibold text-white hover:bg-red-800 disabled:opacity-60"
              >
                {deleteSubmitting ? "Fjerner…" : "Træk tilbage"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
