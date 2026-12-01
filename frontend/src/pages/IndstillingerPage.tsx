/**
 * Store settings & configurable opening hours editor (`US-04`, T044).
 *
 * - Butikschef edits store name, weekday opening hours (including closed weekdays &
 *   `closed_on_public_holidays`), supplement rates (+29/+52/+58 kr./t), and optional
 *   weekly wage budget via `PUT /api/v1/store-settings`.
 * - Butiksmedarbejder sees a clean read-only overview of store opening hours and shift types.
 */

import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  RefreshCw,
  Save,
  Store,
} from "lucide-react";
import {
  ApiError,
  fetchStoreSettings,
  updateStoreSettings,
} from "../api/client";
import type { StoreOpeningHour, StoreSettingsRead } from "../api/types";
import { useAuth } from "../context/AuthContext";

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

export function IndstillingerPage() {
  const { isManager } = useAuth();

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

  const loadSettings = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setLoadError(null);
    try {
      const data = await fetchStoreSettings(signal);
      hydrateForm(data);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setLoadError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke indlæse butiksindstillinger."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadSettings(controller.signal);
    return () => controller.abort();
  }, [loadSettings]);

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
      setSaveError("Tillægssatser skal være gyldige beløb på 0 DKK eller højere.");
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

  if (loading) {
    return (
      <div className="rounded-2xl border border-stone-200 bg-white p-10 text-center shadow-sm">
        <div className="mx-auto mb-3 h-7 w-7 animate-spin rounded-full border-2 border-brand-200 border-t-brand-800" />
        <p className="text-sm text-stone-600">Indlæser indstillinger…</p>
      </div>
    );
  }

  if (loadError || !settings) {
    return (
      <div
        role="alert"
        className="rounded-2xl border border-red-200 bg-red-50 p-5 text-red-900"
      >
        <div className="flex items-start gap-3">
          <AlertCircle className="mt-0.5 h-5 w-5 shrink-0" aria-hidden={true} />
          <div>
            <p className="text-sm font-semibold">
              Kunne ikke hente indstillinger
            </p>
            <p className="mt-1 text-sm">{loadError}</p>
            <button
              type="button"
              onClick={() => void loadSettings()}
              className="mt-3 inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-red-300 bg-white px-3.5 py-2 text-sm font-medium text-red-900 hover:bg-red-100"
            >
              <RefreshCw className="h-4 w-4" aria-hidden={true} />
              Prøv igen
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold text-stone-900">
          {isManager
            ? "Butiksindstillinger og åbningstider"
            : "Butikkens åbningstider og vagttyper"}
        </h2>
        <p className="mt-1 text-sm text-stone-600">
          {isManager
            ? "Åbningstider styrer automatisk bemandingshuller og nøglebærerkrav (første/sidste 30 min.) i vagtplanlæggeren."
            : "Oversigt over butikkens aktuelle åbningstider og farvekodede vagttyper."}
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
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden={true} />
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
    </div>
  );
}
