/**
 * User notification & quiet-mode preferences (US-16, T103) + store settings editor (US-04, T044).
 *
 * - All active users (both Butiksmedarbejder and Butikschef) manage personal quiet-mode
 *   preferences (`Slå gruppechat fra`, `Ro på fridage`, `Modtag kritiske vagtopdateringer`,
 *   `Aktivér enhedsnotifikationer` calling `PushManager.subscribe()` with the server VAPID key).
 * - Butikschef also edits store name, weekday opening hours (including closed weekdays &
 *   `closed_on_public_holidays`), supplement rates (+29/+52/+58 kr./t), and optional
 *   weekly wage budget via `PUT /api/v1/store-settings`.
 * - Butiksmedarbejder sees a clean read-only overview of store opening hours below their
 *   notification preferences.
 */

import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertCircle,
  Bell,
  BellOff,
  CheckCircle2,
  Clock,
  Lock,
  Monitor,
  Moon,
  Palette,
  RefreshCw,
  Save,
  Send,
  Smartphone,
  Store,
  Sun,
} from "lucide-react";
import {
  ApiError,
  fetchNotificationPreferences,
  fetchStoreSettings,
  fetchVapidPublicKey,
  registerPushSubscription,
  sendTestPushNotification,
  updateNotificationPreferences,
  updateStoreSettings,
} from "../api/client";
import type {
  NotificationPreferencesRead,
  NotificationPreferencesUpdate,
  StoreOpeningHour,
  StoreSettingsRead,
} from "../api/types";
import { ChecklistTemplateEditor } from "../components/ChecklistTemplateEditor";
import { useAuth } from "../context/AuthContext";
import {
  getStoredThemePreference,
  setThemePreference,
  type ThemePreference,
} from "../utils/theme";

const WEEKDAY_LABELS_DA = [
  "Mandag",
  "Tirsdag",
  "Onsdag",
  "Torsdag",
  "Fredag",
  "Lørdag",
  "Søndag",
];

function parseDecimalInput(raw: string): number {
  return Number(raw.trim().replace(",", "."));
}

function base64UrlToUint8Array(base64Url: string): Uint8Array<ArrayBuffer> {
  const padding = "=".repeat((4 - (base64Url.length % 4)) % 4);
  const base64 = (base64Url + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = window.atob(base64);
  const buffer = new ArrayBuffer(rawData.length);
  const bytes = new Uint8Array(buffer);
  for (let i = 0; i < rawData.length; i += 1) {
    bytes[i] = rawData.charCodeAt(i);
  }
  return bytes;
}

function arrayBufferToBase64Url(buffer: ArrayBuffer | null): string {
  if (!buffer) {
    return "";
  }
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.byteLength; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return window
    .btoa(binary)
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/g, "");
}

function isWebPushSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    "Notification" in window &&
    "serviceWorker" in navigator &&
    "PushManager" in window
  );
}

function isIosNonStandaloneBrowser(): boolean {
  if (typeof window === "undefined" || typeof navigator === "undefined") {
    return false;
  }
  const ua = navigator.userAgent || "";
  const isIos =
    /iPad|iPhone|iPod/.test(ua) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  if (!isIos) {
    return false;
  }
  const navWithStandalone = navigator as Navigator & { standalone?: boolean };
  const isStandalone =
    navWithStandalone.standalone === true ||
    window.matchMedia?.("(display-mode: standalone)")?.matches === true;
  return !isStandalone;
}

function describePushClientErrorDa(err: unknown): string {
  if (err instanceof ApiError) {
    return err.detail;
  }
  if (err instanceof DOMException) {
    if (err.name === "NotAllowedError") {
      return "Tilladelse til notifikationer blev afvist af browseren. Aktivér notifikationer for BodyShift i din enheds indstillinger og prøv igen.";
    }
    if (err.name === "InvalidStateError") {
      return "Et gammelt push-abonnement blokerede tilmeldingen. Prøv at klikke på 'Tilmeld denne enhed til push' igen.";
    }
    if (err.name === "AbortError") {
      return "Browserens push-tjeneste afbrød tilmeldingen. Tjek at siden kører over HTTPS og har internetforbindelse.";
    }
    if (err.message) {
      return `Kunne ikke aktivere enhedsnotifikationer (${err.name}: ${err.message}).`;
    }
  }
  if (err instanceof Error && err.message) {
    return `Kunne ikke aktivere enhedsnotifikationer: ${err.message}`;
  }
  return "Kunne ikke aktivere enhedsnotifikationer på denne enhed (kræver HTTPS eller localhost). Inde i appen virker alle notifikationer stadig.";
}

export function IndstillingerPage() {
  const { isManager } = useAuth();

  // Personal Theme Preference (T144, US-02 / US-16)
  const [themePref, setThemePref] = useState<ThemePreference>(() =>
    getStoredThemePreference()
  );

  // Personal Notification & Quiet-Mode Preferences (US-16, T103)
  const [notifPrefs, setNotifPrefs] =
    useState<NotificationPreferencesRead | null>(null);
  const [prefsLoading, setPrefsLoading] = useState(true);
  const [prefsSaving, setPrefsSaving] = useState(false);
  const [prefsError, setPrefsError] = useState<string | null>(null);
  const [prefsSuccess, setPrefsSuccess] = useState<string | null>(null);
  const [pushStatusDa, setPushStatusDa] = useState<string | null>(null);
  const [pushStatusVariant, setPushStatusVariant] = useState<
    "info" | "success" | "error"
  >("info");
  const [pushErrorDetails, setPushErrorDetails] = useState<string[]>([]);
  const [subscribingPush, setSubscribingPush] = useState(false);
  const [sendingTestPush, setSendingTestPush] = useState(false);

  // Store Settings (US-04, T044)
  const [settings, setSettings] = useState<StoreSettingsRead | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [storeName, setStoreName] = useState("");
  const [eveningRate, setEveningRate] = useState("29");
  const [saturdayRate, setSaturdayRate] = useState("52");
  const [sundayHolidayRate, setSundayHolidayRate] = useState("58");
  const [weeklyBudget, setWeeklyBudget] = useState("");
  const [openingHours, setOpeningHours] = useState<StoreOpeningHour[]>([]);

  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);

  const hydrateForm = (data: StoreSettingsRead) => {
    setSettings(data);
    setStoreName(data.store_name);
    setEveningRate(String(data.supplement_evening_dkk));
    setSaturdayRate(String(data.supplement_saturday_dkk));
    setSundayHolidayRate(String(data.supplement_sunday_holiday_dkk));
    setWeeklyBudget(
      data.weekly_wage_budget_dkk !== null
        ? String(data.weekly_wage_budget_dkk)
        : ""
    );
    setOpeningHours(
      [...data.opening_hours].sort((a, b) => a.weekday - b.weekday)
    );
  };

  const loadAll = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(isManager);
      setPrefsLoading(true);
      setLoadError(null);
      setPrefsError(null);

      const prefsPromise = fetchNotificationPreferences(signal);
      const storePromise = isManager ? fetchStoreSettings(signal) : null;

      const [prefsResult, storeResult] = await Promise.allSettled([
        prefsPromise,
        storePromise ?? Promise.resolve(null),
      ]);

      if (prefsResult.status === "fulfilled") {
        setNotifPrefs(prefsResult.value);
      } else if (
        !(
          prefsResult.reason instanceof DOMException &&
          prefsResult.reason.name === "AbortError"
        )
      ) {
        setPrefsError(
          prefsResult.reason instanceof ApiError
            ? prefsResult.reason.detail
            : "Kunne ikke indlæse dine notifikationsindstillinger."
        );
      }
      setPrefsLoading(false);

      if (isManager) {
        if (storeResult.status === "fulfilled" && storeResult.value) {
          hydrateForm(storeResult.value);
        } else if (
          storeResult.status === "rejected" &&
          !(
            storeResult.reason instanceof DOMException &&
            storeResult.reason.name === "AbortError"
          )
        ) {
          setLoadError(
            storeResult.reason instanceof ApiError
              ? storeResult.reason.detail
              : "Kunne ikke indlæse butiksindstillinger."
          );
        }
      }
      setLoading(false);
    },
    [isManager]
  );

  const handleSelectTheme = (next: ThemePreference) => {
    setThemePref(next);
    setThemePreference(next);
  };

  useEffect(() => {
    const controller = new AbortController();
    void loadAll(controller.signal);
    return () => controller.abort();
  }, [loadAll]);

  const applyPreferencePatch = async (
    patch: NotificationPreferencesUpdate,
    successMessageDa: string
  ) => {
    if (!notifPrefs) {
      return;
    }
    const previous = notifPrefs;
    setNotifPrefs({ ...notifPrefs, ...patch });
    setPrefsSaving(true);
    setPrefsError(null);
    setPrefsSuccess(null);

    try {
      const updated = await updateNotificationPreferences(patch);
      setNotifPrefs(updated);
      setPrefsSuccess(successMessageDa);
    } catch (err) {
      setNotifPrefs(previous);
      setPrefsError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke gemme din notifikationsindstilling. Prøv igen."
      );
    } finally {
      setPrefsSaving(false);
    }
  };

  const subscribeDeviceToWebPush = async (
    options?: { ensurePreferenceEnabled?: boolean }
  ): Promise<boolean> => {
    setPushErrorDetails([]);

    if (typeof window !== "undefined" && window.isSecureContext === false) {
      setPushStatusVariant("error");
      setPushStatusDa(
        "Enhedsnotifikationer kræver en sikker HTTPS-forbindelse (eller localhost). Åbn BodyShift over HTTPS på din telefon og prøv igen."
      );
      return false;
    }

    if (!isWebPushSupported()) {
      setPushStatusVariant("error");
      if (isIosNonStandaloneBrowser()) {
        setPushStatusDa(
          "På iPhone/iPad kræver push-notifikationer, at du først installerer BodyShift på hjemmeskærmen (Del → Føj til hjemmeskærm) og åbner appen derfra over HTTPS."
        );
      } else {
        setPushStatusDa(
          "Denne browser understøtter ikke enhedsnotifikationer (W3C Web Push). Du modtager stadig alle notifikationer i appens notifikationsklokke."
        );
      }
      return false;
    }

    if (window.Notification.permission === "denied") {
      setPushStatusVariant("error");
      setPushStatusDa(
        "Enhedsnotifikationer er blokeret i din browser. Tillad notifikationer i browserens/telefonens indstillinger for at aktivere pop-ups – dine beskeder gemmes fortsat i appen."
      );
      return false;
    }

    setSubscribingPush(true);
    setPushStatusDa(null);
    setPrefsError(null);

    try {
      const permission =
        window.Notification.permission === "granted"
          ? "granted"
          : await window.Notification.requestPermission();

      if (permission !== "granted") {
        setPushStatusVariant("error");
        setPushStatusDa(
          "Tilladelse til enhedsnotifikationer blev ikke givet. Du modtager stadig alle beskeder inde i BodyShift."
        );
        return false;
      }

      const existingReg = await navigator.serviceWorker.getRegistration("/");
      if (!existingReg) {
        await navigator.serviceWorker.register("/sw.js");
      }
      const registration = await navigator.serviceWorker.ready;

      const { vapid_public_key } = await fetchVapidPublicKey();
      const applicationServerKey = base64UrlToUint8Array(vapid_public_key);

      let subscription = await registration.pushManager.getSubscription();
      let renewedStaleSubscription = false;

      if (subscription) {
        const existingKey = arrayBufferToBase64Url(
          subscription.options?.applicationServerKey ?? null
        );
        if (!existingKey || existingKey !== vapid_public_key) {
          await subscription.unsubscribe();
          subscription = null;
          renewedStaleSubscription = true;
        }
      }

      if (!subscription) {
        try {
          subscription = await registration.pushManager.subscribe({
            userVisibleOnly: true,
            applicationServerKey,
          });
        } catch (subErr) {
          // If browser still holds a subscription tied to an older VAPID key, unsubscribe and retry once.
          const stale = await registration.pushManager.getSubscription();
          if (stale) {
            await stale.unsubscribe();
            renewedStaleSubscription = true;
            subscription = await registration.pushManager.subscribe({
              userVisibleOnly: true,
              applicationServerKey,
            });
          } else {
            throw subErr;
          }
        }
      }

      const p256dh = arrayBufferToBase64Url(subscription.getKey("p256dh"));
      const auth = arrayBufferToBase64Url(subscription.getKey("auth"));
      if (!subscription.endpoint || !p256dh || !auth) {
        setPushStatusVariant("error");
        setPushStatusDa(
          "Browseren returnerede et ufuldstændigt push-abonnement. Prøv igen på HTTPS eller localhost."
        );
        return false;
      }

      await registerPushSubscription({
        endpoint: subscription.endpoint,
        p256dh_key: p256dh,
        auth_key: auth,
      });

      if (
        options?.ensurePreferenceEnabled &&
        notifPrefs &&
        !notifPrefs.web_push_enabled
      ) {
        try {
          const updatedPrefs = await updateNotificationPreferences({
            web_push_enabled: true,
          });
          setNotifPrefs(updatedPrefs);
        } catch {
          // Subscription is already stored; user can still toggle manually if needed.
        }
      }

      setPushStatusVariant("success");
      setPushStatusDa(
        renewedStaleSubscription
          ? "Enhedens forældede push-abonnement blev fornyet med serverens aktuelle VAPID-nøgle. Tryk på 'Send test-notifikation' for at bekræfte."
          : "Denne enhed er tilmeldt enhedsnotifikationer (W3C Web Push). Tryk på 'Send test-notifikation' for at teste på din telefon."
      );
      return true;
    } catch (err) {
      setPushStatusVariant("error");
      setPushStatusDa(describePushClientErrorDa(err));
      return false;
    } finally {
      setSubscribingPush(false);
    }
  };

  const handleSendTestPush = async () => {
    setSendingTestPush(true);
    setPushStatusDa(null);
    setPushErrorDetails([]);
    setPrefsError(null);

    try {
      const result = await sendTestPushNotification();
      if (result.delivered_count > 0 && result.failed_count === 0) {
        setPushStatusVariant("success");
        setPushStatusDa(result.detail_da);
      } else {
        setPushStatusVariant("error");
        setPushStatusDa(result.detail_da);
        setPushErrorDetails(result.errors_da);
      }
    } catch (err) {
      setPushStatusVariant("error");
      setPushStatusDa(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke sende test-notifikation. Prøv igen om et øjeblik."
      );
    } finally {
      setSendingTestPush(false);
    }
  };

  const handleToggleWebPush = async (nextEnabled: boolean) => {
    if (!nextEnabled) {
      await applyPreferencePatch(
        { web_push_enabled: false },
        "Enhedsnotifikationer er slået fra. Dine notifikationer gemmes fortsat i notifikationsklokken."
      );
      return;
    }

    await applyPreferencePatch(
      { web_push_enabled: true },
      "Enhedsnotifikationer er aktiveret på din profil."
    );
    const subscribed = await subscribeDeviceToWebPush();
    if (!subscribed) {
      setPrefsSuccess(null);
    }
  };

  const updateHourRow = (
    weekday: number,
    patch: Partial<StoreOpeningHour>
  ) => {
    setOpeningHours((prev) =>
      prev.map((row) => (row.weekday === weekday ? { ...row, ...patch } : row))
    );
  };

  const handleSave = async (event: FormEvent) => {
    event.preventDefault();
    if (!isManager) {
      return;
    }
    setSaveError(null);
    setSaveSuccess(null);

    const evening = parseDecimalInput(eveningRate);
    const saturday = parseDecimalInput(saturdayRate);
    const sundayHoliday = parseDecimalInput(sundayHolidayRate);
    const budget = weeklyBudget.trim()
      ? parseDecimalInput(weeklyBudget)
      : null;

    if (storeName.trim().length < 2) {
      setSaveError("Butiksnavn skal indeholde mindst 2 tegn.");
      return;
    }
    if (
      !Number.isFinite(evening) ||
      evening < 0 ||
      !Number.isFinite(saturday) ||
      saturday < 0 ||
      !Number.isFinite(sundayHoliday) ||
      sundayHoliday < 0
    ) {
      setSaveError(
        "Tillægssatser skal være gyldige beløb på 0 DKK eller højere."
      );
      return;
    }
    if (budget !== null && (!Number.isFinite(budget) || budget < 0)) {
      setSaveError("Ugentligt lønbudget skal være 0 DKK eller højere.");
      return;
    }
    for (const row of openingHours) {
      if (row.closes_at <= row.opens_at) {
        setSaveError(
          `Lukketid skal være efter åbningstid for ${WEEKDAY_LABELS_DA[row.weekday]}.`
        );
        return;
      }
    }

    setSaving(true);
    try {
      const updated = await updateStoreSettings({
        store_name: storeName.trim(),
        supplement_evening_dkk: evening,
        supplement_saturday_dkk: saturday,
        supplement_sunday_holiday_dkk: sundayHoliday,
        weekly_wage_budget_dkk: budget,
        opening_hours: openingHours,
      });
      hydrateForm(updated);
      setSaveSuccess(
        "Butiksindstillinger og åbningstider er gemt. Bemandingshuller i planlæggeren opdateres automatisk."
      );
    } catch (err) {
      setSaveError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke gemme butiksindstillingerne. Prøv igen."
      );
    } finally {
      setSaving(false);
    }
  };

  if (prefsLoading && (!isManager || loading)) {
    return (
      <div className="rounded-2xl border border-stone-200 bg-white p-10 text-center shadow-sm">
        <div className="mx-auto mb-3 h-7 w-7 animate-spin rounded-full border-2 border-brand-200 border-t-brand-800" />
        <p className="text-sm text-stone-600">Indlæser indstillinger…</p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Personal Appearance / Light & Dark Theme (T144, FR-006) */}
      <section
        aria-label="Udseende og farvetema"
        className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm"
      >
        <div className="flex items-start gap-2.5">
          <Palette
            className="mt-0.5 h-5 w-5 shrink-0 text-brand-800"
            aria-hidden={true}
          />
          <div>
            <h2 className="text-base font-semibold text-stone-900">
              Udseende og farvetema
            </h2>
            <p className="mt-0.5 text-xs text-stone-600 sm:text-sm">
              Vælg mellem lyst tema, mørkt tema eller enhedens automatiske
              farveindstilling. Valget gemmes lokalt i din browser.
            </p>
          </div>
        </div>

        <div
          role="group"
          aria-label="Vælg farvetema"
          className="mt-4 grid grid-cols-1 gap-2.5 sm:grid-cols-3"
        >
          {(
            [
              {
                id: "system",
                label: "System",
                desc: "Følger din enhed",
                Icon: Monitor,
              },
              {
                id: "light",
                label: "Lyst tema",
                desc: "Lys baggrund",
                Icon: Sun,
              },
              {
                id: "dark",
                label: "Mørkt tema",
                desc: "Skånsomt i mørke",
                Icon: Moon,
              },
            ] as const
          ).map(({ id, label, desc, Icon }) => {
            const active = themePref === id;
            return (
              <button
                key={id}
                type="button"
                aria-pressed={active}
                onClick={() => handleSelectTheme(id)}
                className={[
                  "btn-tactile flex min-h-[56px] items-center gap-3 rounded-xl border px-4 py-3 text-left transition",
                  active
                    ? "border-brand-700 bg-brand-50 text-brand-900 ring-2 ring-brand-700/30"
                    : "border-stone-200 bg-stone-50/70 text-stone-800 hover:bg-stone-100",
                ].join(" ")}
              >
                <span
                  className={[
                    "inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg",
                    active
                      ? "bg-brand-900 text-white"
                      : "bg-white text-stone-700 border border-stone-200",
                  ].join(" ")}
                >
                  <Icon className="h-4 w-4" aria-hidden={true} />
                </span>
                <span className="min-w-0">
                  <span className="block text-sm font-semibold">{label}</span>
                  <span className="block text-xs text-stone-600">{desc}</span>
                </span>
              </button>
            );
          })}
        </div>
      </section>

      {/* Personal Notification & Quiet-Mode Preferences (US-16, FR-027, T103) */}
      <section
        aria-label="Notifikationer og fritidsro"
        className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm"
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <Bell
              className="mt-0.5 h-5 w-5 shrink-0 text-brand-800"
              aria-hidden={true}
            />
            <div>
              <h2 className="text-base font-semibold text-stone-900">
                Notifikationer &amp; fritidsro
              </h2>
              <p className="mt-0.5 text-xs text-stone-600 sm:text-sm">
                Styr hvornår du får enhedsnotifikationer (pop-ups). Undertrykte
                beskeder gemmes altid i notifikationsklokken, når du logger ind.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={subscribingPush || sendingTestPush || prefsLoading}
              onClick={() =>
                void subscribeDeviceToWebPush({ ensurePreferenceEnabled: true })
              }
              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-brand-200 bg-brand-50 px-3.5 py-2 text-xs font-semibold text-brand-900 transition hover:bg-brand-100 disabled:opacity-60 sm:text-sm"
            >
              <Smartphone className="h-4 w-4" aria-hidden={true} />
              {subscribingPush
                ? "Aktiverer enhed…"
                : "Tilmeld denne enhed til push"}
            </button>
            <button
              type="button"
              disabled={sendingTestPush || subscribingPush || prefsLoading}
              onClick={() => void handleSendTestPush()}
              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-xs font-semibold text-stone-800 transition hover:bg-stone-100 disabled:opacity-60 sm:text-sm"
            >
              <Send className="h-4 w-4" aria-hidden={true} />
              {sendingTestPush
                ? "Sender test…"
                : "Send test-notifikation"}
            </button>
          </div>
        </div>

        {prefsSuccess && (
          <div
            role="status"
            className="mt-4 flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-950 sm:text-sm"
          >
            <CheckCircle2
              className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700"
              aria-hidden={true}
            />
            <span>{prefsSuccess}</span>
          </div>
        )}

        {pushStatusDa && (
          <div
            role={pushStatusVariant === "error" ? "alert" : "status"}
            className={[
              "mt-3 flex items-start gap-2 rounded-xl border px-3.5 py-2.5 text-xs sm:text-sm",
              pushStatusVariant === "error"
                ? "border-red-200 bg-red-50 text-red-900"
                : pushStatusVariant === "success"
                  ? "border-emerald-200 bg-emerald-50 text-emerald-950"
                  : "border-sky-200 bg-sky-50 text-sky-950",
            ].join(" ")}
          >
            {pushStatusVariant === "error" ? (
              <AlertCircle
                className="mt-0.5 h-4 w-4 shrink-0 text-red-700"
                aria-hidden={true}
              />
            ) : pushStatusVariant === "success" ? (
              <CheckCircle2
                className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700"
                aria-hidden={true}
              />
            ) : (
              <Smartphone
                className="mt-0.5 h-4 w-4 shrink-0 text-sky-700"
                aria-hidden={true}
              />
            )}
            <div className="min-w-0 space-y-1">
              <p>{pushStatusDa}</p>
              {pushErrorDetails.length > 0 && (
                <ul className="list-disc space-y-0.5 pl-4 text-xs">
                  {pushErrorDetails.map((detail, idx) => (
                    <li key={idx}>{detail}</li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}

        {prefsError && (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-900 sm:text-sm"
          >
            <AlertCircle
              className="mt-0.5 h-4 w-4 shrink-0 text-red-700"
              aria-hidden={true}
            />
            <span>{prefsError}</span>
          </div>
        )}

        {prefsLoading || !notifPrefs ? (
          <div className="mt-4 space-y-2.5" aria-busy="true">
            {[1, 2, 3, 4].map((idx) => (
              <div
                key={idx}
                className="h-14 animate-pulse rounded-xl bg-stone-100"
              />
            ))}
          </div>
        ) : (
          <div className="mt-4 divide-y divide-stone-100 rounded-xl border border-stone-200 bg-stone-50/50">
            <label className="flex min-h-[60px] cursor-pointer items-center justify-between gap-4 px-4 py-3">
              <div className="min-w-0">
                <p className="flex items-center gap-1.5 text-sm font-semibold text-stone-900">
                  <BellOff
                    className="h-4 w-4 text-stone-600"
                    aria-hidden={true}
                  />
                  Slå gruppechat fra
                </p>
                <p className="mt-0.5 text-xs text-stone-600">
                  Ingen push-notifikationer fra fælles butiksgruppechat.
                </p>
              </div>
              <input
                type="checkbox"
                disabled={prefsSaving}
                checked={notifPrefs.mute_group_chat}
                onChange={(e) =>
                  void applyPreferencePatch(
                    { mute_group_chat: e.target.checked },
                    e.target.checked
                      ? "Gruppechat-notifikationer er slået fra."
                      : "Gruppechat-notifikationer er slået til."
                  )
                }
                className="h-5 w-5 shrink-0 rounded border-stone-300 text-brand-800 focus:ring-brand-700"
              />
            </label>

            <label className="flex min-h-[60px] cursor-pointer items-center justify-between gap-4 px-4 py-3">
              <div className="min-w-0">
                <p className="text-sm font-semibold text-stone-900">
                  Ro på fridage
                </p>
                <p className="mt-0.5 text-xs text-stone-600">
                  Undertrykker gruppechat, direkte beskeder og
                  time-/lønpåmindelser på dage uden planlagt vagt.
                </p>
              </div>
              <input
                type="checkbox"
                disabled={prefsSaving}
                checked={notifPrefs.quiet_on_days_off}
                onChange={(e) =>
                  void applyPreferencePatch(
                    { quiet_on_days_off: e.target.checked },
                    e.target.checked
                      ? "Ro på fridage er aktiveret."
                      : "Ro på fridage er slået fra."
                  )
                }
                className="h-5 w-5 shrink-0 rounded border-stone-300 text-brand-800 focus:ring-brand-700"
              />
            </label>

            <div className="flex min-h-[60px] items-center justify-between gap-4 px-4 py-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-sm font-semibold text-stone-900">
                    Modtag kritiske vagtopdateringer
                  </p>
                  <span className="inline-flex items-center gap-1 rounded-full border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-900">
                    <Lock className="h-3 w-3" aria-hidden={true} />
                    Altid slået til
                  </span>
                </div>
                <p className="mt-0.5 text-xs text-stone-600">
                  Leverer akutte vagtændringer, vagtbytte/sygdom og officielle
                  driftsopslag selv på fridage. Kan ikke slås fra af
                  driftsmæssige hensyn.
                </p>
              </div>
              <input
                type="checkbox"
                checked={true}
                disabled
                aria-disabled="true"
                aria-label="Modtag kritiske vagtopdateringer (altid slået til)"
                className="h-5 w-5 shrink-0 cursor-not-allowed rounded border-stone-300 text-brand-800 opacity-75"
              />
            </div>

            <label className="flex min-h-[60px] cursor-pointer items-center justify-between gap-4 px-4 py-3">
              <div className="min-w-0">
                <p className="text-sm font-semibold text-stone-900">
                  Aktivér enhedsnotifikationer
                </p>
                <p className="mt-0.5 text-xs text-stone-600">
                  Viser pop-up-notifikationer på din mobil eller computer, selv
                  når BodyShift er lukket.
                </p>
              </div>
              <input
                type="checkbox"
                disabled={prefsSaving || subscribingPush}
                checked={notifPrefs.web_push_enabled}
                onChange={(e) => void handleToggleWebPush(e.target.checked)}
                className="h-5 w-5 shrink-0 rounded border-stone-300 text-brand-800 focus:ring-brand-700"
              />
            </label>
          </div>
        )}
      </section>

      {/* Store Settings & Opening Hours — strictly Butikschef only (FR-006, T144) */}
      {isManager &&
        (loading ? (
          <div className="rounded-2xl border border-stone-200 bg-white p-8 text-center shadow-sm">
            <div className="mx-auto mb-3 h-6 w-6 animate-spin rounded-full border-2 border-brand-200 border-t-brand-800" />
            <p className="text-sm text-stone-600">
              Indlæser butiksindstillinger…
            </p>
          </div>
        ) : loadError || !settings ? (
          <div
            role="alert"
            className="rounded-2xl border border-red-200 bg-red-50 p-5 text-red-900"
          >
            <div className="flex items-start gap-3">
              <AlertCircle
                className="mt-0.5 h-5 w-5 shrink-0"
                aria-hidden={true}
              />
              <div>
                <p className="text-sm font-semibold">
                  Kunne ikke hente butiksindstillinger
                </p>
                <p className="mt-1 text-sm">{loadError}</p>
                <button
                  type="button"
                  onClick={() => void loadAll()}
                  className="mt-3 inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-red-300 bg-white px-3.5 py-2 text-sm font-medium text-red-900 hover:bg-red-100"
                >
                  <RefreshCw className="h-4 w-4" aria-hidden={true} />
                  Prøv igen
                </button>
              </div>
            </div>
          </div>
        ) : (
          <>
            <div>
              <h2 className="text-xl font-semibold text-stone-900">
                Butiksindstillinger og åbningstider
              </h2>
              <p className="mt-1 text-sm text-stone-600">
                Åbningstider styrer automatisk bemandingshuller, åbne-/lukkevagtstider og nøglebærerkrav (første/sidste 30 min.) i vagtplanlæggeren.
              </p>
            </div>

          {saveSuccess && (
            <div
              role="status"
              className="flex items-start gap-2.5 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-950"
            >
              <CheckCircle2
                className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700"
                aria-hidden={true}
              />
              <span>{saveSuccess}</span>
            </div>
          )}

          {saveError && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-2xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-900"
            >
              <AlertCircle
                className="mt-0.5 h-4 w-4 shrink-0"
                aria-hidden={true}
              />
              <span>{saveError}</span>
            </div>
          )}

          <form onSubmit={handleSave} className="space-y-6">
            {/* Store Identity & Supplement Rates */}
            <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
              <div className="mb-4 flex items-center gap-2">
                <Store className="h-5 w-5 text-brand-800" aria-hidden={true} />
                <h3 className="text-base font-semibold text-stone-900">
                  Butik og tillægssatser
                </h3>
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div className="sm:col-span-2">
                  <label
                    htmlFor="store-name"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Butiksnavn
                  </label>
                  <input
                    id="store-name"
                    type="text"
                    disabled={!isManager}
                    value={storeName}
                    onChange={(e) => setStoreName(e.target.value)}
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3.5 text-sm text-stone-900 disabled:bg-stone-50 disabled:text-stone-600 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  />
                </div>

                {isManager && (
                  <>
                    <div>
                      <label
                        htmlFor="supp-evening"
                        className="block text-sm font-medium text-stone-800"
                      >
                        Aftentillæg efter kl. 18:00 (kr./t)
                      </label>
                      <input
                        id="supp-evening"
                        type="text"
                        inputMode="decimal"
                        value={eveningRate}
                        onChange={(e) => setEveningRate(e.target.value)}
                        className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3.5 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                      />
                    </div>

                    <div>
                      <label
                        htmlFor="supp-sat"
                        className="block text-sm font-medium text-stone-800"
                      >
                        Lørdagstillæg efter kl. 15:00 (kr./t)
                      </label>
                      <input
                        id="supp-sat"
                        type="text"
                        inputMode="decimal"
                        value={saturdayRate}
                        onChange={(e) => setSaturdayRate(e.target.value)}
                        className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3.5 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                      />
                    </div>

                    <div>
                      <label
                        htmlFor="supp-sun"
                        className="block text-sm font-medium text-stone-800"
                      >
                        Søn- og helligdagstillæg (kr./t)
                      </label>
                      <input
                        id="supp-sun"
                        type="text"
                        inputMode="decimal"
                        value={sundayHolidayRate}
                        onChange={(e) => setSundayHolidayRate(e.target.value)}
                        className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3.5 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                      />
                    </div>

                    <div>
                      <label
                        htmlFor="weekly-budget"
                        className="block text-sm font-medium text-stone-800"
                      >
                        Ugentligt lønbudget i DKK (valgfrit)
                      </label>
                      <input
                        id="weekly-budget"
                        type="text"
                        inputMode="decimal"
                        value={weeklyBudget}
                        onChange={(e) => setWeeklyBudget(e.target.value)}
                        placeholder="Fx 28000"
                        className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3.5 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                      />
                    </div>
                  </>
                )}
              </div>
            </section>

            {/* Opening Hours */}
            <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
              <div className="mb-4 flex items-center gap-2">
                <Clock className="h-5 w-5 text-brand-800" aria-hidden={true} />
                <h3 className="text-base font-semibold text-stone-900">
                  Åbningstider ({settings.timezone})
                </h3>
              </div>
              <p className="mb-4 text-xs text-stone-600">
                Nytårsaftensdag (31. dec.) har automatisk reduceret åbningstid
                10:00–14:00, mens danske helligdage, Grundlovsdag (5. jun.) og
                Juleaftensdag (24. dec.) følger indstillingen{" "}
                <em>Lukket på helligdage</em>.
              </p>

              <div className="space-y-3">
                {openingHours.map((row) => (
                  <div
                    key={row.weekday}
                    className="flex flex-col gap-3 rounded-xl border border-stone-200 bg-stone-50/70 p-3.5 md:flex-row md:items-center md:justify-between"
                  >
                    <div className="flex items-center justify-between gap-3 md:w-44">
                      <span className="text-sm font-semibold text-stone-900">
                        {WEEKDAY_LABELS_DA[row.weekday]}
                      </span>
                      <label className="inline-flex min-h-[36px] cursor-pointer items-center gap-2 text-xs font-medium text-stone-700">
                        <input
                          type="checkbox"
                          disabled={!isManager}
                          checked={row.is_open}
                          onChange={(e) =>
                            updateHourRow(row.weekday, {
                              is_open: e.target.checked,
                            })
                          }
                          className="h-4 w-4 rounded border-stone-300 text-brand-800 focus:ring-brand-700"
                        />
                        {row.is_open ? "Åben" : "Lukket"}
                      </label>
                    </div>

                    <div className="flex flex-wrap items-center gap-3">
                      <div className="flex items-center gap-2">
                        <label
                          htmlFor={`open-${row.weekday}`}
                          className="text-xs text-stone-600"
                        >
                          Åbner
                        </label>
                        <input
                          id={`open-${row.weekday}`}
                          type="time"
                          disabled={!isManager || !row.is_open}
                          value={row.opens_at}
                          onChange={(e) =>
                            updateHourRow(row.weekday, {
                              opens_at: e.target.value,
                            })
                          }
                          className="min-h-[40px] rounded-lg border border-stone-300 bg-white px-2.5 text-sm text-stone-900 disabled:bg-stone-100 disabled:text-stone-400"
                        />
                      </div>
                      <div className="flex items-center gap-2">
                        <label
                          htmlFor={`close-${row.weekday}`}
                          className="text-xs text-stone-600"
                        >
                          Lukker
                        </label>
                        <input
                          id={`close-${row.weekday}`}
                          type="time"
                          disabled={!isManager || !row.is_open}
                          value={row.closes_at}
                          onChange={(e) =>
                            updateHourRow(row.weekday, {
                              closes_at: e.target.value,
                            })
                          }
                          className="min-h-[40px] rounded-lg border border-stone-300 bg-white px-2.5 text-sm text-stone-900 disabled:bg-stone-100 disabled:text-stone-400"
                        />
                      </div>

                      <label className="inline-flex min-h-[36px] cursor-pointer items-center gap-2 text-xs text-stone-700">
                        <input
                          type="checkbox"
                          disabled={!isManager}
                          checked={row.closed_on_public_holidays}
                          onChange={(e) =>
                            updateHourRow(row.weekday, {
                              closed_on_public_holidays: e.target.checked,
                            })
                          }
                          className="h-4 w-4 rounded border-stone-300 text-brand-800 focus:ring-brand-700"
                        />
                        Lukket på helligdage
                      </label>
                    </div>
                  </div>
                ))}
              </div>
            </section>

            {isManager && (
              <div className="flex justify-end">
                <button
                  type="submit"
                  disabled={saving}
                  className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-xl bg-brand-900 px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-800 disabled:opacity-60"
                >
                  <Save className="h-4 w-4" aria-hidden={true} />
                  {saving ? "Gemmer…" : "Gem butiksindstillinger"}
                </button>
              </div>
            )}
          </form>

          {isManager && settings && (
            <ChecklistTemplateEditor shiftTypes={settings.shift_types} />
          )}
        </>
      ))}
    </div>
  );
}
