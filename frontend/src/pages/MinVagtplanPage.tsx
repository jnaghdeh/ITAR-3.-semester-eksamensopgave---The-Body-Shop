/**
 * Mobile-first "Min vagtplan" page (T063, US-07, FR-012, FR-013, FR-014, FR-015).
 *
 * Features:
 * - Upcoming / All / Past published shifts with colour-coded + icon + Danish shift type badge,
 *   start–end times in `Europe/Copenhagen`, break duration, net hours, and overlapping co-workers
 *   (GDPR-safe: zero colleague phone numbers, emails, or wages).
 * - Pending "Afventer accept" shift-change confirmation banners (`EMERGENCY_OVERRIDE` and
 *   `SHORT_NOTICE_EDIT` < 4 weeks) with optional note and *Accepter* / *Afvis* actions.
 * - Calendar-sync modal with copyable Apple/Google `.ics` subscription URL, direct `.ics`
 *   download, and secret link rotation (immediately invalidating prior URL).
 * - Automatic real-time refresh via `/ws` on `schedule.published`, `shift.updated`, and `swap.updated`.
 * - Responsive down to 375px width with zero horizontal scrolling and `>= 44x44px` touch targets.
 */

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  Calendar,
  CalendarCheck2,
  CalendarPlus,
  Check,
  CheckCircle2,
  ChevronRight,
  ClipboardCheck,
  Clock,
  Coffee,
  Copy,
  Download,
  Hourglass,
  Lock,
  LogIn,
  LogOut,
  Moon,
  Package,
  RefreshCw,
  RotateCw,
  ShieldAlert,
  Sun,
  Sunrise,
  Thermometer,
  Users,
  X,
  XCircle,
} from "lucide-react";
import {
  ApiError,
  clockInTimeEntry,
  clockOutTimeEntry,
  createSickReport,
  fetchCalendarToken,
  fetchMyShifts,
  fetchShiftChangeConfirmations,
  fetchSickReports,
  fetchTimeEntries,
  respondToShiftChangeConfirmation,
  rotateCalendarToken,
} from "../api/client";
import type {
  CalendarTokenResponse,
  ShiftChangeConfirmationRead,
  ShiftChangeDecision,
  ShiftRead,
  SickReportRead,
  TimeEntryDetailWithSupplements,
} from "../api/types";
import { formatShiftTimeDa } from "../components/ShiftCard";
import { ShiftChecklistHandoverPanel } from "../components/ShiftChecklistHandoverPanel";
import { useAuth } from "../context/AuthContext";
import { useNotifications } from "../context/NotificationContext";

type ShiftFilter = "UPCOMING" | "ALL" | "PAST";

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

function addDaysIso(isoDate: string, delta: number): string {
  const [y, m, d] = isoDate.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + delta));
  return dt.toISOString().slice(0, 10);
}

function formatLongDateDa(localDate: string): string {
  try {
    const [y, m, d] = localDate.split("-").map(Number);
    const formatted = new Intl.DateTimeFormat("da-DK", {
      weekday: "long",
      day: "numeric",
      month: "short",
      year: "numeric",
    }).format(new Date(y, m - 1, d));
    return formatted.charAt(0).toUpperCase() + formatted.slice(1);
  } catch {
    return localDate;
  }
}

function formatDateTimeRangeDa(startsIso: string, endsIso: string): string {
  try {
    const datePart = new Intl.DateTimeFormat("da-DK", {
      timeZone: "Europe/Copenhagen",
      day: "2-digit",
      month: "short",
      year: "numeric",
    }).format(new Date(startsIso));
    return `${datePart} · ${formatShiftTimeDa(startsIso)}–${formatShiftTimeDa(endsIso)}`;
  } catch {
    return "";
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

function ShiftTypeIcon({ code }: { code: string }) {
  switch (code) {
    case "AABNEVAGT":
      return <Sunrise className="h-3.5 w-3.5 shrink-0" aria-hidden={true} />;
    case "LUKKEVAGT":
      return <Moon className="h-3.5 w-3.5 shrink-0" aria-hidden={true} />;
    case "VAREOPFYLDNING":
      return <Package className="h-3.5 w-3.5 shrink-0" aria-hidden={true} />;
    case "MELLEMVAGT":
    default:
      return <Sun className="h-3.5 w-3.5 shrink-0" aria-hidden={true} />;
  }
}

export function MinVagtplanPage() {
  const { user } = useAuth();
  const { pushToast, subscribeWsEvent, refreshNavBadges } = useNotifications();

  const [shifts, setShifts] = useState<ShiftRead[]>([]);
  const [confirmations, setConfirmations] = useState<
    ShiftChangeConfirmationRead[]
  >([]);
  const [sickReports, setSickReports] = useState<SickReportRead[]>([]);
  const [timeEntries, setTimeEntries] = useState<
    TimeEntryDetailWithSupplements[]
  >([]);
  const [clockActionShiftId, setClockActionShiftId] = useState<string | null>(
    null
  );
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [errorDa, setErrorDa] = useState<string | null>(null);
  const [filter, setFilter] = useState<ShiftFilter>("UPCOMING");

  // Pending shift-change confirmation response state
  const [noteByConfId, setNoteByConfId] = useState<Record<string, string>>({});
  const [submittingConfId, setSubmittingConfId] = useState<string | null>(null);

  // Compact checklist & handover-notes dialog per shift (US-17, T132, T177)
  const [checklistModalShift, setChecklistModalShift] =
    useState<ShiftRead | null>(null);
  const checklistDialogRef = useRef<HTMLDialogElement | null>(null);
  const checklistPointerDownOutsideRef = useRef(false);

  // Acute sickness reporting modal state (US-12, FR-022)
  const [sickModalOpen, setSickModalOpen] = useState(false);
  const [sickModalStep, setSickModalStep] = useState<"SELECT" | "CONFIRM">(
    "SELECT"
  );
  const [selectedSickShiftIds, setSelectedSickShiftIds] = useState<string[]>(
    []
  );
  const [sickNote, setSickNote] = useState("");
  const [sickErrorDa, setSickErrorDa] = useState<string | null>(null);
  const [sickSubmitting, setSickSubmitting] = useState(false);

  // Calendar-sync modal state
  const [calendarModalOpen, setCalendarModalOpen] = useState(false);
  const [calendarData, setCalendarData] =
    useState<CalendarTokenResponse | null>(null);
  const [calendarLoading, setCalendarLoading] = useState(false);
  const [calendarErrorDa, setCalendarErrorDa] = useState<string | null>(null);
  const [copiedLink, setCopiedLink] = useState(false);
  const [confirmRotate, setConfirmRotate] = useState(false);
  const [isRotating, setIsRotating] = useState(false);
  const urlInputRef = useRef<HTMLInputElement | null>(null);

  const loadData = useCallback(async (opts?: { silent?: boolean }) => {
    const silent = Boolean(opts?.silent);
    if (silent) {
      setIsRefreshing(true);
    } else {
      setIsLoading(true);
    }
    setErrorDa(null);

    try {
      const todayPayPeriod = getTodayCopenhagenIso().slice(0, 7);
      const [myShifts, myConfs, mySickReports, timeData] = await Promise.all([
        fetchMyShifts(),
        fetchShiftChangeConfirmations(),
        fetchSickReports(),
        fetchTimeEntries(todayPayPeriod).catch(() => null),
      ]);
      setShifts(myShifts);
      setConfirmations(myConfs);
      setSickReports(mySickReports);
      setTimeEntries(timeData?.entries ?? []);
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorDa(err.detail);
      } else {
        setErrorDa("Kunne ikke hente din vagtplan. Prøv igen om et øjeblik.");
      }
    } finally {
      setIsLoading(false);
      setIsRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  // Real-time refresh when schedule is published or shifts/swaps update
  useEffect(() => {
    return subscribeWsEvent((envelope) => {
      if (
        envelope.event === "schedule.published" ||
        envelope.event === "shift.updated" ||
        envelope.event === "swap.updated"
      ) {
        void loadData({ silent: true });
      }
    });
  }, [subscribeWsEvent, loadData]);

  // Native <dialog> open/close lifecycle for checklist modal
  useEffect(() => {
    const dialog = checklistDialogRef.current;
    if (!dialog) return;
    if (checklistModalShift) {
      if (!dialog.open) {
        dialog.showModal();
      }
    } else if (dialog.open) {
      dialog.close();
    }
  }, [checklistModalShift]);

  // Escape dismissal for custom overlay modals
  useEffect(() => {
    if (!calendarModalOpen && !sickModalOpen) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        if (sickModalOpen && !sickSubmitting) {
          setSickModalOpen(false);
          setSickModalStep("SELECT");
          setSickErrorDa(null);
        } else if (calendarModalOpen) {
          setCalendarModalOpen(false);
          setConfirmRotate(false);
        }
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [calendarModalOpen, sickModalOpen, sickSubmitting]);

  const openCalendarModal = async () => {
    setCalendarModalOpen(true);
    setConfirmRotate(false);
    setCopiedLink(false);
    setCalendarErrorDa(null);
    setCalendarLoading(true);
    try {
      const tokenResp = await fetchCalendarToken();
      setCalendarData(tokenResp);
    } catch (err) {
      setCalendarErrorDa(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke hente kalenderlinket. Prøv igen om et øjeblik."
      );
    } finally {
      setCalendarLoading(false);
    }
  };

  const handleCopySubscriptionUrl = async () => {
    if (!calendarData) {
      return;
    }
    const url = calendarData.subscription_url;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(url);
      } else if (urlInputRef.current) {
        urlInputRef.current.focus();
        urlInputRef.current.select();
        document.execCommand("copy");
      }
      setCopiedLink(true);
      pushToast({
        titleDa: "Kalenderlink kopieret",
        bodyDa:
          "Indsæt linket i Apple Kalender eller Google Kalender for automatisk synkronisering.",
        linkPath: null,
        variant: "success",
      });
      setTimeout(() => setCopiedLink(false), 3000);
    } catch {
      if (urlInputRef.current) {
        urlInputRef.current.focus();
        urlInputRef.current.select();
      }
      pushToast({
        titleDa: "Kopiér linket manuelt",
        bodyDa: "Linket er markeret i feltet – tryk Kopiér for at gemme det.",
        linkPath: null,
        variant: "info",
      });
    }
  };

  const handleRotateToken = async () => {
    setIsRotating(true);
    setCalendarErrorDa(null);
    try {
      const rotated = await rotateCalendarToken();
      setCalendarData(rotated);
      setConfirmRotate(false);
      setCopiedLink(false);
      pushToast({
        titleDa: "Nyt kalenderlink genereret",
        bodyDa:
          "Dit gamle kalenderlink er nu spærret (404). Tilføj det nye link i din kalender-app.",
        linkPath: null,
        variant: "success",
      });
    } catch (err) {
      setCalendarErrorDa(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke generere et nyt kalenderlink."
      );
    } finally {
      setIsRotating(false);
    }
  };

  const handleConfirmationDecision = async (
    conf: ShiftChangeConfirmationRead,
    decision: ShiftChangeDecision
  ) => {
    setSubmittingConfId(conf.id);
    try {
      const note = (noteByConfId[conf.id] ?? "").trim();
      await respondToShiftChangeConfirmation(conf.id, {
        decision,
        note: note || null,
      });
      setNoteByConfId((prev) => {
        const next = { ...prev };
        delete next[conf.id];
        return next;
      });
      pushToast({
        titleDa:
          decision === "ACCEPTER"
            ? "Vagtændring accepteret"
            : "Vagtændring afvist",
        bodyDa:
          decision === "ACCEPTER"
            ? "Butikschefen er blevet underrettet om din accept."
            : conf.reason_type === "SHORT_NOTICE_EDIT"
              ? "Vagten er tilbageført og butikschefen er underrettet."
              : "Du er taget af vagten, og butikschefen er blevet underrettet.",
        linkPath: null,
        variant: decision === "ACCEPTER" ? "success" : "warning",
      });
      await loadData({ silent: true });
    } catch (err) {
      pushToast({
        titleDa: "Kunne ikke gemme dit svar",
        bodyDa:
          err instanceof ApiError
            ? err.detail
            : "Prøv igen om et øjeblik.",
        linkPath: null,
        variant: "error",
      });
    } finally {
      setSubmittingConfId(null);
    }
  };

  const nowMs = Date.now();
  const todayIso = getTodayCopenhagenIso();
  const tomorrowIso = addDaysIso(todayIso, 1);

  const timeEntryByShiftId = useMemo(() => {
    const map = new Map<string, TimeEntryDetailWithSupplements>();
    for (const entry of timeEntries) {
      if (!entry.shift_id) continue;
      const existing = map.get(entry.shift_id);
      // Prefer an active open entry if multiple exist
      if (!existing || (entry.clock_out_at === null && existing.clock_out_at !== null)) {
        map.set(entry.shift_id, entry);
      }
    }
    return map;
  }, [timeEntries]);

  const activeOpenEntry = useMemo(
    () => timeEntries.find((e) => e.clock_out_at === null) ?? null,
    [timeEntries]
  );

  const handleClockInForShift = async (shift: ShiftRead) => {
    setClockActionShiftId(shift.id);
    try {
      const created = await clockInTimeEntry({ shift_id: shift.id });
      pushToast({
        titleDa: "Stemplet ind",
        bodyDa: `Du er nu stemplet ind på ${shift.shift_type_name_da.toLowerCase()} kl. ${formatShiftTimeDa(created.clock_in_at)}.`,
        linkPath: null,
        variant: "success",
      });
      await loadData({ silent: true });
      await refreshNavBadges();
    } catch (err) {
      pushToast({
        titleDa: "Kunne ikke stemple ind",
        bodyDa:
          err instanceof ApiError
            ? err.detail
            : "Prøv igen eller åbn Stempel & timer.",
        linkPath: "/timer",
        variant: "error",
      });
    } finally {
      setClockActionShiftId(null);
    }
  };

  const handleClockOutForShift = async (
    shift: ShiftRead,
    entry: TimeEntryDetailWithSupplements
  ) => {
    setClockActionShiftId(shift.id);
    try {
      const updated = await clockOutTimeEntry(entry.id, {});
      const outTime = formatShiftTimeDa(
        updated.clock_out_at ?? new Date().toISOString()
      );
      pushToast({
        titleDa: "Stemplet ud",
        bodyDa:
          updated.status === "GODKENDT" &&
          updated.approval_source === "AUTO_WITHIN_5M"
            ? `Stemplet ud kl. ${outTime} — godkendt automatisk (±5 min).`
            : `Stemplet ud kl. ${outTime} — sendt til chefens godkendelse.`,
        linkPath: null,
        variant: "success",
      });
      await loadData({ silent: true });
      await refreshNavBadges();
    } catch (err) {
      pushToast({
        titleDa: "Kunne ikke stemple ud",
        bodyDa:
          err instanceof ApiError
            ? err.detail
            : "Prøv igen eller åbn Stempel & timer.",
        linkPath: "/timer",
        variant: "error",
      });
    } finally {
      setClockActionShiftId(null);
    }
  };

  const shiftsById = useMemo(
    () => new Map(shifts.map((s) => [s.id, s])),
    [shifts]
  );

  // Active (`AFVENTER_CHEF` or `GODKENDT`) own sick reports keyed by shift_id
  const activeSickReportByShiftId = useMemo(() => {
    const map = new Map<string, SickReportRead>();
    for (const report of sickReports) {
      if (user && report.employee_id !== user.id) {
        continue;
      }
      if (
        (report.status === "AFVENTER_CHEF" || report.status === "GODKENDT") &&
        !map.has(report.shift_id)
      ) {
        map.set(report.shift_id, report);
      }
    }
    return map;
  }, [sickReports, user]);

  const upcomingShifts = useMemo(
    () => shifts.filter((s) => new Date(s.ends_at).getTime() >= nowMs),
    [shifts, nowMs]
  );

  const reportableShifts = useMemo(
    () =>
      upcomingShifts.filter(
        (s) => !s.is_sick_reported && !activeSickReportByShiftId.has(s.id)
      ),
    [upcomingShifts, activeSickReportByShiftId]
  );

  const selectedSickShifts = useMemo(
    () =>
      selectedSickShiftIds
        .map((id) => shiftsById.get(id))
        .filter((s): s is ShiftRead => Boolean(s)),
    [selectedSickShiftIds, shiftsById]
  );

  const openSickModal = (preselectShiftId?: string) => {
    setSickErrorDa(null);
    setSickModalStep("SELECT");
    setSickNote("");
    if (preselectShiftId) {
      setSelectedSickShiftIds([preselectShiftId]);
    } else if (reportableShifts.length > 0) {
      setSelectedSickShiftIds([reportableShifts[0].id]);
    } else {
      setSelectedSickShiftIds([]);
    }
    setSickModalOpen(true);
  };

  const toggleSickShiftSelection = (shiftId: string) => {
    setSickErrorDa(null);
    setSelectedSickShiftIds((prev) =>
      prev.includes(shiftId)
        ? prev.filter((id) => id !== shiftId)
        : [...prev, shiftId]
    );
  };

  const handleConfirmSickSubmit = async () => {
    if (selectedSickShiftIds.length === 0) {
      setSickErrorDa("Vælg mindst én vagt til sygemelding.");
      setSickModalStep("SELECT");
      return;
    }
    setSickSubmitting(true);
    setSickErrorDa(null);
    try {
      const created = await createSickReport({
        shift_ids: selectedSickShiftIds,
        note: sickNote.trim() ? sickNote.trim() : null,
      });
      setSickModalOpen(false);
      setSickModalStep("SELECT");
      setSelectedSickShiftIds([]);
      setSickNote("");
      const isDirectApproved = created.every((r) => r.status === "GODKENDT");
      pushToast({
        titleDa: isDirectApproved
          ? "Sygemelding registreret"
          : "Sygemelding sendt til butikschefen",
        bodyDa: isDirectApproved
          ? `${created.length} vagt${created.length === 1 ? "" : "er"} er markeret som sygemeldt.`
          : "Din sygemelding har status 'Afventer chefens godkendelse'. Butikschefen har straks modtaget besked.",
        linkPath: "/utilgaengelighed",
        variant: "success",
      });
      await loadData({ silent: true });
    } catch (err) {
      setSickErrorDa(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke indsende sygemeldingen. Dine indtastninger er bevaret – prøv igen."
      );
    } finally {
      setSickSubmitting(false);
    }
  };

  const pendingConfirmations = useMemo(
    () =>
      confirmations.filter(
        (c) =>
          c.status === "AFVENTER_MEDARBEJDER" &&
          (user ? c.employee_id === user.id : true)
      ),
    [confirmations, user]
  );

  const pastShifts = useMemo(
    () =>
      shifts
        .filter((s) => new Date(s.ends_at).getTime() < nowMs)
        .sort(
          (a, b) =>
            new Date(b.starts_at).getTime() - new Date(a.starts_at).getTime()
        ),
    [shifts, nowMs]
  );

  const visibleShifts = useMemo(() => {
    if (filter === "UPCOMING") {
      return upcomingShifts;
    }
    if (filter === "PAST") {
      return pastShifts;
    }
    return shifts;
  }, [filter, upcomingShifts, pastShifts, shifts]);

  const upcomingNetHours = useMemo(
    () => upcomingShifts.reduce((acc, s) => acc + computeNetHours(s), 0),
    [upcomingShifts]
  );

  const nextShift = upcomingShifts[0] ?? null;

  return (
    <div className="space-y-5">
      {/* Top Quick-Switch & Primary Actions */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div
          role="tablist"
          aria-label="Vagtplanvisning"
          className="inline-flex w-full rounded-xl border border-stone-200 bg-white p-1 shadow-sm sm:w-auto"
        >
          <span
            role="tab"
            aria-selected={true}
            className="flex min-h-[40px] flex-1 items-center justify-center gap-1.5 rounded-lg bg-brand-800 px-3.5 py-2 text-sm font-semibold text-white sm:flex-none"
          >
            <Calendar className="h-4 w-4 shrink-0" aria-hidden={true} />
            Min vagtplan
          </span>
          <Link
            to="/teamoversigt"
            role="tab"
            aria-selected={false}
            className="flex min-h-[40px] flex-1 items-center justify-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-medium text-stone-600 transition hover:bg-stone-100 hover:text-stone-900 sm:flex-none"
          >
            <Users className="h-4 w-4 shrink-0" aria-hidden={true} />
            Vagtoversigt
          </Link>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => openSickModal()}
            disabled={isLoading || reportableShifts.length === 0}
            className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-2 rounded-xl border border-purple-300 bg-purple-50 px-4 py-2 text-sm font-semibold text-purple-950 shadow-sm transition hover:bg-purple-100 disabled:cursor-not-allowed disabled:opacity-50 sm:flex-none"
          >
            <Thermometer className="h-4 w-4 shrink-0" aria-hidden={true} />
            Meld akut sygdom
          </button>
          <button
            type="button"
            onClick={() => void openCalendarModal()}
            className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-2 rounded-xl bg-brand-800 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-900 sm:flex-none"
          >
            <CalendarPlus className="h-4 w-4 shrink-0" aria-hidden={true} />
            Synkronisér kalender
          </button>
          <button
            type="button"
            onClick={() => void loadData({ silent: true })}
            disabled={isRefreshing}
            aria-label="Opdatér vagter"
            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-1.5 rounded-xl border border-stone-200 bg-white px-3 py-2 text-sm font-medium text-stone-700 shadow-sm transition hover:bg-stone-50 disabled:opacity-60"
          >
            <RefreshCw
              className={`h-4 w-4 ${isRefreshing ? "animate-spin" : ""}`}
              aria-hidden={true}
            />
            <span className="hidden sm:inline">Opdatér</span>
          </button>
        </div>
      </div>

      {/* Pending Shift-Change Confirmations Banner (FR-012 / FR-013) */}
      {pendingConfirmations.length > 0 && (
        <section
          aria-label="Vagtændringer der afventer din accept"
          className="space-y-3"
        >
          {pendingConfirmations.map((conf) => {
            const linkedShift = shiftsById.get(conf.shift_id);
            const isOverride = conf.reason_type === "EMERGENCY_OVERRIDE";
            const isSubmitting = submittingConfId === conf.id;

            return (
              <div
                key={conf.id}
                role="alert"
                className="rounded-2xl border-2 border-amber-300 bg-amber-50/90 p-4 shadow-sm"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex items-start gap-2.5">
                    <ShieldAlert
                      className="mt-0.5 h-5 w-5 shrink-0 text-amber-800"
                      aria-hidden={true}
                    />
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-200 px-2.5 py-0.5 text-xs font-semibold text-amber-950">
                          <Hourglass className="h-3 w-3" aria-hidden={true} />
                          Afventer accept
                        </span>
                        <span className="text-xs font-semibold text-amber-900">
                          {isOverride
                            ? "Nød-override fra butikschef"
                            : "Vagtændring med under 4 ugers varsel"}
                        </span>
                      </div>

                      <h2 className="mt-1.5 text-sm font-semibold text-stone-900">
                        {linkedShift
                          ? `${linkedShift.shift_type_name_da} · ${formatDateTimeRangeDa(conf.new_starts_at, conf.new_ends_at)}`
                          : formatDateTimeRangeDa(
                              conf.new_starts_at,
                              conf.new_ends_at
                            )}
                      </h2>

                      {conf.previous_starts_at && conf.previous_ends_at && (
                        <p className="mt-1 text-xs text-stone-700">
                          Tidligere tidspunkt:{" "}
                          <span className="font-medium line-through">
                            {formatDateTimeRangeDa(
                              conf.previous_starts_at,
                              conf.previous_ends_at
                            )}
                          </span>
                        </p>
                      )}

                      <p className="mt-1 text-xs text-stone-700">
                        {isOverride
                          ? "Vagten blev tildelt via nød-override. Hvis du afviser, fjernes du automatisk fra vagten, og butikschefen får besked."
                          : "Tidspunktet blev ændret med under 4 ugers varsel. Hvis du afviser, tilbageføres vagten automatisk til det oprindelige tidspunkt."}
                      </p>
                    </div>
                  </div>
                </div>

                <div className="mt-3 space-y-2.5">
                  <label className="block">
                    <span className="sr-only">
                      Valgfri kommentar til butikschefen
                    </span>
                    <input
                      type="text"
                      value={noteByConfId[conf.id] ?? ""}
                      onChange={(e) =>
                        setNoteByConfId((prev) => ({
                          ...prev,
                          [conf.id]: e.target.value,
                        }))
                      }
                      disabled={isSubmitting}
                      placeholder="Valgfri kommentar til butikschefen…"
                      className="min-h-[44px] w-full rounded-xl border border-amber-300 bg-white px-3 py-2 text-sm text-stone-900 placeholder:text-stone-400 focus:border-brand-700 focus:outline-none"
                    />
                  </label>

                  <div className="flex flex-col gap-2 sm:flex-row">
                    <button
                      type="button"
                      disabled={isSubmitting}
                      onClick={() =>
                        void handleConfirmationDecision(conf, "ACCEPTER")
                      }
                      className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl bg-emerald-700 px-4 py-2 text-sm font-semibold text-white transition hover:bg-emerald-800 disabled:opacity-60"
                    >
                      <CheckCircle2 className="h-4 w-4" aria-hidden={true} />
                      Accepter vagt
                    </button>
                    <button
                      type="button"
                      disabled={isSubmitting}
                      onClick={() =>
                        void handleConfirmationDecision(conf, "AFVIS")
                      }
                      className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl border border-red-300 bg-white px-4 py-2 text-sm font-semibold text-red-700 transition hover:bg-red-50 disabled:opacity-60"
                    >
                      <XCircle className="h-4 w-4" aria-hidden={true} />
                      Afvis ændring
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </section>
      )}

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
            <p className="font-semibold">Kunne ikke indlæse vagtplanen</p>
            <p className="mt-0.5 text-xs text-red-800">{errorDa}</p>
          </div>
        </div>
      )}

      {/* Summary KPI Strip */}
      <section
        aria-label="Nøgletal for dine kommende vagter"
        className="grid grid-cols-2 gap-3 sm:grid-cols-3"
      >
        <div className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
          <p className="text-xs font-medium text-stone-500">Kommende vagter</p>
          <p className="mt-1 text-2xl font-bold text-brand-900">
            {isLoading ? "…" : upcomingShifts.length}
          </p>
        </div>
        <div className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
          <p className="text-xs font-medium text-stone-500">
            Planlagte nettotimer
          </p>
          <p className="mt-1 text-2xl font-bold text-brand-900">
            {isLoading ? "…" : formatHoursDa(upcomingNetHours)}
          </p>
        </div>
        <div className="col-span-2 rounded-2xl border border-stone-200 bg-white p-4 shadow-sm sm:col-span-1">
          <p className="text-xs font-medium text-stone-500">Næste vagt</p>
          {isLoading ? (
            <p className="mt-1 text-sm font-semibold text-stone-500">
              Indlæser…
            </p>
          ) : nextShift ? (
            <div className="mt-1">
              <p className="truncate text-sm font-semibold text-stone-900">
                {nextShift.local_date === todayIso
                  ? "I dag"
                  : nextShift.local_date === tomorrowIso
                    ? "I morgen"
                    : formatLongDateDa(nextShift.local_date)}
              </p>
              <p className="text-xs text-stone-600">
                {formatShiftTimeDa(nextShift.starts_at)}–
                {formatShiftTimeDa(nextShift.ends_at)} ·{" "}
                {nextShift.shift_type_name_da}
              </p>
            </div>
          ) : (
            <p className="mt-1 text-sm font-medium text-stone-500">
              Ingen kommende vagt
            </p>
          )}
        </div>
      </section>

      {/* Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="inline-flex rounded-xl border border-stone-200 bg-white p-1 shadow-sm">
          {(
            [
              {
                key: "UPCOMING",
                label: `Kommende (${upcomingShifts.length})`,
              },
              { key: "ALL", label: `Alle (${shifts.length})` },
              { key: "PAST", label: `Tidligere (${pastShifts.length})` },
            ] as const
          ).map((tab) => (
            <button
              key={tab.key}
              type="button"
              onClick={() => setFilter(tab.key)}
              className={[
                "min-h-[40px] rounded-lg px-3 py-1.5 text-xs font-semibold transition sm:text-sm",
                filter === tab.key
                  ? "bg-brand-800 text-white shadow-sm"
                  : "text-stone-600 hover:bg-stone-100 hover:text-stone-900",
              ].join(" ")}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* Shift Cards List */}
      {isLoading ? (
        <div className="space-y-3" aria-busy="true">
          {[1, 2, 3].map((idx) => (
            <div
              key={idx}
              className="h-36 animate-pulse rounded-2xl border border-stone-200 bg-white p-4"
            />
          ))}
        </div>
      ) : visibleShifts.length === 0 ? (
        <section className="rounded-2xl border border-dashed border-stone-300 bg-white p-8 text-center shadow-sm">
          <CalendarCheck2
            className="mx-auto h-10 w-10 text-stone-400"
            aria-hidden={true}
          />
          <h2 className="mt-3 text-base font-semibold text-stone-900">
            {shifts.length === 0
              ? "Ingen udgivet vagtplan for denne periode endnu"
              : filter === "UPCOMING"
                ? "Du har ingen kommende udgivne vagter"
                : filter === "PAST"
                  ? "Ingen tidligere udgivne vagter"
                  : "Ingen udgivet vagtplan for denne periode endnu"}
          </h2>
          <p className="mx-auto mt-1 max-w-md text-sm text-stone-600">
            {filter === "UPCOMING"
              ? "Dine vagter vises automatisk her, så snart butikschefen udgiver en vagtplan. Vagtplankladder er ikke synlige før udgivelse."
              : "Når butikschefen udgiver vagtplanen, fremgår alle dine vagter og kolleger her."}
          </p>
          {filter === "UPCOMING" && pastShifts.length > 0 && (
            <button
              type="button"
              onClick={() => setFilter("ALL")}
              className="mt-4 inline-flex min-h-[44px] items-center justify-center rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-semibold text-stone-800 hover:bg-stone-50"
            >
              Vis alle {shifts.length} udgivne vagter
            </button>
          )}
        </section>
      ) : (
        <ul className="space-y-2.5" aria-label="Mine udgivne vagter">
          {visibleShifts.map((shift) => {
            const isToday = shift.local_date === todayIso;
            const isTomorrow = shift.local_date === tomorrowIso;
            const activeSick = activeSickReportByShiftId.get(shift.id);
            const isPendingSick = activeSick?.status === "AFVENTER_CHEF";
            const canClockToday =
              isToday && !shift.is_sick_reported && !isPendingSick;
            const linkedEntry = timeEntryByShiftId.get(shift.id) ?? null;
            const isOpenOnThisShift =
              linkedEntry !== null && linkedEntry.clock_out_at === null;
            const isFinishedToday =
              linkedEntry !== null && linkedEntry.clock_out_at !== null;
            const isBusyClocking = clockActionShiftId === shift.id;

            return (
              <li
                key={shift.id}
                style={{ borderLeftColor: shift.color_hex }}
                className={[
                  "flex items-stretch overflow-hidden rounded-2xl border border-stone-200 border-l-4 bg-white shadow-sm transition",
                  shift.is_sick_reported ? "bg-purple-50/50" : "",
                ].join(" ")}
              >
                {/* Left area: elongated clickable shift summary -> opens shift inside Vagtoversigt */}
                <div className="flex min-w-0 flex-1 flex-col justify-between gap-2 p-3 sm:flex-row sm:items-center sm:gap-3 sm:px-4 sm:py-3">
                  <Link
                    to={`/teamoversigt?date=${shift.local_date}&shiftId=${shift.id}`}
                    className="group min-w-0 flex-1 rounded-xl focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-700"
                  >
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-sm font-semibold text-stone-950 group-hover:text-brand-900">
                        {formatLongDateDa(shift.local_date)}
                      </span>
                      {isToday && (
                        <span className="rounded-full bg-brand-100 px-2 py-0.5 text-[11px] font-semibold text-brand-900">
                          I dag
                        </span>
                      )}
                      {isTomorrow && (
                        <span className="rounded-full bg-stone-100 px-2 py-0.5 text-[11px] font-semibold text-stone-700">
                          I morgen
                        </span>
                      )}
                      {shift.pending_confirmation_id && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-950">
                          <Hourglass className="h-3 w-3" aria-hidden={true} />
                          Afventer accept
                        </span>
                      )}
                      {isPendingSick && !shift.is_sick_reported && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-950">
                          <Thermometer className="h-3 w-3" aria-hidden={true} />
                          Sygemelding afventer
                        </span>
                      )}
                      {shift.is_sick_reported && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-purple-300 bg-purple-100 px-2 py-0.5 text-[11px] font-semibold text-purple-900">
                          <AlertTriangle className="h-3 w-3" aria-hidden={true} />
                          Sygemeldt
                        </span>
                      )}
                    </div>

                    <div className="mt-1.5 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs tabular-nums text-stone-700">
                      <span className="inline-flex items-center gap-1 text-sm font-semibold text-stone-900">
                        <Clock
                          className="h-3.5 w-3.5 text-brand-700"
                          aria-hidden={true}
                        />
                        {formatShiftTimeDa(shift.starts_at)}–
                        {formatShiftTimeDa(shift.ends_at)}
                      </span>

                      <span
                        style={
                          {
                            backgroundColor: `${shift.color_hex}1A`,
                            color: shift.color_hex,
                            "--shift-color": shift.color_hex,
                          } as CSSProperties
                        }
                        className="shift-type-badge inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold"
                      >
                        <ShiftTypeIcon code={shift.shift_type_code} />
                        {shift.shift_type_name_da}
                      </span>

                      <span className="inline-flex items-center gap-1 text-stone-600">
                        <Coffee
                          className="h-3 w-3 text-stone-500"
                          aria-hidden={true}
                        />
                        {shift.break_minutes > 0
                          ? `${shift.break_minutes} min.`
                          : "Ingen pause"}
                      </span>

                      <span className="inline-flex items-center gap-0.5 text-[11px] font-medium text-brand-800 group-hover:underline">
                        Detaljer
                        <ChevronRight className="h-3 w-3" aria-hidden={true} />
                      </span>
                    </div>
                  </Link>

                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setChecklistModalShift(shift)}
                      aria-label={`Tjekliste for ${formatLongDateDa(shift.local_date)}`}
                      className="btn-tactile inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50/80 px-3 py-1.5 text-xs font-semibold text-emerald-950 transition hover:bg-emerald-100"
                    >
                      <ClipboardCheck
                        className="h-3.5 w-3.5 shrink-0"
                        aria-hidden={true}
                      />
                      Tjekliste
                    </button>
                  </div>
                </div>

                {/* Right stub: Today-only inline Clock In / Clock Out / Finished status (T177) */}
                {canClockToday && (
                  <div className="flex w-[108px] shrink-0 sm:w-[136px]">
                    {isOpenOnThisShift && linkedEntry ? (
                      <button
                        type="button"
                        disabled={isBusyClocking}
                        onClick={() =>
                          void handleClockOutForShift(shift, linkedEntry)
                        }
                        className="btn-tactile flex h-full min-h-[44px] w-full flex-col items-center justify-center gap-1 border-l border-brand-700 bg-brand-800 px-2.5 py-2 text-center text-xs font-bold text-white transition hover:bg-brand-900 disabled:opacity-60"
                      >
                        <LogOut className="h-4 w-4 shrink-0" aria-hidden={true} />
                        <span>
                          {isBusyClocking ? "Stempler…" : "Stempel ud"}
                        </span>
                        <span className="text-[10px] font-medium tabular-nums text-brand-100">
                          Ind kl. {formatShiftTimeDa(linkedEntry.clock_in_at)}
                        </span>
                      </button>
                    ) : isFinishedToday && linkedEntry ? (
                      <div
                        aria-label={`Stemplet ud kl. ${formatShiftTimeDa(linkedEntry.clock_out_at ?? "")}`}
                        className="flex h-full w-full flex-col items-center justify-center gap-0.5 border-l border-emerald-200 bg-emerald-50 px-2.5 py-2 text-center text-emerald-950"
                      >
                        <CheckCircle2
                          className="h-4 w-4 shrink-0 text-emerald-700"
                          aria-hidden={true}
                        />
                        <span className="text-[11px] font-bold leading-tight">
                          Stemplet ud
                        </span>
                        <span className="text-[11px] font-semibold tabular-nums">
                          {formatShiftTimeDa(linkedEntry.clock_out_at ?? "")}
                        </span>
                        <span className="text-[10px] font-medium text-emerald-800">
                          {linkedEntry.status === "GODKENDT"
                            ? "Godkendt"
                            : "Afventer"}
                        </span>
                      </div>
                    ) : activeOpenEntry ? (
                      <Link
                        to="/timer"
                        className="flex h-full min-h-[44px] w-full flex-col items-center justify-center gap-1 border-l border-amber-200 bg-amber-50 px-2 py-2 text-center text-[11px] font-semibold text-amber-950 hover:bg-amber-100"
                      >
                        <Clock className="h-4 w-4 shrink-0" aria-hidden={true} />
                        <span>Aktiv vagt i Timer</span>
                      </Link>
                    ) : (
                      <button
                        type="button"
                        disabled={isBusyClocking}
                        onClick={() => void handleClockInForShift(shift)}
                        className="btn-tactile flex h-full min-h-[44px] w-full flex-col items-center justify-center gap-1 border-l border-brand-200 bg-brand-50 px-2.5 py-2 text-center text-xs font-bold text-brand-950 transition hover:bg-brand-100 disabled:opacity-60"
                      >
                        <LogIn className="h-4 w-4 shrink-0" aria-hidden={true} />
                        <span>
                          {isBusyClocking ? "Stempler…" : "Stempel ind"}
                        </span>
                      </button>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {/* Compact Shift Checklist & Handover Dialog (T177) */}
      <dialog
        ref={checklistDialogRef}
        aria-labelledby="frontpage-checklist-title"
        onClose={() => setChecklistModalShift(null)}
        onPointerDown={(e) => {
          const dialog = checklistDialogRef.current;
          if (!dialog) return;
          const r = dialog.getBoundingClientRect();
          checklistPointerDownOutsideRef.current =
            e.clientX < r.left ||
            e.clientX > r.right ||
            e.clientY < r.top ||
            e.clientY > r.bottom;
        }}
        onPointerUp={(e) => {
          const dialog = checklistDialogRef.current;
          if (!dialog || !checklistPointerDownOutsideRef.current) return;
          const r = dialog.getBoundingClientRect();
          const outside =
            e.clientX < r.left ||
            e.clientX > r.right ||
            e.clientY < r.top ||
            e.clientY > r.bottom;
          checklistPointerDownOutsideRef.current = false;
          if (outside) {
            setChecklistModalShift(null);
          }
        }}
        className="origin-modal m-auto max-h-[90vh] w-[calc(100%-1.5rem)] max-w-lg overflow-y-auto rounded-3xl border border-stone-200 bg-white p-5 text-stone-900 shadow-2xl sm:p-6"
      >
        {checklistModalShift && (
          <div className="space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2
                  id="frontpage-checklist-title"
                  className="text-lg font-semibold text-brand-900"
                >
                  Tjekliste &amp; overlevering
                </h2>
                <p className="mt-0.5 text-xs text-stone-600 tabular-nums">
                  {formatLongDateDa(checklistModalShift.local_date)} ·{" "}
                  {formatShiftTimeDa(checklistModalShift.starts_at)}–
                  {formatShiftTimeDa(checklistModalShift.ends_at)} (
                  {checklistModalShift.shift_type_name_da})
                </p>
              </div>
              <button
                type="button"
                autoFocus
                onClick={() => setChecklistModalShift(null)}
                aria-label="Luk tjekliste"
                className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100"
              >
                <X className="h-5 w-5" aria-hidden={true} />
              </button>
            </div>

            <ShiftChecklistHandoverPanel shift={checklistModalShift} />
          </div>
        )}
      </dialog>

      {/* Calendar Sync Modal (FR-015) */}
      {calendarModalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="calendar-sync-title"
          className="fixed inset-0 z-50 flex items-end justify-center p-0 sm:items-center sm:p-4"
        >
          <div
            className="fixed inset-0 bg-stone-950/50"
            onClick={() => {
              setCalendarModalOpen(false);
              setConfirmRotate(false);
            }}
          />

          <div className="relative z-10 max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-t-3xl bg-white p-5 shadow-2xl sm:rounded-3xl sm:p-6">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2
                  id="calendar-sync-title"
                  className="text-lg font-semibold text-brand-900"
                >
                  Synkronisér med privat kalender
                </h2>
                <p className="mt-0.5 text-xs text-stone-600">
                  Abonnér på dine vagter i Apple Kalender eller Google Kalender.
                  Nye, ændrede og byttede vagter opdateres automatisk.
                </p>
              </div>
              <button
                type="button"
                onClick={() => {
                  setCalendarModalOpen(false);
                  setConfirmRotate(false);
                }}
                aria-label="Luk kalendersynkronisering"
                className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100"
              >
                <X className="h-5 w-5" aria-hidden={true} />
              </button>
            </div>

            {calendarLoading ? (
              <div className="py-10 text-center text-sm text-stone-500">
                Henter dit personlige kalenderlink…
              </div>
            ) : calendarErrorDa ? (
              <div
                role="alert"
                className="mt-4 rounded-xl border border-red-200 bg-red-50 p-3.5 text-xs text-red-900"
              >
                {calendarErrorDa}
              </div>
            ) : calendarData ? (
              <div className="mt-4 space-y-4">
                <div>
                  <label
                    htmlFor="ics-subscription-url"
                    className="block text-xs font-semibold text-stone-700"
                  >
                    Dit private abonnementslink (.ics)
                  </label>
                  <div className="mt-1.5 flex flex-col gap-2 sm:flex-row">
                    <input
                      ref={urlInputRef}
                      id="ics-subscription-url"
                      type="text"
                      readOnly
                      value={calendarData.subscription_url}
                      onFocus={(e) => e.currentTarget.select()}
                      className="min-h-[44px] flex-1 rounded-xl border border-stone-300 bg-stone-50 px-3 py-2 font-mono text-xs text-stone-800"
                    />
                    <button
                      type="button"
                      onClick={() => void handleCopySubscriptionUrl()}
                      className="inline-flex min-h-[44px] shrink-0 items-center justify-center gap-1.5 rounded-xl bg-brand-800 px-4 py-2 text-sm font-semibold text-white transition hover:bg-brand-900"
                    >
                      {copiedLink ? (
                        <>
                          <Check className="h-4 w-4" aria-hidden={true} />
                          Kopieret
                        </>
                      ) : (
                        <>
                          <Copy className="h-4 w-4" aria-hidden={true} />
                          Kopiér link
                        </>
                      )}
                    </button>
                  </div>
                </div>

                {/* Direct .ics Download */}
                <a
                  href={`/api/v1/calendar/${calendarData.calendar_token}.ics`}
                  download="bodyshift-vagter.ics"
                  className="inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-semibold text-stone-800 transition hover:bg-stone-50"
                >
                  <Download className="h-4 w-4" aria-hidden={true} />
                  Download .ics-fil nu
                </a>

                {/* Setup Instructions */}
                <div className="space-y-2 rounded-2xl border border-stone-200 bg-stone-50 p-3.5 text-xs text-stone-700">
                  <p className="font-semibold text-stone-900">
                    Sådan tilføjer du abonnementet:
                  </p>
                  <ul className="list-disc space-y-1 pl-4">
                    <li>
                      <strong>Apple Kalender (iPhone):</strong> Indstillinger →
                      Kalender → Konti → Tilføj konto → Anden → Tilføj
                      abonnementskalender → indsæt linket.
                    </li>
                    <li>
                      <strong>Google Kalender:</strong> Åbn Google Kalender i
                      browseren → Andre kalendere (+) → Fra webadresse → indsæt
                      linket.
                    </li>
                  </ul>
                  <p className="text-[11px] text-stone-500">
                    Bemærk: Opdateringsfrekvensen i Apple/Google Kalender styres
                    af din kalenderudbyder. Linket indeholder ingen telefonnumre
                    eller løndata.
                  </p>
                </div>

                {/* Rotate / Revoke Link */}
                <div className="rounded-2xl border border-amber-200 bg-amber-50/70 p-3.5">
                  <div className="flex items-start gap-2">
                    <ShieldAlert
                      className="mt-0.5 h-4 w-4 shrink-0 text-amber-800"
                      aria-hidden={true}
                    />
                    <div className="min-w-0 flex-1">
                      <p className="text-xs font-semibold text-amber-950">
                        Mistanke om delt link?
                      </p>
                      <p className="mt-0.5 text-xs text-amber-900">
                        Du kan når som helst generere et nyt hemmeligt link. Det
                        gamle link bliver spærret med det samme.
                      </p>

                      {!confirmRotate ? (
                        <button
                          type="button"
                          onClick={() => setConfirmRotate(true)}
                          className="mt-2.5 inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-amber-400 bg-white px-3.5 py-2 text-xs font-semibold text-amber-950 transition hover:bg-amber-100"
                        >
                          <RotateCw
                            className="h-3.5 w-3.5"
                            aria-hidden={true}
                          />
                          Generér nyt kalenderlink
                        </button>
                      ) : (
                        <div className="mt-2.5 flex flex-wrap items-center gap-2">
                          <button
                            type="button"
                            disabled={isRotating}
                            onClick={() => void handleRotateToken()}
                            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl bg-red-700 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-red-800 disabled:opacity-60"
                          >
                            <RotateCw
                              className={`h-3.5 w-3.5 ${isRotating ? "animate-spin" : ""}`}
                              aria-hidden={true}
                            />
                            Bekræft nyt link
                          </button>
                          <button
                            type="button"
                            disabled={isRotating}
                            onClick={() => setConfirmRotate(false)}
                            className="inline-flex min-h-[44px] items-center rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-50"
                          >
                            Annuller
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              </div>
            ) : null}
          </div>
        </div>
      )}

      {/* Acute Sickness Reporting & Mandatory Confirmation Modal (US-12, FR-022) */}
      {sickModalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="sick-report-modal-title"
          className="fixed inset-0 z-50 flex items-end justify-center p-0 sm:items-center sm:p-4"
        >
          <div
            className="fixed inset-0 bg-stone-950/50"
            onClick={() => {
              if (!sickSubmitting) {
                setSickModalOpen(false);
                setSickModalStep("SELECT");
                setSickErrorDa(null);
              }
            }}
          />

          <div className="relative z-10 max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-t-3xl bg-white p-5 shadow-2xl sm:rounded-3xl sm:p-6">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-start gap-2.5">
                <div className="mt-0.5 inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-purple-100 text-purple-900">
                  <Thermometer className="h-5 w-5" aria-hidden={true} />
                </div>
                <div>
                  <h2
                    id="sick-report-modal-title"
                    className="text-lg font-semibold text-stone-900"
                  >
                    {sickModalStep === "SELECT"
                      ? "Meld akut sygdom"
                      : "Bekræft sygemelding"}
                  </h2>
                  <p className="mt-0.5 text-xs text-stone-600">
                    {sickModalStep === "SELECT"
                      ? "Vælg én eller flere kommende/igangværende vagter og tilføj evt. en kort privat besked til butikschefen."
                      : "Gennemgå de valgte vagter, før sygemeldingen sendes til butikschefen."}
                  </p>
                </div>
              </div>
              <button
                type="button"
                disabled={sickSubmitting}
                onClick={() => {
                  setSickModalOpen(false);
                  setSickModalStep("SELECT");
                  setSickErrorDa(null);
                }}
                aria-label="Luk sygemelding"
                className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100"
              >
                <X className="h-5 w-5" aria-hidden={true} />
              </button>
            </div>

            {sickErrorDa && (
              <div
                role="alert"
                className="mt-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-3.5 text-xs text-red-900"
              >
                <AlertTriangle
                  className="mt-0.5 h-4 w-4 shrink-0 text-red-700"
                  aria-hidden={true}
                />
                <span>{sickErrorDa}</span>
              </div>
            )}

            {sickModalStep === "SELECT" ? (
              <div className="mt-4 space-y-4">
                <div>
                  <p className="text-xs font-semibold text-stone-700">
                    Vælg vagt(er) (du kan markere flere ved flerdages sygdom)
                  </p>
                  {reportableShifts.length === 0 ? (
                    <p className="mt-2 rounded-xl border border-dashed border-stone-300 bg-stone-50 p-4 text-center text-xs text-stone-600">
                      Du har ingen kommende eller igangværende vagter, der kan
                      sygemeldes.
                    </p>
                  ) : (
                    <div className="mt-2 max-h-60 space-y-2 overflow-y-auto pr-1">
                      {reportableShifts.map((shift) => {
                        const checked = selectedSickShiftIds.includes(shift.id);
                        return (
                          <label
                            key={shift.id}
                            className={[
                              "flex min-h-[52px] cursor-pointer items-center gap-3 rounded-xl border p-3 transition",
                              checked
                                ? "border-purple-500 bg-purple-50/70 ring-1 ring-purple-300"
                                : "border-stone-200 bg-white hover:bg-stone-50",
                            ].join(" ")}
                          >
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() =>
                                toggleSickShiftSelection(shift.id)
                              }
                              className="h-5 w-5 shrink-0 rounded border-stone-300 text-purple-700 focus:ring-purple-500"
                            />
                            <div className="min-w-0 flex-1">
                              <p className="truncate text-sm font-semibold text-stone-900">
                                {formatLongDateDa(shift.local_date)}
                              </p>
                              <p className="text-xs text-stone-600">
                                {formatShiftTimeDa(shift.starts_at)}–
                                {formatShiftTimeDa(shift.ends_at)} ·{" "}
                                {shift.shift_type_name_da}
                              </p>
                            </div>
                          </label>
                        );
                      })}
                    </div>
                  )}
                </div>

                <div>
                  <label
                    htmlFor="sick-report-note"
                    className="block text-xs font-semibold text-stone-700"
                  >
                    Valgfri kort bemærkning til butikschefen
                  </label>
                  <textarea
                    id="sick-report-note"
                    rows={3}
                    maxLength={500}
                    value={sickNote}
                    onChange={(e) => setSickNote(e.target.value)}
                    placeholder="Fx Feber – forventer at være tilbage torsdag."
                    className="mt-1.5 w-full rounded-xl border border-stone-300 bg-white px-3 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  />
                  <p className="mt-1 flex items-center gap-1 text-[11px] text-stone-500">
                    <Lock className="h-3 w-3 shrink-0" aria-hidden={true} />
                    Privat helbredsnotat: kun synligt for dig og butikschefen
                    (aldrig for kolleger).
                  </p>
                </div>

                <div className="flex flex-col-reverse gap-2 pt-2 sm:flex-row sm:justify-end">
                  <button
                    type="button"
                    onClick={() => {
                      setSickModalOpen(false);
                      setSickErrorDa(null);
                    }}
                    className="inline-flex min-h-[44px] items-center justify-center rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-semibold text-stone-700 hover:bg-stone-50"
                  >
                    Annuller
                  </button>
                  <button
                    type="button"
                    disabled={selectedSickShiftIds.length === 0}
                    onClick={() => {
                      setSickErrorDa(null);
                      setSickModalStep("CONFIRM");
                    }}
                    className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl bg-purple-800 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-purple-900 disabled:opacity-50"
                  >
                    Fortsæt til bekræftelse ({selectedSickShiftIds.length})
                  </button>
                </div>
              </div>
            ) : (
              <div className="mt-4 space-y-4">
                <div className="rounded-2xl border border-purple-200 bg-purple-50/70 p-4">
                  <p className="text-sm font-semibold text-purple-950">
                    {selectedSickShifts.length === 1
                      ? "Er du sikker på, at du vil sygemelde dig denne vagt?"
                      : `Er du sikker på, at du vil sygemelde dig disse ${selectedSickShifts.length} vagter?`}
                  </p>
                  <ul className="mt-2.5 space-y-1.5">
                    {selectedSickShifts.map((shift) => (
                      <li
                        key={shift.id}
                        className="rounded-xl border border-purple-200 bg-white px-3 py-2 text-xs text-stone-800"
                      >
                        <span className="font-semibold text-stone-950">
                          {formatLongDateDa(shift.local_date)}
                        </span>{" "}
                        · {formatShiftTimeDa(shift.starts_at)}–
                        {formatShiftTimeDa(shift.ends_at)} (
                        {shift.shift_type_name_da})
                      </li>
                    ))}
                  </ul>
                  {sickNote.trim() && (
                    <p className="mt-2.5 text-xs text-purple-950">
                      <span className="font-semibold">Din bemærkning: </span>
                      {sickNote.trim()}
                    </p>
                  )}
                  <p className="mt-2.5 text-xs text-purple-900">
                    Sygemeldingen sendes straks til butikschefen med status{" "}
                    <strong>Afventer chefens godkendelse</strong>.
                  </p>
                </div>

                <div className="flex flex-col-reverse gap-2 pt-1 sm:flex-row sm:justify-between">
                  <button
                    type="button"
                    disabled={sickSubmitting}
                    onClick={() => setSickModalStep("SELECT")}
                    className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-semibold text-stone-700 hover:bg-stone-50 disabled:opacity-60"
                  >
                    <ArrowLeft className="h-4 w-4" aria-hidden={true} />
                    Tilbage
                  </button>
                  <button
                    type="button"
                    disabled={sickSubmitting}
                    onClick={() => void handleConfirmSickSubmit()}
                    className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl bg-purple-800 px-5 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-purple-900 disabled:opacity-60"
                  >
                    <Thermometer className="h-4 w-4" aria-hidden={true} />
                    {sickSubmitting ? "Sender…" : "Bekræft sygemelding"}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
