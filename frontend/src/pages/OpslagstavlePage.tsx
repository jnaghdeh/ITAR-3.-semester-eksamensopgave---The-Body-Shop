/**
 * Dedicated Danish operations announcement board (`US-15`, T097, FR-025).
 *
 * Implements:
 * - Clean, noise-free official store announcements separated from daily chat.
 * - Audience-targeted publishing for Butikschef (`ALL`, `AABNE_LUKKEANSVARLIG`,
 *   `ERFAREN`, `NYANSAT`) preserving unsaved form state on 503/network errors.
 * - Explicit *"Markér som læst"* button recording idempotent read receipts.
 * - Expandable *Læst / Mangler at læse* manager roster (including historical
 *   receipts of deactivated employees while excluding them from unread counts).
 * - Live WebSocket refresh on `announcement.published`.
 * - Non-colour-only badges & >=44px mobile touch targets (CHK016).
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
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  KeyRound,
  Megaphone,
  Plus,
  RefreshCw,
  Send,
  ShieldCheck,
  Sprout,
  Users,
  X,
} from "lucide-react";
import {
  ApiError,
  createAnnouncement,
  fetchAnnouncements,
  markAnnouncementRead,
} from "../api/client";
import type {
  AnnouncementRead,
  AnnouncementTargetAudience,
  Competency,
} from "../api/types";
import { useAuth } from "../context/AuthContext";
import { useNotifications } from "../context/NotificationContext";

type ReadFilter = "ALL" | "UNREAD";

interface AudienceMeta {
  value: AnnouncementTargetAudience;
  label: string;
  shortLabel: string;
  description: string;
  badgeClass: string;
  Icon: ComponentType<{ className?: string; "aria-hidden"?: boolean }>;
}

const AUDIENCE_OPTIONS: AudienceMeta[] = [
  {
    value: "ALL",
    label: "Alle ansatte",
    shortLabel: "Alle ansatte",
    description: "Sendes til hele butiksteamet i Frederiksberg Centret.",
    badgeClass: "border-brand-200 bg-brand-50 text-brand-900",
    Icon: Users,
  },
  {
    value: "AABNE_LUKKEANSVARLIG",
    label: "Åbne-/lukkeansvarlige",
    shortLabel: "Åbne-/lukkeansvarlig",
    description: "Kun synligt for nøglebærere med åbne-/lukkeansvar.",
    badgeClass: "border-amber-200 bg-amber-50 text-amber-900",
    Icon: KeyRound,
  },
  {
    value: "ERFAREN",
    label: "Erfarne medarbejdere",
    shortLabel: "Erfaren",
    description: "Kun synligt for medarbejdere med kompetencen Erfaren.",
    badgeClass: "border-emerald-200 bg-emerald-50 text-emerald-900",
    Icon: ShieldCheck,
  },
  {
    value: "NYANSAT",
    label: "Nyansatte",
    shortLabel: "Nyansat",
    description: "Kun synligt for nye medarbejdere under oplæring.",
    badgeClass: "border-sky-200 bg-sky-50 text-sky-900",
    Icon: Sprout,
  },
];

const AUDIENCE_MAP: Record<AnnouncementTargetAudience, AudienceMeta> =
  Object.fromEntries(AUDIENCE_OPTIONS.map((opt) => [opt.value, opt])) as Record<
    AnnouncementTargetAudience,
    AudienceMeta
  >;

function formatDanishDateTime(iso: string): string {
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

function competencyLabelDa(comp: Competency): string {
  switch (comp) {
    case "AABNE_LUKKEANSVARLIG":
      return "Åbne-/lukkeansvarlig";
    case "ERFAREN":
      return "Erfaren";
    case "NYANSAT":
      return "Nyansat";
  }
}

export function OpslagstavlePage() {
  const { isManager } = useAuth();
  const { subscribeWsEvent, pushToast, refreshNavBadges } = useNotifications();

  const [announcements, setAnnouncements] = useState<AnnouncementRead[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [readFilter, setReadFilter] = useState<ReadFilter>("ALL");
  const [audienceFilter, setAudienceFilter] = useState<
    "ALL_GROUPS" | AnnouncementTargetAudience
  >("ALL_GROUPS");
  const [expandedRosterIds, setExpandedRosterIds] = useState<
    Record<string, boolean>
  >({});
  const [markingIds, setMarkingIds] = useState<Record<string, boolean>>({});
  const [actionError, setActionError] = useState<string | null>(null);

  // Manager composer state (preserved across 503/network errors per CHK034)
  const [composerOpen, setComposerOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [targetAudience, setTargetAudience] =
    useState<AnnouncementTargetAudience>("ALL");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const loadAnnouncements = useCallback(async (signal?: AbortSignal) => {
    setIsLoading(true);
    setLoadError(null);
    try {
      const items = await fetchAnnouncements(signal);
      setAnnouncements(items);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setLoadError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke hente driftsopslag. Prøv igen om et øjeblik."
      );
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadAnnouncements(controller.signal);
    return () => {
      controller.abort();
    };
  }, [loadAnnouncements]);

  // Live refresh when a new announcement is published over WebSocket
  useEffect(() => {
    return subscribeWsEvent((envelope) => {
      if (envelope.event === "announcement.published") {
        void loadAnnouncements();
      }
    });
  }, [subscribeWsEvent, loadAnnouncements]);

  const unreadForMeCount = useMemo(
    () => announcements.filter((item) => !item.is_read_by_me).length,
    [announcements]
  );

  const filteredAnnouncements = useMemo(() => {
    return announcements.filter((item) => {
      if (readFilter === "UNREAD" && item.is_read_by_me) {
        return false;
      }
      if (
        isManager &&
        audienceFilter !== "ALL_GROUPS" &&
        item.target_audience !== audienceFilter
      ) {
        return false;
      }
      return true;
    });
  }, [announcements, readFilter, audienceFilter, isManager]);

  const toggleRoster = (announcementId: string) => {
    setExpandedRosterIds((prev) => ({
      ...prev,
      [announcementId]: !prev[announcementId],
    }));
  };

  const handlePublish = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);

    const cleanedTitle = title.trim();
    const cleanedBody = body.trim();
    if (!cleanedTitle) {
      setFormError("Indtast venligst en overskrift til driftsopslaget.");
      return;
    }
    if (!cleanedBody) {
      setFormError("Indtast venligst beskedteksten til driftsopslaget.");
      return;
    }

    setIsSubmitting(true);
    try {
      const created = await createAnnouncement({
        title: cleanedTitle,
        body: cleanedBody,
        target_audience: targetAudience,
      });
      setAnnouncements((prev) => [
        created,
        ...prev.filter((item) => item.id !== created.id),
      ]);
      setExpandedRosterIds((prev) => ({ ...prev, [created.id]: true }));
      setTitle("");
      setBody("");
      setTargetAudience("ALL");
      setComposerOpen(false);
      pushToast({
        titleDa: "Driftsopslag udgivet",
        bodyDa: `"${created.title}" er nu publiceret til ${AUDIENCE_MAP[created.target_audience].label.toLowerCase()}.`,
        linkPath: null,
        variant: "success",
      });
    } catch (err) {
      // Preserve unsaved form text on 503/network/validation failure
      setFormError(
        err instanceof ApiError
          ? err.detail
          : "Driftsopslaget kunne ikke udgives. Din tekst er bevaret – prøv igen."
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleMarkAsRead = async (announcementId: string) => {
    setActionError(null);
    setMarkingIds((prev) => ({ ...prev, [announcementId]: true }));
    try {
      const updated = await markAnnouncementRead(announcementId);
      setAnnouncements((prev) =>
        prev.map((item) => (item.id === updated.id ? updated : item))
      );
      void refreshNavBadges();
      pushToast({
        titleDa: "Læsekvittering registreret",
        bodyDa: `Du har markeret "${updated.title}" som læst.`,
        linkPath: null,
        variant: "success",
      });
    } catch (err) {
      setActionError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke registrere læsekvittering. Prøv igen."
      );
    } finally {
      setMarkingIds((prev) => ({ ...prev, [announcementId]: false }));
    }
  };

  return (
    <div className="space-y-6">
      {/* Header & Summary */}
      <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-brand-200 bg-brand-50 px-3 py-1 text-xs font-semibold text-brand-900">
                <Megaphone className="h-3.5 w-3.5" aria-hidden={true} />
                Officiel opslagstavle
              </span>
              {unreadForMeCount > 0 ? (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-300 bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-900">
                  <Clock className="h-3.5 w-3.5" aria-hidden={true} />
                  {unreadForMeCount}{" "}
                  {unreadForMeCount === 1 ? "ulæst opslag" : "ulæste opslag"}
                </span>
              ) : (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-900">
                  <CheckCircle2 className="h-3.5 w-3.5" aria-hidden={true} />
                  Alle opslag er læst
                </span>
              )}
            </div>
            <h2 className="text-xl font-bold tracking-tight text-stone-900">
              Officielle driftsbeskeder
            </h2>
            <p className="text-sm text-stone-600">
              Vigtig information om kampagner, varelevering og butiksdrift –
              adskilt fra den daglige chat.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void loadAnnouncements()}
              disabled={isLoading}
              aria-label="Opdatér opslagstavle"
              className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-xl border border-stone-200 bg-white px-3.5 py-2 text-sm font-medium text-stone-700 transition hover:bg-stone-50 disabled:opacity-50"
            >
              <RefreshCw
                className={`h-4 w-4 ${isLoading ? "animate-spin" : ""}`}
                aria-hidden={true}
              />
              Opdatér
            </button>

            {isManager && (
              <button
                type="button"
                onClick={() => {
                  setComposerOpen((prev) => !prev);
                  setFormError(null);
                }}
                aria-expanded={composerOpen}
                className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-xl bg-brand-800 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-900"
              >
                {composerOpen ? (
                  <>
                    <X className="h-4 w-4" aria-hidden={true} />
                    Luk formular
                  </>
                ) : (
                  <>
                    <Plus className="h-4 w-4" aria-hidden={true} />
                    Nyt driftsopslag
                  </>
                )}
              </button>
            )}
          </div>
        </div>

        {/* Filter Controls */}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-stone-100 pt-4">
          <div
            role="tablist"
            aria-label="Filtrér efter læsestatus"
            className="inline-flex rounded-xl bg-stone-100 p-1"
          >
            <button
              type="button"
              role="tab"
              aria-selected={readFilter === "ALL"}
              onClick={() => setReadFilter("ALL")}
              className={`min-h-[38px] rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                readFilter === "ALL"
                  ? "bg-white text-brand-900 shadow-sm"
                  : "text-stone-600 hover:text-stone-900"
              }`}
            >
              Alle ({announcements.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={readFilter === "UNREAD"}
              onClick={() => setReadFilter("UNREAD")}
              className={`min-h-[38px] rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                readFilter === "UNREAD"
                  ? "bg-white text-brand-900 shadow-sm"
                  : "text-stone-600 hover:text-stone-900"
              }`}
            >
              Ulæste ({unreadForMeCount})
            </button>
          </div>

          {isManager && (
            <div className="flex items-center gap-2">
              <label
                htmlFor="announcement-audience-filter"
                className="text-xs font-medium text-stone-600"
              >
                Målgruppe:
              </label>
              <select
                id="announcement-audience-filter"
                value={audienceFilter}
                onChange={(e) =>
                  setAudienceFilter(
                    e.target.value as "ALL_GROUPS" | AnnouncementTargetAudience
                  )
                }
                className="min-h-[40px] rounded-xl border border-stone-200 bg-white px-3 py-1.5 text-xs font-medium text-stone-800 focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-200"
              >
                <option value="ALL_GROUPS">Alle målgrupper</option>
                {AUDIENCE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>
      </section>

      {/* Manager New Announcement Composer */}
      {isManager && composerOpen && (
        <section
          aria-label="Opret nyt driftsopslag"
          className="rounded-2xl border border-brand-200 bg-white p-5 shadow-sm"
        >
          <div className="mb-4 flex items-center justify-between gap-2">
            <div>
              <h3 className="text-base font-semibold text-stone-900">
                Udgiv officielt driftsopslag
              </h3>
              <p className="text-xs text-stone-600">
                Modtagerne får straks en notifikation og kan kvittere med
                &ldquo;Markér som læst&rdquo;.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setComposerOpen(false)}
              aria-label="Luk formular"
              className="inline-flex h-10 w-10 items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100"
            >
              <X className="h-4 w-4" aria-hidden={true} />
            </button>
          </div>

          {formError && (
            <div
              role="alert"
              className="mb-4 flex items-start gap-2.5 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900"
            >
              <AlertCircle
                className="mt-0.5 h-4 w-4 shrink-0 text-red-700"
                aria-hidden={true}
              />
              <span>{formError}</span>
            </div>
          )}

          <form onSubmit={(e) => void handlePublish(e)} className="space-y-4">
            <div>
              <label
                htmlFor="announcement-title"
                className="mb-1.5 block text-sm font-medium text-stone-800"
              >
                Overskrift
              </label>
              <input
                id="announcement-title"
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                maxLength={200}
                placeholder="Fx Kampagneopstilling eller varelevering fredag morgen"
                required
                className="min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm text-stone-900 placeholder:text-stone-400 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
              />
            </div>

            <fieldset>
              <legend className="mb-1.5 block text-sm font-medium text-stone-800">
                Vælg målgruppe
              </legend>
              <div className="grid gap-2.5 sm:grid-cols-2">
                {AUDIENCE_OPTIONS.map((opt) => {
                  const Icon = opt.Icon;
                  const selected = targetAudience === opt.value;
                  return (
                    <label
                      key={opt.value}
                      className={`flex min-h-[56px] cursor-pointer items-start gap-3 rounded-xl border p-3 transition ${
                        selected
                          ? "border-brand-700 bg-brand-50/70 ring-1 ring-brand-700"
                          : "border-stone-200 bg-white hover:border-stone-300 hover:bg-stone-50"
                      }`}
                    >
                      <input
                        type="radio"
                        name="target_audience"
                        value={opt.value}
                        checked={selected}
                        onChange={() => setTargetAudience(opt.value)}
                        className="mt-1 h-4 w-4 text-brand-800 focus:ring-brand-600"
                      />
                      <div className="min-w-0">
                        <span className="flex items-center gap-1.5 text-sm font-semibold text-stone-900">
                          <Icon
                            className="h-4 w-4 shrink-0 text-brand-800"
                            aria-hidden={true}
                          />
                          {opt.label}
                        </span>
                        <span className="mt-0.5 block text-xs text-stone-600">
                          {opt.description}
                        </span>
                      </div>
                    </label>
                  );
                })}
              </div>
            </fieldset>

            <div>
              <label
                htmlFor="announcement-body"
                className="mb-1.5 block text-sm font-medium text-stone-800"
              >
                Driftsbesked
              </label>
              <textarea
                id="announcement-body"
                rows={4}
                value={body}
                onChange={(e) => setBody(e.target.value)}
                maxLength={5000}
                placeholder="Skriv den officielle besked til teamet..."
                required
                className="w-full rounded-xl border border-stone-300 bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
              />
              <p className="mt-1 text-right text-xs text-stone-400">
                {body.length} / 5000 tegn
              </p>
            </div>

            <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setComposerOpen(false)}
                className="inline-flex min-h-[44px] items-center justify-center rounded-xl border border-stone-200 bg-white px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50"
              >
                Annullér
              </button>
              <button
                type="submit"
                disabled={isSubmitting}
                className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-xl bg-brand-800 px-5 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-900 disabled:opacity-60"
              >
                <Send className="h-4 w-4" aria-hidden={true} />
                {isSubmitting ? "Udgiver…" : "Udgiv driftsopslag"}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Error Banners */}
      {loadError && (
        <div
          role="alert"
          className="flex items-start justify-between gap-3 rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-900"
        >
          <div className="flex items-start gap-2.5">
            <AlertCircle
              className="mt-0.5 h-4 w-4 shrink-0 text-red-700"
              aria-hidden={true}
            />
            <span>{loadError}</span>
          </div>
          <button
            type="button"
            onClick={() => void loadAnnouncements()}
            className="shrink-0 rounded-lg bg-red-100 px-3 py-1.5 text-xs font-semibold text-red-900 hover:bg-red-200"
          >
            Prøv igen
          </button>
        </div>
      )}

      {actionError && (
        <div
          role="alert"
          className="flex items-start justify-between gap-3 rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-900"
        >
          <div className="flex items-start gap-2.5">
            <AlertCircle
              className="mt-0.5 h-4 w-4 shrink-0 text-red-700"
              aria-hidden={true}
            />
            <span>{actionError}</span>
          </div>
          <button
            type="button"
            onClick={() => setActionError(null)}
            aria-label="Luk fejlbesked"
            className="rounded-lg p-1 text-red-700 hover:bg-red-100"
          >
            <X className="h-4 w-4" aria-hidden={true} />
          </button>
        </div>
      )}

      {/* Announcement List */}
      {isLoading && announcements.length === 0 ? (
        <div className="space-y-4">
          {[1, 2].map((skeleton) => (
            <div
              key={skeleton}
              className="animate-pulse rounded-2xl border border-stone-200 bg-white p-5"
            >
              <div className="h-4 w-36 rounded bg-stone-200" />
              <div className="mt-3 h-5 w-2/3 rounded bg-stone-200" />
              <div className="mt-2 h-14 w-full rounded bg-stone-100" />
            </div>
          ))}
        </div>
      ) : filteredAnnouncements.length === 0 ? (
        <section className="rounded-2xl border border-dashed border-stone-300 bg-white p-10 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-stone-100 text-stone-500">
            <Megaphone className="h-6 w-6" aria-hidden={true} />
          </div>
          <h3 className="mt-4 text-base font-semibold text-stone-900">
            {readFilter === "UNREAD"
              ? "Ingen ulæste driftsopslag"
              : "Ingen driftsopslag endnu"}
          </h3>
          <p className="mx-auto mt-1.5 max-w-md text-sm text-stone-600">
            {readFilter === "UNREAD"
              ? "Du er helt opdateret – alle dine synlige driftsbeskeder er markeret som læst."
              : isManager
                ? "Udgiv et officielt driftsopslag for at informere hele teamet eller en bestemt kompetencegruppe."
                : "Når butikschefen udgiver officielle driftsbeskeder til dig eller hele teamet, vises de her."}
          </p>
          {readFilter === "UNREAD" && announcements.length > 0 && (
            <button
              type="button"
              onClick={() => setReadFilter("ALL")}
              className="mt-4 inline-flex min-h-[44px] items-center justify-center rounded-xl border border-stone-200 bg-white px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50"
            >
              Vis alle opslag
            </button>
          )}
        </section>
      ) : (
        <div className="space-y-4">
          {filteredAnnouncements.map((item) => {
            const audience = AUDIENCE_MAP[item.target_audience];
            const AudienceIcon = audience.Icon;
            const isExpanded = Boolean(expandedRosterIds[item.id]);
            const isMarking = Boolean(markingIds[item.id]);
            const readCount = item.read_by.length;
            const unreadCount = item.unread_by.length;
            const totalTracked = readCount + unreadCount;
            const progressPct =
              totalTracked > 0
                ? Math.round((readCount / totalTracked) * 100)
                : 100;

            return (
              <article
                key={item.id}
                aria-label={item.title}
                className={`rounded-2xl border bg-white p-5 shadow-sm transition ${
                  item.is_read_by_me
                    ? "border-stone-200"
                    : "border-l-4 border-stone-200 border-l-brand-700 bg-brand-50/15"
                }`}
              >
                {/* Card Top Badges & Meta */}
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold ${audience.badgeClass}`}
                    >
                      <AudienceIcon className="h-3.5 w-3.5" aria-hidden={true} />
                      {audience.label}
                    </span>

                    {item.is_read_by_me ? (
                      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-800">
                        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden={true} />
                        Læst
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-900">
                        <Clock className="h-3.5 w-3.5" aria-hidden={true} />
                        Ulæst
                      </span>
                    )}
                  </div>

                  <p className="text-xs text-stone-500">
                    <span className="font-medium text-stone-700">
                      {item.author_name}
                    </span>{" "}
                    · {formatDanishDateTime(item.created_at)}
                  </p>
                </div>

                {/* Title & Clean Body */}
                <h3 className="mt-3 text-lg font-semibold text-stone-900">
                  {item.title}
                </h3>
                <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-stone-700">
                  {item.body}
                </p>

                {/* Employee Explicit Read-Receipt Action */}
                <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-stone-100 pt-4">
                  {!item.is_read_by_me ? (
                    <button
                      type="button"
                      onClick={() => void handleMarkAsRead(item.id)}
                      disabled={isMarking}
                      className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-xl bg-brand-800 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-900 disabled:opacity-60"
                    >
                      <Check className="h-4 w-4" aria-hidden={true} />
                      {isMarking ? "Registrerer…" : "Markér som læst"}
                    </button>
                  ) : (
                    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-800">
                      <CheckCircle2 className="h-4 w-4" aria-hidden={true} />
                      Bekræftet som læst
                    </span>
                  )}

                  {/* Manager Read-Receipt Summary Toggle */}
                  {isManager && (
                    <button
                      type="button"
                      onClick={() => toggleRoster(item.id)}
                      aria-expanded={isExpanded}
                      className="inline-flex min-h-[44px] items-center gap-2 rounded-xl border border-stone-200 bg-stone-50 px-3.5 py-2 text-xs font-semibold text-stone-800 transition hover:bg-stone-100"
                    >
                      <span>
                        Læst: {readCount} · Mangler at læse: {unreadCount}
                      </span>
                      {isExpanded ? (
                        <ChevronUp className="h-4 w-4" aria-hidden={true} />
                      ) : (
                        <ChevronDown className="h-4 w-4" aria-hidden={true} />
                      )}
                    </button>
                  )}
                </div>

                {/* Expandable Manager Read / Unread Roster */}
                {isManager && isExpanded && (
                  <div className="mt-4 rounded-xl border border-stone-200 bg-stone-50/80 p-4">
                    <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                      <p className="text-xs font-semibold uppercase tracking-wide text-stone-600">
                        Læsekvitteringer ({audience.label})
                      </p>
                      <span className="text-xs font-medium text-stone-600">
                        {readCount} af {totalTracked} ({progressPct} %)
                      </span>
                    </div>

                    <div
                      aria-hidden={true}
                      className="mb-4 h-2 w-full overflow-hidden rounded-full bg-stone-200"
                    >
                      <div
                        className="h-full rounded-full bg-emerald-600 transition-all"
                        style={{ width: `${progressPct}%` }}
                      />
                    </div>

                    <div className="grid gap-4 md:grid-cols-2">
                      {/* Læst column */}
                      <div className="rounded-xl border border-emerald-200 bg-white p-3.5">
                        <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-emerald-800">
                          <CheckCircle2
                            className="h-4 w-4"
                            aria-hidden={true}
                          />
                          Læst ({readCount})
                        </h4>
                        {item.read_by.length === 0 ? (
                          <p className="mt-2.5 text-xs text-stone-500">
                            Ingen har markeret opslaget som læst endnu.
                          </p>
                        ) : (
                          <ul className="mt-2.5 divide-y divide-stone-100">
                            {item.read_by.map((receipt) => (
                              <li
                                key={receipt.employee.id}
                                className="flex items-start justify-between gap-2 py-2 first:pt-0 last:pb-0"
                              >
                                <div className="min-w-0">
                                  <p className="truncate text-sm font-medium text-stone-900">
                                    {receipt.employee.full_name}
                                    {!receipt.employee.is_active && (
                                      <span className="ml-1.5 rounded bg-stone-100 px-1.5 py-0.5 text-[11px] font-medium text-stone-600">
                                        Deaktiveret
                                      </span>
                                    )}
                                  </p>
                                  {receipt.employee.competencies.length > 0 && (
                                    <p className="truncate text-[11px] text-stone-500">
                                      {receipt.employee.competencies
                                        .map(competencyLabelDa)
                                        .join(" · ")}
                                    </p>
                                  )}
                                </div>
                                <span className="shrink-0 text-[11px] text-stone-500">
                                  {formatDanishDateTime(receipt.read_at)}
                                </span>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>

                      {/* Mangler at læse column */}
                      <div className="rounded-xl border border-amber-200 bg-white p-3.5">
                        <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-amber-900">
                          <Clock className="h-4 w-4" aria-hidden={true} />
                          Mangler at læse ({unreadCount})
                        </h4>
                        {item.unread_by.length === 0 ? (
                          <p className="mt-2.5 text-xs text-emerald-800">
                            Alle i målgruppen har læst opslaget.
                          </p>
                        ) : (
                          <ul className="mt-2.5 divide-y divide-stone-100">
                            {item.unread_by.map((emp) => (
                              <li
                                key={emp.id}
                                className="py-2 first:pt-0 last:pb-0"
                              >
                                <p className="truncate text-sm font-medium text-stone-900">
                                  {emp.full_name}
                                </p>
                                {emp.competencies.length > 0 && (
                                  <p className="truncate text-[11px] text-stone-500">
                                    {emp.competencies
                                      .map(competencyLabelDa)
                                      .join(" · ")}
                                  </p>
                                )}
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    </div>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
