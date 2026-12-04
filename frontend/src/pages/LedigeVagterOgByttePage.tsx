/**
 * Mobile-first "Ledige vagter & Vagtbytte" page (T071, US-10; T075, US-11).
 *
 * Implements FR-018, FR-019, FR-020, FR-021:
 * - Manager Queue (*Godkendelser*, `BUTIKSCHEF` only): colleague-agreed swaps & open-shift
 *   claims (`AFVENTER_CHEF`) with live Danish compliance check badges, one-click *Godkend* /
 *   *Afvis* buttons, and `ComplianceWarningModal` emergency override fallback.
 * - Tab 1 (*Ledige vagter*): open shifts (`LEDIG_VAGT` & `LEDIG_GRUNDET_SYGDOM`) with
 *   pre-validated caller eligibility; eligible cards offer 1-click claim (`AFVENTER_CHEF`),
 *   ineligible cards are disabled with exact Danish labour-law/competency reasons.
 * - Tab 2 (*Nyt bytte / Overdrag*): post own upcoming published shift to *Ledige vagter*,
 *   initiate a pre-validated direct handover (`DIRECT_HANDOVER`), or initiate a dual-validated
 *   1-to-1 mutual swap (`DIRECT_SWAP_1_TO_1`) using smart colleague suggestions.
 * - Tab 3 (*Mine anmodninger*): live status tracker (*Afventer kollega* -> *Afventer chefens
 *   godkendelse* -> *Godkendt / Afvist / Udløbet / Annulleret*) with colleague *Accepter* /
 *   *Afvis* and requester *Annuller* actions.
 * - Real-time auto-refresh via `/ws` (`swap.updated`, `shift.updated`, `schedule.published`).
 */

import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type CSSProperties,
  type FormEvent,
} from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeftRight,
  Ban,
  CalendarClock,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  Coffee,
  Hand,
  Hourglass,
  KeyRound,
  Megaphone,
  MessageSquare,
  RefreshCw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sprout,
  Thermometer,
  UserCheck,
  Users,
  XCircle,
} from "lucide-react";
import {
  ApiError,
  cancelSwapRequest,
  createSwapRequest,
  decideSwapAsManager,
  fetchColleagues,
  fetchEligibleColleagues,
  fetchMyShifts,
  fetchOpenShifts,
  fetchScheduleDetail,
  fetchSchedules,
  fetchSickReports,
  fetchSwapRequests,
  postShiftOpen,
  releaseSickShift,
  respondToSwapAsColleague,
} from "../api/client";
import type {
  ColleagueDecision,
  Competency,
  ComplianceWarning,
  EligibleColleagueRead,
  EmployeeColleagueSummary,
  OpenShiftRead,
  OverrideInput,
  ShiftRead,
  SickReportRead,
  SwapManagerDecision,
  SwapRequestRead,
  SwapRequestStatus,
  SwapRequestType,
} from "../api/types";
import { ComplianceWarningModal } from "../components/ComplianceWarningModal";
import { formatShiftTimeDa } from "../components/ShiftCard";
import { useAuth } from "../context/AuthContext";
import { useNotifications } from "../context/NotificationContext";

type SwapTab = "APPROVALS" | "OPEN" | "NEW" | "REQUESTS";
type NewMode = "HANDOVER" | "SWAP_1_TO_1" | "POST_OPEN";

function formatDanishDate(localDate: string): string {
  try {
    const [y, m, d] = localDate.split("-").map(Number);
    const formatted = new Intl.DateTimeFormat("da-DK", {
      weekday: "short",
      day: "numeric",
      month: "short",
    }).format(new Date(y, m - 1, d));
    return formatted.charAt(0).toUpperCase() + formatted.slice(1);
  } catch {
    return localDate;
  }
}

function formatDanishDateTime(iso: string): string {
  try {
    return new Intl.DateTimeFormat("da-DK", {
      timeZone: "Europe/Copenhagen",
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(iso));
  } catch {
    return "";
  }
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

function requestTypeLabelDa(type: SwapRequestType): string {
  switch (type) {
    case "DIRECT_SWAP_1_TO_1":
      return "1-til-1-vagtbytte";
    case "DIRECT_HANDOVER":
      return "Direkte overdragelse";
    case "OPEN_SHIFT_CLAIM":
      return "Overtagelse af ledig vagt";
    case "SICK_SHIFT_CLAIM":
      return "Dækning af sygevagt";
  }
}

function swapStatusPresentation(status: SwapRequestStatus): {
  labelDa: string;
  badgeClass: string;
  Icon: typeof Clock;
} {
  switch (status) {
    case "AFVENTER_KOLLEGA":
      return {
        labelDa: "Afventer kollega",
        badgeClass: "border-amber-300 bg-amber-50 text-amber-950",
        Icon: Hourglass,
      };
    case "AFVENTER_CHEF":
      return {
        labelDa: "Afventer chefens godkendelse",
        badgeClass: "border-sky-300 bg-sky-50 text-sky-950",
        Icon: Clock,
      };
    case "GODKENDT":
      return {
        labelDa: "Godkendt",
        badgeClass: "border-emerald-300 bg-emerald-50 text-emerald-900",
        Icon: CheckCircle2,
      };
    case "AFVIST_KOLLEGA":
      return {
        labelDa: "Afvist af kollega",
        badgeClass: "border-red-300 bg-red-50 text-red-900",
        Icon: XCircle,
      };
    case "AFVIST_CHEF":
      return {
        labelDa: "Afvist af butikschef",
        badgeClass: "border-red-300 bg-red-50 text-red-900",
        Icon: XCircle,
      };
    case "UDLOEBET":
      return {
        labelDa: "Udløbet",
        badgeClass: "border-stone-300 bg-stone-100 text-stone-700",
        Icon: CalendarClock,
      };
    case "ANNULLERET":
      return {
        labelDa: "Annulleret",
        badgeClass: "border-stone-300 bg-stone-100 text-stone-700",
        Icon: Ban,
      };
  }
}

export function LedigeVagterOgByttePage() {
  const { user, isManager } = useAuth();
  const { pushToast, subscribeWsEvent } = useNotifications();
  const [searchParams] = useSearchParams();
  const requestedTab = searchParams.get("tab");
  const requestedShiftId = searchParams.get("shiftId");

  const [activeTab, setActiveTab] = useState<SwapTab>(() => {
    if (
      requestedTab === "OPEN" ||
      requestedTab === "NEW" ||
      requestedTab === "REQUESTS" ||
      (isManager && requestedTab === "APPROVALS")
    ) {
      return requestedTab;
    }
    return isManager ? "APPROVALS" : "NEW";
  });
  const [openShifts, setOpenShifts] = useState<OpenShiftRead[]>([]);
  const [myShifts, setMyShifts] = useState<ShiftRead[]>([]);
  const [allPublishedShifts, setAllPublishedShifts] = useState<ShiftRead[]>([]);
  const [colleagues, setColleagues] = useState<EmployeeColleagueSummary[]>([]);
  const [swapRequests, setSwapRequests] = useState<SwapRequestRead[]>([]);
  const [sickReports, setSickReports] = useState<SickReportRead[]>([]);
  const [releasingSickId, setReleasingSickId] = useState<string | null>(null);

  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [errorDa, setErrorDa] = useState<string | null>(null);

  // Action busy states
  const [claimingShiftId, setClaimingShiftId] = useState<string | null>(null);
  const [actingSwapId, setActingSwapId] = useState<string | null>(null);

  // Manager emergency-override modal state (US-11)
  const [overrideModal, setOverrideModal] = useState<{
    swapId: string;
    warnings: ComplianceWarning[];
    errorDa: string | null;
    submitting: boolean;
  } | null>(null);

  // "Nyt bytte / Overdrag" form state
  const [newMode, setNewMode] = useState<NewMode>("HANDOVER");
  const [selectedSourceShiftId, setSelectedSourceShiftId] = useState<string>("");
  const [selectedTargetEmployeeId, setSelectedTargetEmployeeId] =
    useState<string>("");
  const [selectedCounterShiftId, setSelectedCounterShiftId] =
    useState<string>("");
  const [swapNote, setSwapNote] = useState("");
  const [eligibleColleagues, setEligibleColleagues] = useState<
    EligibleColleagueRead[]
  >([]);
  const [loadingEligible, setLoadingEligible] = useState(false);
  const [eligibleErrorDa, setEligibleErrorDa] = useState<string | null>(null);
  const [isSubmittingNew, setIsSubmittingNew] = useState(false);

  const loadAll = useCallback(async (opts?: { silent?: boolean }) => {
    if (opts?.silent) {
      setIsRefreshing(true);
    } else {
      setIsLoading(true);
    }
    setErrorDa(null);

    try {
      const [openData, mineData, reqData, colData, schedList, sickData] =
        await Promise.all([
          fetchOpenShifts(),
          fetchMyShifts(),
          fetchSwapRequests(),
          fetchColleagues(),
          fetchSchedules(),
          isManager ? fetchSickReports() : Promise.resolve([]),
        ]);

      setOpenShifts(openData);
      setMyShifts(mineData);
      setSwapRequests(reqData);
      setColleagues(colData);
      setSickReports(sickData);

      // Load published schedules' shifts for human-readable swap cards & 1-to-1 counter shift selection
      const publishedSchedules = schedList.filter((s) => s.status === "UDGIVET");
      const details = await Promise.all(
        publishedSchedules.slice(0, 4).map((s) => fetchScheduleDetail(s.id))
      );
      const mergedShifts = new Map<string, ShiftRead>();
      for (const detail of details) {
        for (const shift of detail.shifts) {
          mergedShifts.set(shift.id, shift);
        }
      }
      for (const shift of mineData) {
        mergedShifts.set(shift.id, shift);
      }
      for (const item of openData) {
        mergedShifts.set(item.shift.id, item.shift);
      }
      setAllPublishedShifts(
        Array.from(mergedShifts.values()).sort(
          (a, b) =>
            new Date(a.starts_at).getTime() - new Date(b.starts_at).getTime()
        )
      );
    } catch (err) {
      setErrorDa(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke indlæse ledige vagter og vagtbytter."
      );
    } finally {
      setIsLoading(false);
      setIsRefreshing(false);
    }
  }, [isManager]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  // Real-time refresh on swap/shift/schedule WebSocket events
  useEffect(() => {
    return subscribeWsEvent((envelope) => {
      if (
        envelope.event === "swap.updated" ||
        envelope.event === "shift.updated" ||
        envelope.event === "schedule.published" ||
        envelope.event === "notification.created"
      ) {
        void loadAll({ silent: true });
      }
    });
  }, [subscribeWsEvent, loadAll]);

  const nowMs = Date.now();

  const publishedShiftLookup = useMemo(
    () => new Map(allPublishedShifts.map((s) => [s.id, s])),
    [allPublishedShifts]
  );

  const pendingSickReports = useMemo(
    () =>
      isManager
        ? sickReports.filter((r) => r.status === "AFVENTER_CHEF")
        : [],
    [isManager, sickReports]
  );

  const releasableSickReports = useMemo(() => {
    if (!isManager) {
      return [];
    }
    return sickReports.filter((r) => {
      if (r.status !== "GODKENDT" || r.released_as_open_at !== null) {
        return false;
      }
      const shift = publishedShiftLookup.get(r.shift_id);
      if (!shift) {
        return true;
      }
      return (
        shift.is_sick_reported &&
        shift.open_status === "NONE" &&
        new Date(shift.ends_at).getTime() > nowMs
      );
    });
  }, [isManager, sickReports, publishedShiftLookup, nowMs]);

  const handleReleaseSickShift = async (report: SickReportRead) => {
    setReleasingSickId(report.id);
    try {
      const res = await releaseSickShift(report.id);
      const count = res.notified_employee_ids.length;
      pushToast({
        titleDa: "Akut sygevagt frigivet",
        bodyDa:
          count > 0
            ? `Vagten er nu synlig som "Ledig grundet Sygdom", og ${count} kvalificerede kollega${count === 1 ? "" : "er"} har modtaget haste-notifikation.`
            : 'Vagten er nu synlig som "Ledig grundet Sygdom". Ingen ledige kolleger opfylder alle vagtens kompetence- og arbejdstidsregler i øjeblikket.',
        linkPath: null,
        variant: count > 0 ? "success" : "error",
      });
      await loadAll({ silent: true });
    } catch (err) {
      pushToast({
        titleDa: "Kunne ikke frigive sygevagten",
        bodyDa:
          err instanceof ApiError
            ? err.detail
            : "Prøv igen om et øjeblik.",
        linkPath: null,
        variant: "error",
      });
    } finally {
      setReleasingSickId(null);
    }
  };

  const mySwappableShifts = useMemo(
    () =>
      myShifts.filter(
        (s) => new Date(s.starts_at).getTime() > nowMs && !s.is_sick_reported
      ),
    [myShifts, nowMs]
  );

  // Auto-select deep-linked or first upcoming swappable shift
  useEffect(() => {
    if (
      requestedShiftId &&
      mySwappableShifts.some((s) => s.id === requestedShiftId)
    ) {
      setSelectedSourceShiftId(requestedShiftId);
      setActiveTab("NEW");
      return;
    }
    if (
      mySwappableShifts.length > 0 &&
      !mySwappableShifts.some((s) => s.id === selectedSourceShiftId)
    ) {
      setSelectedSourceShiftId(mySwappableShifts[0].id);
    }
  }, [mySwappableShifts, selectedSourceShiftId, requestedShiftId]);

  const colleagueUpcomingShifts = useMemo(
    () =>
      allPublishedShifts.filter(
        (s) =>
          s.employee !== null &&
          s.employee.id !== user?.id &&
          !s.is_sick_reported &&
          new Date(s.starts_at).getTime() > nowMs
      ),
    [allPublishedShifts, user?.id, nowMs]
  );

  // Fetch pre-validated colleague suggestions whenever source shift / mode / counter shift changes
  useEffect(() => {
    if (!selectedSourceShiftId || newMode === "POST_OPEN") {
      setEligibleColleagues([]);
      setEligibleErrorDa(null);
      return;
    }
    if (newMode === "SWAP_1_TO_1" && !selectedCounterShiftId) {
      setEligibleColleagues([]);
      setEligibleErrorDa(null);
      return;
    }

    const controller = new AbortController();
    setLoadingEligible(true);
    setEligibleErrorDa(null);

    const counterId =
      newMode === "SWAP_1_TO_1" ? selectedCounterShiftId : undefined;

    fetchEligibleColleagues(selectedSourceShiftId, counterId, controller.signal)
      .then((list) => {
        setEligibleColleagues(list);
        const firstEligible = list.find((c) => c.is_eligible);
        setSelectedTargetEmployeeId((prev) => {
          if (list.some((c) => c.is_eligible && c.employee.id === prev)) {
            return prev;
          }
          return firstEligible?.employee.id ?? "";
        });
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        setEligibleColleagues([]);
        setEligibleErrorDa(
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke tjekke kollegers regler for denne vagt."
        );
      })
      .finally(() => {
        setLoadingEligible(false);
      });

    return () => {
      controller.abort();
    };
  }, [selectedSourceShiftId, newMode, selectedCounterShiftId]);

  const shiftsById = useMemo(
    () => new Map(allPublishedShifts.map((s) => [s.id, s])),
    [allPublishedShifts]
  );

  const colleaguesById = useMemo(
    () => new Map(colleagues.map((c) => [c.id, c])),
    [colleagues]
  );

  const pendingManagerSwaps = useMemo(
    () =>
      isManager
        ? swapRequests.filter((r) => r.status === "AFVENTER_CHEF")
        : [],
    [swapRequests, isManager]
  );

  const pendingActionCount = useMemo(
    () =>
      swapRequests.filter(
        (r) =>
          (r.status === "AFVENTER_KOLLEGA" && r.target_employee_id === user?.id) ||
          (isManager && r.status === "AFVENTER_CHEF")
      ).length,
    [swapRequests, user?.id, isManager]
  );

  const handleClaimOpenShift = async (item: OpenShiftRead) => {
    setClaimingShiftId(item.shift.id);
    try {
      const requestType: SwapRequestType =
        item.shift.open_status === "LEDIG_GRUNDET_SYGDOM"
          ? "SICK_SHIFT_CLAIM"
          : "OPEN_SHIFT_CLAIM";
      await createSwapRequest({
        request_type: requestType,
        source_shift_id: item.shift.id,
      });
      pushToast({
        titleDa: "Bud på vagt sendt til butikschef",
        bodyDa:
          "Dit ønske om at overtage vagten afventer nu butikschefens godkendelse.",
        linkPath: null,
        variant: "success",
      });
      setActiveTab("REQUESTS");
      await loadAll({ silent: true });
    } catch (err) {
      pushToast({
        titleDa: "Kunne ikke byde ind på vagten",
        bodyDa:
          err instanceof ApiError
            ? err.detail
            : "Prøv igen om et øjeblik.",
        linkPath: null,
        variant: "error",
      });
    } finally {
      setClaimingShiftId(null);
    }
  };

  const handleSubmitNewSwap = async (event: FormEvent) => {
    event.preventDefault();
    if (!selectedSourceShiftId) {
      return;
    }

    setIsSubmittingNew(true);
    try {
      if (newMode === "POST_OPEN") {
        await postShiftOpen(selectedSourceShiftId);
        pushToast({
          titleDa: "Vagt opslået under Ledige vagter",
          bodyDa:
            "Kvalificerede og ledige kolleger har fået besked og kan nu byde ind på vagten.",
          linkPath: null,
          variant: "success",
        });
        setActiveTab("OPEN");
      } else if (newMode === "HANDOVER") {
        if (!selectedTargetEmployeeId) {
          return;
        }
        await createSwapRequest({
          request_type: "DIRECT_HANDOVER",
          source_shift_id: selectedSourceShiftId,
          target_employee_id: selectedTargetEmployeeId,
          note: swapNote.trim() || null,
        });
        pushToast({
          titleDa: "Overdragelsesanmodning sendt",
          bodyDa:
            "Din kollega har fået besked og kan acceptere, hvorefter butikschefen godkender.",
          linkPath: null,
          variant: "success",
        });
        setSwapNote("");
        setActiveTab("REQUESTS");
      } else {
        if (!selectedCounterShiftId) {
          return;
        }
        const counterShift = shiftsById.get(selectedCounterShiftId);
        await createSwapRequest({
          request_type: "DIRECT_SWAP_1_TO_1",
          source_shift_id: selectedSourceShiftId,
          counter_shift_id: selectedCounterShiftId,
          target_employee_id: counterShift?.employee?.id ?? null,
          note: swapNote.trim() || null,
        });
        pushToast({
          titleDa: "1-til-1-vagtbytte sendt",
          bodyDa:
            "Begge vagter er forhåndsvalideret. Din kollega har modtaget din anmodning.",
          linkPath: null,
          variant: "success",
        });
        setSwapNote("");
        setSelectedCounterShiftId("");
        setActiveTab("REQUESTS");
      }

      await loadAll({ silent: true });
    } catch (err) {
      pushToast({
        titleDa: "Anmodningen kunne ikke oprettes",
        bodyDa:
          err instanceof ApiError
            ? err.warnings.length > 0
              ? err.warnings.map((w) => w.message_da).join(" ")
              : err.detail
            : "Prøv igen om et øjeblik.",
        linkPath: null,
        variant: "error",
      });
    } finally {
      setIsSubmittingNew(false);
    }
  };

  const handleColleagueResponse = async (
    swapId: string,
    decision: ColleagueDecision
  ) => {
    setActingSwapId(swapId);
    try {
      await respondToSwapAsColleague(swapId, { decision });
      pushToast({
        titleDa:
          decision === "ACCEPTER"
            ? "Vagtbytte accepteret"
            : "Vagtbytte afvist",
        bodyDa:
          decision === "ACCEPTER"
            ? "Anmodningen er nu sendt videre til butikschefens godkendelse."
            : "Din kollega har fået besked om afslaget.",
        linkPath: null,
        variant: decision === "ACCEPTER" ? "success" : "info",
      });
      await loadAll({ silent: true });
    } catch (err) {
      pushToast({
        titleDa: "Kunne ikke gemme dit svar",
        bodyDa:
          err instanceof ApiError ? err.detail : "Prøv igen om et øjeblik.",
        linkPath: null,
        variant: "error",
      });
    } finally {
      setActingSwapId(null);
    }
  };

  const handleCancelRequest = async (swapId: string) => {
    setActingSwapId(swapId);
    try {
      await cancelSwapRequest(swapId);
      pushToast({
        titleDa: "Anmodning annulleret",
        bodyDa: "Din vagtbytteanmodning er trukket tilbage.",
        linkPath: null,
        variant: "info",
      });
      await loadAll({ silent: true });
    } catch (err) {
      pushToast({
        titleDa: "Kunne ikke annullere anmodningen",
        bodyDa:
          err instanceof ApiError ? err.detail : "Prøv igen om et øjeblik.",
        linkPath: null,
        variant: "error",
      });
    } finally {
      setActingSwapId(null);
    }
  };

  const handleManagerDecision = async (
    req: SwapRequestRead,
    decision: SwapManagerDecision
  ) => {
    const blocking = req.compliance_warnings.filter(
      (w) => w.severity === "BLOCKING"
    );
    if (decision === "GODKEND" && blocking.length > 0) {
      setOverrideModal({
        swapId: req.id,
        warnings: req.compliance_warnings,
        errorDa: null,
        submitting: false,
      });
      return;
    }

    setActingSwapId(req.id);
    try {
      await decideSwapAsManager(req.id, { decision });
      pushToast({
        titleDa:
          decision === "GODKEND"
            ? "Vagtbytte godkendt"
            : "Vagtbytte afvist",
        bodyDa:
          decision === "GODKEND"
            ? "Vagtplanen, kalenderfeeds og berørte medarbejdere er opdateret automatisk."
            : "Vagtplanen er uændret, og de berørte medarbejdere har fået besked.",
        linkPath: null,
        variant: decision === "GODKEND" ? "success" : "info",
      });
      await loadAll({ silent: true });
    } catch (err) {
      if (
        decision === "GODKEND" &&
        err instanceof ApiError &&
        err.status === 409 &&
        err.warnings.length > 0
      ) {
        setOverrideModal({
          swapId: req.id,
          warnings: err.warnings,
          errorDa: null,
          submitting: false,
        });
      } else {
        pushToast({
          titleDa:
            decision === "GODKEND"
              ? "Kunne ikke godkende vagtbyttet"
              : "Kunne ikke afvise vagtbyttet",
          bodyDa:
            err instanceof ApiError ? err.detail : "Prøv igen om et øjeblik.",
          linkPath: null,
          variant: "error",
        });
      }
    } finally {
      setActingSwapId(null);
    }
  };

  const handleConfirmSwapOverride = async (override: OverrideInput) => {
    if (!overrideModal) {
      return;
    }
    setOverrideModal((prev) =>
      prev ? { ...prev, submitting: true, errorDa: null } : null
    );
    try {
      await decideSwapAsManager(overrideModal.swapId, {
        decision: "GODKEND",
        override,
      });
      setOverrideModal(null);
      pushToast({
        titleDa: "Vagtbytte godkendt med nød-override",
        bodyDa:
          "Begrundelsen er logget permanent, og vagtplanen samt kalendere er opdateret.",
        linkPath: null,
        variant: "success",
      });
      await loadAll({ silent: true });
    } catch (err) {
      setOverrideModal((prev) =>
        prev
          ? {
              ...prev,
              submitting: false,
              errorDa:
                err instanceof ApiError
                  ? err.detail
                  : "Kunne ikke gennemføre nød-override. Prøv igen.",
            }
          : null
      );
    }
  };

  const selectedSourceShift = mySwappableShifts.find(
    (s) => s.id === selectedSourceShiftId
  );
  const eligibleOnly = eligibleColleagues.filter((c) => c.is_eligible);
  const ineligibleOnly = eligibleColleagues.filter((c) => !c.is_eligible);

  const renderShiftSummaryLine = (shiftId: string | null) => {
    if (!shiftId) {
      return null;
    }
    const shift = shiftsById.get(shiftId);
    if (!shift) {
      return "Vagt i udgivet vagtplan";
    }
    return `${formatDanishDate(shift.local_date)} · ${formatShiftTimeDa(shift.starts_at)}–${formatShiftTimeDa(shift.ends_at)} (${shift.shift_type_name_da})`;
  };

  const renderComplianceSummaryBox = (req: SwapRequestRead) => {
    const blocking = req.compliance_warnings.filter(
      (w) => w.severity === "BLOCKING"
    );
    const advisory = req.compliance_warnings.filter(
      (w) => w.severity !== "BLOCKING"
    );
    const hasNonOverridable = blocking.some((w) => !w.can_override);

    if (blocking.length === 0 && advisory.length === 0) {
      return (
        <div className="mt-3 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-900">
          <ShieldCheck
            className="h-4 w-4 shrink-0 text-emerald-700"
            aria-hidden={true}
          />
          <span>Overholder alle arbejdstids- og kompetenceregler</span>
        </div>
      );
    }

    if (blocking.length === 0) {
      return (
        <div className="mt-3 space-y-1.5 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-950">
          <p className="inline-flex items-center gap-1.5 font-semibold">
            <AlertTriangle
              className="h-4 w-4 shrink-0 text-amber-700"
              aria-hidden={true}
            />
            Advarsel ({advisory.length}) – kan godkendes
          </p>
          <ul className="list-disc space-y-0.5 pl-5 text-amber-900">
            {advisory.map((w, idx) => (
              <li key={`${w.rule_code}-${idx}`}>{w.message_da}</li>
            ))}
          </ul>
        </div>
      );
    }

    return (
      <div className="mt-3 space-y-1.5 rounded-xl border border-red-200 bg-red-50 px-3 py-2.5 text-xs text-red-950">
        <p className="inline-flex items-center gap-1.5 font-semibold">
          <ShieldAlert
            className="h-4 w-4 shrink-0 text-red-700"
            aria-hidden={true}
          />
          {hasNonOverridable
            ? `Blokeret – dobbeltbooking kan ikke tilsidesættes (${blocking.length})`
            : `Regel- eller kompetencebrud (${blocking.length}) – kan kun godkendes med nød-override`}
        </p>
        <p className="text-[11px] text-red-800">
          {hasNonOverridable
            ? "En medarbejder kan ikke være planlagt på to overlappende vagter samtidig. Denne anmodning kan kun afvises."
            : "Som butikschef kan du tilsidesætte reglen med en skriftlig begrundelse, der logges permanent."}
        </p>
        <ul className="list-disc space-y-0.5 pl-5 text-red-900">
          {blocking.map((w, idx) => (
            <li key={`${w.rule_code}-${idx}`}>{w.message_da}</li>
          ))}
        </ul>
      </div>
    );
  };

  const renderManagerDecisionActions = (req: SwapRequestRead) => {
    const isActing = actingSwapId === req.id;
    const blocking = req.compliance_warnings.filter(
      (w) => w.severity === "BLOCKING"
    );
    const hasNonOverridable = blocking.some((w) => !w.can_override);

    return (
      <div className="mt-3.5 flex flex-col gap-2 border-t border-stone-100 pt-3 sm:flex-row">
        <button
          type="button"
          disabled={isActing || hasNonOverridable}
          title={
            hasNonOverridable
              ? "Dobbeltbooking kan ikke tilsidesættes – brug Afvis i stedet."
              : undefined
          }
          onClick={() => void handleManagerDecision(req, "GODKEND")}
          className={[
            "inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl px-4 py-2 text-sm font-semibold text-white shadow-sm transition disabled:cursor-not-allowed disabled:opacity-50",
            hasNonOverridable
              ? "bg-stone-500"
              : blocking.length > 0
                ? "bg-amber-700 hover:bg-amber-800"
                : "bg-emerald-700 hover:bg-emerald-800",
          ].join(" ")}
        >
          {blocking.length > 0 ? (
            <ShieldAlert className="h-4 w-4" aria-hidden={true} />
          ) : (
            <CheckCircle2 className="h-4 w-4" aria-hidden={true} />
          )}
          {isActing
            ? "Behandler…"
            : hasNonOverridable
              ? "Kan ikke godkendes (dobbeltbooking)"
              : blocking.length > 0
                ? "Gennemse & nød-override"
                : "Godkend"}
        </button>

        <button
          type="button"
          disabled={isActing}
          onClick={() => void handleManagerDecision(req, "AFVIS")}
          className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl border border-red-300 bg-white px-4 py-2 text-sm font-semibold text-red-700 transition hover:bg-red-50 disabled:opacity-60"
        >
          <XCircle className="h-4 w-4" aria-hidden={true} />
          Afvis
        </button>
      </div>
    );
  };

  return (
    <div className="space-y-5">
      {/* Header & Tabs */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div
          role="tablist"
          aria-label="Ledige vagter og vagtbytte"
          className={[
            "grid w-full rounded-xl border border-stone-200 bg-white p-1 shadow-sm sm:inline-flex sm:w-auto",
            isManager ? "grid-cols-2 gap-1 sm:gap-0" : "grid-cols-3",
          ].join(" ")}
        >
          {isManager && (
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "APPROVALS"}
              onClick={() => setActiveTab("APPROVALS")}
              className={[
                "flex min-h-[44px] items-center justify-center gap-1.5 rounded-lg px-2.5 py-2 text-xs font-semibold transition sm:px-4 sm:text-sm",
                activeTab === "APPROVALS"
                  ? "bg-brand-800 text-white shadow-sm"
                  : "text-stone-600 hover:bg-stone-100 hover:text-stone-900",
              ].join(" ")}
            >
              <ClipboardCheck className="h-4 w-4 shrink-0" aria-hidden={true} />
              <span className="truncate">Godkendelser</span>
              {pendingManagerSwaps.length > 0 && (
                <span className="inline-flex h-5 min-w-[20px] items-center justify-center rounded-full bg-amber-500 px-1 text-[11px] font-bold text-white">
                  {pendingManagerSwaps.length}
                </span>
              )}
            </button>
          )}

          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "NEW"}
            onClick={() => setActiveTab("NEW")}
            className={[
              "flex min-h-[44px] items-center justify-center gap-1.5 rounded-lg px-2.5 py-2 text-xs font-semibold transition sm:px-4 sm:text-sm",
              activeTab === "NEW"
                ? "bg-brand-800 text-white shadow-sm"
                : "text-stone-600 hover:bg-stone-100 hover:text-stone-900",
            ].join(" ")}
          >
            <ArrowLeftRight className="h-4 w-4 shrink-0" aria-hidden={true} />
            <span className="truncate">Nyt bytte</span>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "OPEN"}
            onClick={() => setActiveTab("OPEN")}
            className={[
              "flex min-h-[44px] items-center justify-center gap-1.5 rounded-lg px-2.5 py-2 text-xs font-semibold transition sm:px-4 sm:text-sm",
              activeTab === "OPEN"
                ? "bg-brand-800 text-white shadow-sm"
                : "text-stone-600 hover:bg-stone-100 hover:text-stone-900",
            ].join(" ")}
          >
            <Megaphone className="h-4 w-4 shrink-0" aria-hidden={true} />
            <span className="truncate">Ledige ({openShifts.length})</span>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "REQUESTS"}
            onClick={() => setActiveTab("REQUESTS")}
            className={[
              "flex min-h-[44px] items-center justify-center gap-1.5 rounded-lg px-2.5 py-2 text-xs font-semibold transition sm:px-4 sm:text-sm",
              activeTab === "REQUESTS"
                ? "bg-brand-800 text-white shadow-sm"
                : "text-stone-600 hover:bg-stone-100 hover:text-stone-900",
            ].join(" ")}
          >
            <Clock className="h-4 w-4 shrink-0" aria-hidden={true} />
            <span className="truncate">Status ({swapRequests.length})</span>
            {pendingActionCount > 0 && (
              <span className="inline-flex h-5 min-w-[20px] items-center justify-center rounded-full bg-amber-500 px-1 text-[11px] font-bold text-white">
                {pendingActionCount}
              </span>
            )}
          </button>
        </div>

        <button
          type="button"
          onClick={() => void loadAll({ silent: true })}
          disabled={isRefreshing}
          aria-label="Opdatér vagtbytter"
          className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl border border-stone-200 bg-white px-3.5 py-2 text-sm font-medium text-stone-700 shadow-sm transition hover:bg-stone-50 disabled:opacity-60 sm:self-auto"
        >
          <RefreshCw
            className={`h-4 w-4 ${isRefreshing ? "animate-spin" : ""}`}
            aria-hidden={true}
          />
          Opdatér
        </button>
      </div>

      {/* Global Error Banner */}
      {errorDa && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-900"
        >
          <AlertTriangle
            className="mt-0.5 h-4 w-4 shrink-0 text-red-700"
            aria-hidden={true}
          />
          <p className="text-xs sm:text-sm">{errorDa}</p>
        </div>
      )}

      {/* Urgent Manager "Akut sygdom" Banner with 1-Click "Frigiv akut vagt" (US-13, FR-023) */}
      {isManager &&
        (releasableSickReports.length > 0 || pendingSickReports.length > 0) && (
          <section
            aria-label="Akut sygdom – frigiv ledige sygevagter"
            role="region"
            className="rounded-2xl border-2 border-red-300 bg-red-50/90 p-4 shadow-sm"
          >
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="flex items-start gap-2.5">
                <div className="mt-0.5 inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-red-600 text-white">
                  <Thermometer className="h-5 w-5" aria-hidden={true} />
                </div>
                <div>
                  <h2 className="text-sm font-bold text-red-950 sm:text-base">
                    Akut sygdom – mangler vagtdækning
                  </h2>
                  <p className="mt-0.5 text-xs text-red-900">
                    Frigiv godkendte sygevagter med ét klik som{" "}
                    <strong>&ldquo;Ledig grundet Sygdom&rdquo;</strong> – kun
                    ledige, kvalificerede kolleger får haste-notifikation.
                  </p>
                </div>
              </div>
              {pendingSickReports.length > 0 && (
                <Link
                  to="/utilgaengelighed"
                  className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-amber-400 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-950 transition hover:bg-amber-100"
                >
                  <Clock className="h-3.5 w-3.5" aria-hidden={true} />
                  {pendingSickReports.length} afventer godkendelse
                </Link>
              )}
            </div>

            {releasableSickReports.length > 0 && (
              <ul className="mt-3 space-y-2">
                {releasableSickReports.map((report) => {
                  const linked = publishedShiftLookup.get(report.shift_id);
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
                          <p className="mt-1 text-xs font-medium text-stone-800 sm:text-sm">
                            {formatDanishDate(linked.local_date)} ·{" "}
                            {formatShiftTimeDa(linked.starts_at)}–
                            {formatShiftTimeDa(linked.ends_at)} ·{" "}
                            {linked.shift_type_name_da}
                          </p>
                        ) : (
                          <p className="mt-1 text-xs text-stone-600">
                            Godkendt sygevagt ({report.shift_id.slice(0, 8)}…)
                          </p>
                        )}
                      </div>

                      <button
                        type="button"
                        disabled={isReleasing}
                        onClick={() => void handleReleaseSickShift(report)}
                        className="inline-flex min-h-[44px] shrink-0 items-center justify-center gap-1.5 rounded-xl bg-red-600 px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-red-700 disabled:opacity-60 sm:text-sm"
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

      {isLoading ? (
        <div className="space-y-3" aria-busy="true">
          {[1, 2].map((i) => (
            <div
              key={i}
              className="h-36 animate-pulse rounded-2xl border border-stone-200 bg-white"
            />
          ))}
        </div>
      ) : isManager && activeTab === "APPROVALS" ? (
        /* MANAGER QUEUE: GODKENDELSE AF VAGTBYTTER (US-11) */
        <section
          aria-label="Godkendelse af vagtbytter"
          className="space-y-3"
        >
          <div className="rounded-xl border border-brand-200 bg-brand-50/60 px-4 py-3 text-xs text-brand-950">
            <p className="inline-flex items-center gap-1.5 font-semibold">
              <ClipboardCheck className="h-4 w-4 shrink-0" aria-hidden={true} />
              Godkendelse af vagtbytter (1-kliks beslutning)
            </p>
            <p className="mt-1 text-brand-900/90">
              Alle anmodninger herunder er forhåndsvalideret og tjekkes live mod
              alle 7 arbejdstids- og kompetenceregler ved godkendelse. Vagtplan,
              kalenderfeeds og konkurrerende bud opdateres automatisk.
            </p>
          </div>

          {pendingManagerSwaps.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-8 text-center shadow-sm">
              <ShieldCheck
                className="mx-auto h-10 w-10 text-emerald-600"
                aria-hidden={true}
              />
              <h2 className="mt-3 text-base font-semibold text-stone-900">
                Ingen vagtbytter afventer godkendelse
              </h2>
              <p className="mx-auto mt-1 max-w-md text-sm text-stone-600">
                Når to kolleger er enige om et vagtbytte, eller en kvalificeret
                medarbejder byder ind på en ledig vagt, dukker anmodningen op
                her med automatisk regeltjek.
              </p>
            </div>
          ) : (
            pendingManagerSwaps.map((req) => {
              const requesterName =
                colleaguesById.get(req.requester_id)?.full_name ??
                "Medarbejder";
              const targetName =
                colleaguesById.get(req.target_employee_id)?.full_name ??
                "Kollega";
              const sourceShift = shiftsById.get(req.source_shift_id);
              const originalOwnerName = sourceShift?.employee?.full_name;

              return (
                <article
                  key={req.id}
                  className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="text-xs font-semibold uppercase tracking-wide text-stone-500">
                        {requestTypeLabelDa(req.request_type)}
                      </p>
                      <h3 className="mt-0.5 text-base font-semibold text-stone-900">
                        {req.request_type === "OPEN_SHIFT_CLAIM" ||
                        req.request_type === "SICK_SHIFT_CLAIM"
                          ? `${requesterName} vil overtage vagt${originalOwnerName ? ` (fra ${originalOwnerName})` : ""}`
                          : `${requesterName} → ${targetName}`}
                      </h3>
                    </div>

                    <span className="inline-flex items-center gap-1 rounded-full border border-sky-300 bg-sky-50 px-2.5 py-0.5 text-xs font-semibold text-sky-950">
                      <Clock className="h-3.5 w-3.5" aria-hidden={true} />
                      Afventer din godkendelse
                    </span>
                  </div>

                  <div className="mt-3 space-y-1 text-xs text-stone-700">
                    <p>
                      <strong className="font-semibold text-stone-900">
                        Vagt:{" "}
                      </strong>
                      {renderShiftSummaryLine(req.source_shift_id)}
                    </p>
                    {req.counter_shift_id && (
                      <p>
                        <strong className="font-semibold text-stone-900">
                          Modvagt:{" "}
                        </strong>
                        {renderShiftSummaryLine(req.counter_shift_id)}
                      </p>
                    )}
                    {req.note && (
                      <p className="rounded-lg bg-stone-50 px-2.5 py-1.5 text-stone-700">
                        <strong className="font-semibold text-stone-800">
                          Besked:{" "}
                        </strong>
                        {req.note}
                      </p>
                    )}
                    <p className="text-[11px] text-stone-500">
                      Udløber ved vagtstart:{" "}
                      {formatDanishDateTime(req.expires_at)}
                    </p>
                  </div>

                  {renderComplianceSummaryBox(req)}
                  {renderManagerDecisionActions(req)}
                </article>
              );
            })
          )}
        </section>
      ) : activeTab === "OPEN" ? (
        /* TAB 1: LEDIGE VAGTER */
        <section aria-label="Ledige vagter" className="space-y-3">
          {openShifts.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-8 text-center shadow-sm">
              <Megaphone
                className="mx-auto h-10 w-10 text-stone-400"
                aria-hidden={true}
              />
              <h2 className="mt-3 text-base font-semibold text-stone-900">
                Der er ingen ledige vagter i øjeblikket
              </h2>
              <p className="mx-auto mt-1 max-w-md text-sm text-stone-600">
                Når kolleger opslår en vagt, eller butikschefen frigiver en akut
                sygevagt, vises den her med automatisk tjek af dine regler og
                kompetencer.
              </p>
              <button
                type="button"
                onClick={() => setActiveTab("NEW")}
                className="mt-4 inline-flex min-h-[44px] items-center gap-2 rounded-xl bg-brand-800 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-900"
              >
                <ArrowLeftRight className="h-4 w-4" aria-hidden={true} />
                Opslå eller byt en af dine vagter
              </button>
            </div>
          ) : (
            openShifts.map((item) => {
              const { shift, is_eligible, ineligible_reasons_da } = item;
              const isSickOpen = shift.open_status === "LEDIG_GRUNDET_SYGDOM";
              const isOwnShift = shift.employee?.id === user?.id;
              const isClaiming = claimingShiftId === shift.id;
              const hasOwnPendingClaim = Boolean(
                user &&
                  swapRequests.some(
                    (req) =>
                      req.source_shift_id === shift.id &&
                      req.requester_id === user.id &&
                      (req.status === "AFVENTER_CHEF" ||
                        req.status === "AFVENTER_KOLLEGA")
                  )
              );

              return (
                <article
                  key={shift.id}
                  style={{ borderLeftColor: isSickOpen ? "#dc2626" : shift.color_hex }}
                  className={[
                    "rounded-2xl border border-l-4 bg-white p-4 shadow-sm",
                    isSickOpen
                      ? "border-red-300 bg-red-50/40"
                      : "border-stone-200",
                  ].join(" ")}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={[
                          "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-semibold",
                          isSickOpen
                            ? "border-red-300 bg-red-100 text-red-900"
                            : "border-emerald-300 bg-emerald-50 text-emerald-900",
                        ].join(" ")}
                      >
                        {isSickOpen ? (
                          <AlertTriangle
                            className="h-3.5 w-3.5"
                            aria-hidden={true}
                          />
                        ) : (
                          <Megaphone
                            className="h-3.5 w-3.5"
                            aria-hidden={true}
                          />
                        )}
                        {isSickOpen ? "Ledig grundet Sygdom" : "Ledig vagt"}
                      </span>

                      <span
                        style={
                          {
                            backgroundColor: `${shift.color_hex}1A`,
                            color: shift.color_hex,
                            "--shift-color": shift.color_hex,
                          } as CSSProperties
                        }
                        className="shift-type-badge rounded-full px-2.5 py-0.5 text-xs font-semibold"
                      >
                        {shift.shift_type_name_da}
                      </span>
                    </div>

                    <span className="text-sm font-semibold text-stone-900">
                      {formatDanishDate(shift.local_date)}
                    </span>
                  </div>

                  <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-sm text-stone-800">
                    <span className="inline-flex items-center gap-1.5 font-semibold text-stone-950">
                      <Clock
                        className="h-4 w-4 text-brand-700"
                        aria-hidden={true}
                      />
                      {formatShiftTimeDa(shift.starts_at)}–
                      {formatShiftTimeDa(shift.ends_at)}
                    </span>
                    <span className="inline-flex items-center gap-1 text-xs text-stone-600">
                      <Coffee className="h-3.5 w-3.5" aria-hidden={true} />
                      Pause: {shift.break_minutes} min.
                    </span>
                    {shift.employee && (
                      <span className="text-xs text-stone-600">
                        Opslået af:{" "}
                        <strong className="font-semibold text-stone-800">
                          {shift.employee.full_name}
                        </strong>
                      </span>
                    )}
                  </div>

                  {hasOwnPendingClaim ? (
                    <div className="mt-3.5 flex flex-col gap-2 border-t border-stone-100 pt-3 sm:flex-row sm:items-center sm:justify-between">
                      <p className="inline-flex items-center gap-1.5 text-xs font-semibold text-sky-900">
                        <Clock
                          className="h-4 w-4 shrink-0"
                          aria-hidden={true}
                        />
                        Dit bud afventer butikschefens godkendelse
                      </p>
                      <div className="flex flex-wrap items-center gap-2">
                        <Link
                          to={`/chat?shiftId=${shift.id}`}
                          className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl border border-brand-200 bg-brand-50 px-3.5 py-2 text-sm font-semibold text-brand-900 transition hover:bg-brand-100 sm:flex-none"
                        >
                          <MessageSquare
                            className="h-4 w-4"
                            aria-hidden={true}
                          />
                          Vagtchat
                        </Link>
                        <button
                          type="button"
                          disabled
                          aria-disabled="true"
                          className="inline-flex min-h-[44px] shrink-0 cursor-not-allowed items-center justify-center gap-1.5 rounded-xl border border-sky-200 bg-sky-50 px-4 py-2 text-sm font-semibold text-sky-900 opacity-80"
                        >
                          <Clock className="h-4 w-4" aria-hidden={true} />
                          Bud afsendt
                        </button>
                      </div>
                    </div>
                  ) : is_eligible ? (
                    <div className="mt-3.5 flex flex-col gap-2 border-t border-stone-100 pt-3 sm:flex-row sm:items-center sm:justify-between">
                      <p className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-800">
                        <CheckCircle2
                          className="h-4 w-4 shrink-0"
                          aria-hidden={true}
                        />
                        Du opfylder alle arbejdstids- og kompetenceregler
                      </p>
                      <div className="flex flex-wrap items-center gap-2">
                        <Link
                          to={`/chat?shiftId=${shift.id}`}
                          className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl border border-brand-200 bg-brand-50 px-3.5 py-2 text-sm font-semibold text-brand-900 transition hover:bg-brand-100 sm:flex-none"
                        >
                          <MessageSquare
                            className="h-4 w-4"
                            aria-hidden={true}
                          />
                          Vagtchat
                        </Link>
                        <button
                          type="button"
                          disabled={isClaiming}
                          onClick={() => void handleClaimOpenShift(item)}
                          className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl bg-brand-800 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-900 disabled:opacity-60 sm:flex-none"
                        >
                          <Hand className="h-4 w-4" aria-hidden={true} />
                          {isClaiming ? "Sender bud…" : "Byd ind på vagt"}
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="mt-3.5 space-y-2 border-t border-stone-100 pt-3">
                      <div className="flex flex-col gap-2.5 sm:flex-row sm:items-start sm:justify-between">
                        <div className="min-w-0 flex-1 space-y-1 rounded-xl border border-amber-200 bg-amber-50/70 p-3 text-xs text-amber-950">
                          <p className="inline-flex items-center gap-1.5 font-semibold text-amber-900">
                            <AlertCircle
                              className="h-4 w-4 shrink-0"
                              aria-hidden={true}
                            />
                            {isOwnShift
                              ? "Din egen opslåede vagt"
                              : "Du opfylder ikke kravene for at overtage denne vagt:"}
                          </p>
                          <ul className="list-disc space-y-0.5 pl-5 text-amber-900">
                            {ineligible_reasons_da.map((reason, idx) => (
                              <li key={idx}>{reason}</li>
                            ))}
                          </ul>
                        </div>

                        <div className="flex flex-wrap items-center gap-2">
                          <Link
                            to={`/chat?shiftId=${shift.id}`}
                            className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl border border-brand-200 bg-brand-50 px-3.5 py-2 text-sm font-semibold text-brand-900 transition hover:bg-brand-100"
                          >
                            <MessageSquare
                              className="h-4 w-4"
                              aria-hidden={true}
                            />
                            Vagtchat
                          </Link>
                          <button
                            type="button"
                            disabled
                            aria-disabled="true"
                            title={ineligible_reasons_da.join(" ")}
                            className="inline-flex min-h-[44px] shrink-0 cursor-not-allowed items-center justify-center gap-1.5 rounded-xl border border-stone-200 bg-stone-100 px-4 py-2 text-sm font-semibold text-stone-400"
                          >
                            Kan ikke overtages
                          </button>
                        </div>
                      </div>
                    </div>
                  )}
                </article>
              );
            })
          )}
        </section>
      ) : activeTab === "NEW" ? (
        /* TAB 2: NYT BYTTE / OVERDRAG / OPSLÅ LEDIG */
        <section
          aria-label="Opret nyt vagtbytte eller opslå ledig vagt"
          className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm sm:p-6"
        >
          {mySwappableShifts.length === 0 ? (
            <div className="py-8 text-center">
              <ArrowLeftRight
                className="mx-auto h-10 w-10 text-stone-400"
                aria-hidden={true}
              />
              <h2 className="mt-3 text-base font-semibold text-stone-900">
                Ingen kommende vagter at bytte
              </h2>
              <p className="mx-auto mt-1 max-w-md text-sm text-stone-600">
                Du kan først bytte eller opslå en vagt, når du har en kommende
                udgivet vagt i vagtplanen.
              </p>
            </div>
          ) : (
            <form onSubmit={(e) => void handleSubmitNewSwap(e)} className="space-y-5">
              {/* Step 1: Select own shift */}
              <div>
                <label
                  htmlFor="swap-source-shift"
                  className="block text-xs font-semibold uppercase tracking-wide text-stone-600"
                >
                  1. Vælg din kommende vagt
                </label>
                <select
                  id="swap-source-shift"
                  value={selectedSourceShiftId}
                  onChange={(e) => setSelectedSourceShiftId(e.target.value)}
                  className="mt-1.5 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm font-medium text-stone-900 focus:border-brand-700 focus:outline-none"
                >
                  {mySwappableShifts.map((shift) => (
                    <option key={shift.id} value={shift.id}>
                      {formatDanishDate(shift.local_date)} ·{" "}
                      {formatShiftTimeDa(shift.starts_at)}–
                      {formatShiftTimeDa(shift.ends_at)} (
                      {shift.shift_type_name_da})
                      {shift.open_status === "LEDIG_VAGT"
                        ? " — Allerede opslået"
                        : ""}
                    </option>
                  ))}
                </select>
              </div>

              {/* Step 2: Choose Swap Mode */}
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-stone-600">
                  2. Vælg handling
                </p>
                <div className="mt-1.5 grid grid-cols-1 gap-2 sm:grid-cols-3">
                  {(
                    [
                      {
                        key: "HANDOVER",
                        title: "Overdrag direkte",
                        desc: "Spørg en kvalificeret kollega om at overtage vagten",
                      },
                      {
                        key: "SWAP_1_TO_1",
                        title: "1-til-1-vagtbytte",
                        desc: "Byt vagt mod en kollegas vagt (begge valideres)",
                      },
                      {
                        key: "POST_OPEN",
                        title: "Opslå som ledig",
                        desc: "Læg vagten i Ledige vagter for alle kvalificerede",
                      },
                    ] as const
                  ).map((opt) => (
                    <button
                      key={opt.key}
                      type="button"
                      onClick={() => setNewMode(opt.key)}
                      className={[
                        "flex min-h-[64px] flex-col items-start rounded-xl border p-3 text-left transition",
                        newMode === opt.key
                          ? "border-brand-700 bg-brand-50 ring-1 ring-brand-700"
                          : "border-stone-200 bg-white hover:bg-stone-50",
                      ].join(" ")}
                    >
                      <span className="text-sm font-semibold text-stone-900">
                        {opt.title}
                      </span>
                      <span className="mt-0.5 text-xs text-stone-600">
                        {opt.desc}
                      </span>
                    </button>
                  ))}
                </div>
              </div>

              {/* Step 3: Mode-specific selector */}
              {newMode === "POST_OPEN" ? (
                <div className="rounded-xl border border-stone-200 bg-stone-50 p-4 text-xs text-stone-700">
                  <p className="font-semibold text-stone-900">
                    Klar til opslag under Ledige vagter
                  </p>
                  <p className="mt-1">
                    Din vagt forbliver tildelt dig i vagtplanen, indtil en
                    kvalificeret kollega byder ind og butikschefen godkender
                    overtagelsen.
                  </p>
                  {selectedSourceShift?.open_status === "LEDIG_VAGT" && (
                    <p className="mt-2 font-semibold text-emerald-800">
                      Denne vagt er allerede opslået under Ledige vagter.
                    </p>
                  )}
                </div>
              ) : newMode === "SWAP_1_TO_1" ? (
                <div className="space-y-4">
                  <div>
                    <label
                      htmlFor="swap-counter-shift"
                      className="block text-xs font-semibold uppercase tracking-wide text-stone-600"
                    >
                      3. Vælg kollegas vagt du vil bytte med
                    </label>
                    <select
                      id="swap-counter-shift"
                      value={selectedCounterShiftId}
                      onChange={(e) =>
                        setSelectedCounterShiftId(e.target.value)
                      }
                      className="mt-1.5 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm font-medium text-stone-900 focus:border-brand-700 focus:outline-none"
                    >
                      <option value="">Vælg en kollegas vagt…</option>
                      {colleagueUpcomingShifts.map((shift) => (
                        <option key={shift.id} value={shift.id}>
                          {shift.employee?.full_name} ·{" "}
                          {formatDanishDate(shift.local_date)} ·{" "}
                          {formatShiftTimeDa(shift.starts_at)}–
                          {formatShiftTimeDa(shift.ends_at)} (
                          {shift.shift_type_name_da})
                        </option>
                      ))}
                    </select>
                  </div>

                  {selectedCounterShiftId && (
                    <div className="rounded-xl border border-stone-200 bg-stone-50 p-3.5">
                      {loadingEligible ? (
                        <p className="text-xs text-stone-600">
                          Validerer alle 7 arbejdstids- og kompetenceregler for
                          begge medarbejdere…
                        </p>
                      ) : eligibleErrorDa ? (
                        <p className="text-xs text-red-700">
                          {eligibleErrorDa}
                        </p>
                      ) : eligibleOnly.length > 0 ? (
                        <p className="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-800">
                          <CheckCircle2
                            className="h-4 w-4 shrink-0"
                            aria-hidden={true}
                          />
                          Begge medarbejdere og begge vagtdatoer overholder alle
                          arbejdstids- og kompetenceregler.
                        </p>
                      ) : ineligibleOnly.length > 0 ? (
                        <div className="space-y-1 text-xs text-red-900">
                          <p className="inline-flex items-center gap-1.5 font-semibold">
                            <XCircle
                              className="h-4 w-4 shrink-0"
                              aria-hidden={true}
                            />
                            Dette 1-til-1-bytte overtræder reglerne:
                          </p>
                          <ul className="list-disc space-y-0.5 pl-5 text-red-800">
                            {ineligibleOnly[0].ineligible_reasons_da.map(
                              (reason, idx) => (
                                <li key={idx}>{reason}</li>
                              )
                            )}
                          </ul>
                        </div>
                      ) : null}
                    </div>
                  )}
                </div>
              ) : (
                /* DIRECT_HANDOVER smart colleague picker */
                <div className="space-y-3">
                  <p className="text-xs font-semibold uppercase tracking-wide text-stone-600">
                    3. Smarte kollegaforslag (forhåndsvalideret)
                  </p>

                  {loadingEligible ? (
                    <p className="text-xs text-stone-500">
                      Beregner kvalificerede og ledige kolleger…
                    </p>
                  ) : eligibleErrorDa ? (
                    <p className="text-xs text-red-700">{eligibleErrorDa}</p>
                  ) : (
                    <>
                      {eligibleOnly.length === 0 ? (
                        <div className="rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-950">
                          Ingen ledige kolleger opfylder vagtens kompetence- og
                          arbejdstidsregler.
                        </div>
                      ) : (
                        <div className="space-y-2">
                          {eligibleOnly.map((cand) => {
                            const isSelected =
                              selectedTargetEmployeeId === cand.employee.id;
                            return (
                              <button
                                key={cand.employee.id}
                                type="button"
                                onClick={() =>
                                  setSelectedTargetEmployeeId(cand.employee.id)
                                }
                                className={[
                                  "flex min-h-[56px] w-full flex-wrap items-center justify-between gap-2 rounded-xl border p-3 text-left transition",
                                  isSelected
                                    ? "border-brand-700 bg-brand-50 ring-1 ring-brand-700"
                                    : "border-stone-200 bg-white hover:bg-stone-50",
                                ].join(" ")}
                              >
                                <div className="min-w-0">
                                  <p className="text-sm font-semibold text-stone-900">
                                    {cand.employee.full_name}
                                  </p>
                                  <div className="mt-1 flex flex-wrap gap-1">
                                    {cand.employee.competencies.map((comp) => {
                                      const { label, Icon } =
                                        competencyMetaDa(comp);
                                      return (
                                        <span
                                          key={comp}
                                          className="inline-flex items-center gap-1 rounded-full bg-stone-100 px-2 py-0.5 text-[10px] font-medium text-stone-700"
                                        >
                                          <Icon
                                            className="h-2.5 w-2.5"
                                            aria-hidden={true}
                                          />
                                          {label}
                                        </span>
                                      );
                                    })}
                                  </div>
                                </div>
                                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-800">
                                  <UserCheck
                                    className="h-3.5 w-3.5"
                                    aria-hidden={true}
                                  />
                                  Kvalificeret
                                </span>
                              </button>
                            );
                          })}
                        </div>
                      )}

                      {ineligibleOnly.length > 0 && (
                        <details className="rounded-xl border border-stone-200 bg-stone-50 p-3">
                          <summary className="cursor-pointer text-xs font-semibold text-stone-600">
                            Vis {ineligibleOnly.length} kolleger der ikke kan
                            overtage (pga. regler/kompetencer)
                          </summary>
                          <ul className="mt-2.5 space-y-2 border-t border-stone-200 pt-2.5">
                            {ineligibleOnly.map((cand) => (
                              <li
                                key={cand.employee.id}
                                className="text-xs text-stone-600"
                              >
                                <p className="font-semibold text-stone-800">
                                  {cand.employee.full_name}
                                </p>
                                <p className="mt-0.5 text-stone-600">
                                  {cand.ineligible_reasons_da.join(" · ")}
                                </p>
                              </li>
                            ))}
                          </ul>
                        </details>
                      )}
                    </>
                  )}
                </div>
              )}

              {/* Optional note for direct requests */}
              {newMode !== "POST_OPEN" && (
                <div>
                  <label
                    htmlFor="swap-note"
                    className="block text-xs font-semibold text-stone-700"
                  >
                    Valgfri besked til kollega og butikschef
                  </label>
                  <input
                    id="swap-note"
                    type="text"
                    value={swapNote}
                    onChange={(e) => setSwapNote(e.target.value)}
                    placeholder="F.eks. Eksamen på CBS – kan tage en weekendvagt til gengæld"
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900 placeholder:text-stone-400 focus:border-brand-700 focus:outline-none"
                  />
                </div>
              )}

              <button
                type="submit"
                disabled={
                  isSubmittingNew ||
                  (newMode === "POST_OPEN" &&
                    selectedSourceShift?.open_status === "LEDIG_VAGT") ||
                  (newMode === "HANDOVER" && !selectedTargetEmployeeId) ||
                  (newMode === "SWAP_1_TO_1" &&
                    (!selectedCounterShiftId || eligibleOnly.length === 0))
                }
                className="inline-flex min-h-[48px] w-full items-center justify-center gap-2 rounded-xl bg-brand-800 px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-900 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Send className="h-4 w-4" aria-hidden={true} />
                {isSubmittingNew
                  ? "Sender…"
                  : newMode === "POST_OPEN"
                    ? "Opslå vagt under Ledige vagter"
                    : newMode === "SWAP_1_TO_1"
                      ? "Send 1-til-1-bytteanmodning"
                      : "Send overdragelsesanmodning"}
              </button>
            </form>
          )}
        </section>
      ) : (
        /* TAB 3: MINE ANMODNINGER / LIVE STATUS */
        <section aria-label="Status på vagtbytter" className="space-y-3">
          <div className="rounded-xl border border-stone-200 bg-stone-50 px-3.5 py-2.5 text-xs text-stone-600">
            <Users className="mr-1.5 inline h-3.5 w-3.5" aria-hidden={true} />
            Vagtplanen opdateres først, når butikschefen har godkendt byttet.
            Ubesvarede anmodninger udløber automatisk.
          </div>

          {swapRequests.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-8 text-center shadow-sm">
              <Clock
                className="mx-auto h-10 w-10 text-stone-400"
                aria-hidden={true}
              />
              <h2 className="mt-3 text-base font-semibold text-stone-900">
                Ingen vagtbytteanmodninger endnu
              </h2>
              <p className="mx-auto mt-1 max-w-md text-sm text-stone-600">
                Dine indgående og udgående vagtbytter samt bud på ledige vagter
                vises her med live status.
              </p>
            </div>
          ) : (
            swapRequests.map((req) => {
              const { labelDa, badgeClass, Icon } = swapStatusPresentation(
                req.status
              );
              const requesterName =
                colleaguesById.get(req.requester_id)?.full_name ??
                "Medarbejder";
              const targetName =
                colleaguesById.get(req.target_employee_id)?.full_name ??
                "Kollega";
              const isIncomingForColleague =
                req.status === "AFVENTER_KOLLEGA" &&
                req.target_employee_id === user?.id;
              const canCancel =
                req.requester_id === user?.id &&
                (req.status === "AFVENTER_KOLLEGA" ||
                  req.status === "AFVENTER_CHEF");
              const isActing = actingSwapId === req.id;
              const isPending =
                req.status === "AFVENTER_KOLLEGA" ||
                req.status === "AFVENTER_CHEF";
              const isRejected =
                req.status === "AFVIST_CHEF" ||
                req.status === "AFVIST_KOLLEGA";
              const isApproved = req.status === "GODKENDT";
              const reviewerName = req.reviewed_by
                ? (colleaguesById.get(req.reviewed_by)?.full_name ??
                  "Butikschefen")
                : "Butikschefen";

              return (
                <article
                  key={req.id}
                  className={[
                    "rounded-2xl border p-4 shadow-sm",
                    isRejected
                      ? "border-red-300 border-l-4 border-l-red-600 bg-red-50/40"
                      : isApproved
                        ? "border-emerald-200 border-l-4 border-l-emerald-600 bg-white"
                        : "border-stone-200 bg-white",
                  ].join(" ")}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="text-xs font-semibold uppercase tracking-wide text-stone-500">
                        {requestTypeLabelDa(req.request_type)}
                      </p>
                      <h3 className="mt-0.5 text-sm font-semibold text-stone-900">
                        {req.request_type === "OPEN_SHIFT_CLAIM" ||
                        req.request_type === "SICK_SHIFT_CLAIM"
                          ? `${requesterName} byder ind på ledig vagt`
                          : `${requesterName} → ${targetName}`}
                      </h3>
                    </div>

                    <span
                      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${badgeClass}`}
                    >
                      <Icon className="h-3.5 w-3.5" aria-hidden={true} />
                      {labelDa}
                    </span>
                  </div>

                  {isRejected && (
                    <div
                      role="status"
                      className="mt-3 flex items-start gap-2.5 rounded-xl border border-red-300 bg-red-50 px-3 py-2.5 text-xs text-red-950"
                    >
                      <XCircle
                        className="mt-0.5 h-4 w-4 shrink-0 text-red-700"
                        aria-hidden={true}
                      />
                      <div className="min-w-0 space-y-0.5">
                        <p className="font-bold text-red-950">
                          {req.status === "AFVIST_CHEF"
                            ? `Afvist af butikschefen (${reviewerName})`
                            : `Afvist af kollega (${targetName})`}
                        </p>
                        <p className="text-red-900">
                          {req.status === "AFVIST_CHEF"
                            ? "Butikschefen har afvist dette vagtbytte. Den oprindelige vagtplan forbliver uændret."
                            : `${targetName} har afvist din bytteanmodning. Din oprindelige vagt er uændret.`}
                        </p>
                        {(req.reviewed_at || req.colleague_responded_at) && (
                          <p className="text-[11px] text-red-800">
                            Besluttet:{" "}
                            {formatDanishDateTime(
                              req.reviewed_at ?? req.colleague_responded_at ?? ""
                            )}
                          </p>
                        )}
                      </div>
                    </div>
                  )}

                  <div className="mt-3 space-y-1 text-xs text-stone-700">
                    <p>
                      <strong className="font-semibold text-stone-900">
                        Vagt:{" "}
                      </strong>
                      {renderShiftSummaryLine(req.source_shift_id)}
                    </p>
                    {req.counter_shift_id && (
                      <p>
                        <strong className="font-semibold text-stone-900">
                          Modvagt:{" "}
                        </strong>
                        {renderShiftSummaryLine(req.counter_shift_id)}
                      </p>
                    )}
                    {req.note && (
                      <p className="rounded-lg bg-stone-50 px-2.5 py-1.5 text-stone-700">
                        <strong className="font-semibold text-stone-800">
                          Besked:{" "}
                        </strong>
                        {req.note}
                      </p>
                    )}
                    {isPending && (
                      <p className="text-[11px] text-stone-500">
                        Udløber automatisk:{" "}
                        {formatDanishDateTime(req.expires_at)}
                      </p>
                    )}
                  </div>

                  {/* Manager live compliance badge + 1-click decision on AFVENTER_CHEF */}
                  {isManager && req.status === "AFVENTER_CHEF" && (
                    <>
                      {renderComplianceSummaryBox(req)}
                      {renderManagerDecisionActions(req)}
                    </>
                  )}

                  {/* Colleague Accept / Decline Buttons */}
                  {isIncomingForColleague && (
                    <div className="mt-3.5 flex flex-col gap-2 border-t border-stone-100 pt-3 sm:flex-row">
                      <button
                        type="button"
                        disabled={isActing}
                        onClick={() =>
                          void handleColleagueResponse(req.id, "ACCEPTER")
                        }
                        className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl bg-emerald-700 px-4 py-2 text-sm font-semibold text-white transition hover:bg-emerald-800 disabled:opacity-60"
                      >
                        <CheckCircle2 className="h-4 w-4" aria-hidden={true} />
                        Accepter bytte
                      </button>
                      <button
                        type="button"
                        disabled={isActing}
                        onClick={() =>
                          void handleColleagueResponse(req.id, "AFVIS")
                        }
                        className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl border border-red-300 bg-white px-4 py-2 text-sm font-semibold text-red-700 transition hover:bg-red-50 disabled:opacity-60"
                      >
                        <XCircle className="h-4 w-4" aria-hidden={true} />
                        Afvis
                      </button>
                    </div>
                  )}

                  {/* Requester Cancel Button */}
                  {canCancel && (
                    <div className="mt-3 border-t border-stone-100 pt-3">
                      <button
                        type="button"
                        disabled={isActing}
                        onClick={() => void handleCancelRequest(req.id)}
                        className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl border border-stone-300 bg-white px-4 py-2 text-xs font-semibold text-stone-700 transition hover:bg-stone-50 disabled:opacity-60"
                      >
                        <Ban className="h-3.5 w-3.5" aria-hidden={true} />
                        Annuller anmodning
                      </button>
                    </div>
                  )}
                </article>
              );
            })
          )}
        </section>
      )}

      {/* Manager Emergency Override Modal (US-11 / FR-012) */}
      <ComplianceWarningModal
        isOpen={overrideModal !== null}
        title="Regel- eller kompetencebrud ved vagtbytte"
        subtitle="Godkendelsen blev blokeret af arbejdstids- eller kompetencereglerne. Som butikschef kan du gennemføre en logget nød-override med skriftlig begrundelse, hvis reglerne tillader det."
        warnings={overrideModal?.warnings ?? []}
        canManagerOverride={isManager}
        submitting={overrideModal?.submitting ?? false}
        errorMessage={overrideModal?.errorDa ?? null}
        confirmLabel="Godkend med nød-override"
        onCancel={() => setOverrideModal(null)}
        onConfirmOverride={handleConfirmSwapOverride}
      />
    </div>
  );
}
