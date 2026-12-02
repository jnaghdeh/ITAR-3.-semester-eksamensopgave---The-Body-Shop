/**
 * Reusable 1/2/4-week shift template controls (*Gem som skabelon* & *Anvend skabelon*)
 * for `PlanlaeggerPage` (`US-08`, T122, FR-016).
 */

import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Copy,
  Layers,
  Save,
  Trash2,
  X,
} from "lucide-react";
import {
  ApiError,
  applyTemplateToDraft,
  createTemplateFromSchedule,
  deleteTemplate,
  fetchTemplates,
} from "../api/client";
import type {
  ScheduleDetail,
  ShiftTemplateApplyResponse,
  ShiftTemplateRead,
  TemplateApplyMode,
} from "../api/types";

interface TemplateControlsPanelProps {
  detail: ScheduleDetail;
  onApplied: (result: ShiftTemplateApplyResponse, templateName: string) => void;
  onFeedback: (message: string) => void;
}

export function TemplateControlsPanel({
  detail,
  onApplied,
  onFeedback,
}: TemplateControlsPanelProps) {
  const [templates, setTemplates] = useState<ShiftTemplateRead[]>([]);
  const [loadingTemplates, setLoadingTemplates] = useState(false);

  // Save-as-template modal
  const [saveOpen, setSaveOpen] = useState(false);
  const [saveName, setSaveName] = useState("");
  const [saveWeeks, setSaveWeeks] = useState<1 | 2 | 4>(1);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  // Apply-template modal
  const [applyOpen, setApplyOpen] = useState(false);
  const [selectedTemplateId, setSelectedTemplateId] = useState("");
  const [applyStartDate, setApplyStartDate] = useState(detail.start_date);
  const [applyMode, setApplyMode] = useState<TemplateApplyMode>("merge");
  const [replaceConfirmed, setReplaceConfirmed] = useState(false);
  const [applyError, setApplyError] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const loadTemplates = useCallback(async (signal?: AbortSignal) => {
    setLoadingTemplates(true);
    try {
      const list = await fetchTemplates(signal);
      if (signal?.aborted) return;
      setTemplates(list);
      setSelectedTemplateId((prev) => {
        if (prev && list.some((t) => t.id === prev)) return prev;
        return list[0]?.id ?? "";
      });
    } catch {
      // Non-fatal in toolbar bootstrap; modal retries on open
    } finally {
      if (!signal?.aborted) setLoadingTemplates(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadTemplates(controller.signal);
    return () => controller.abort();
  }, [loadTemplates]);

  useEffect(() => {
    setApplyStartDate(detail.start_date);
  }, [detail.start_date, detail.id]);

  function openSaveModal() {
    setSaveName(`${detail.name} – skabelon`);
    setSaveWeeks(1);
    setSaveError(null);
    setSaveOpen(true);
  }

  function openApplyModal() {
    setApplyStartDate(detail.start_date);
    setApplyMode("merge");
    setReplaceConfirmed(false);
    setApplyError(null);
    setApplyOpen(true);
    void loadTemplates();
  }

  async function handleSaveTemplate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaveError(null);
    const trimmed = saveName.trim();
    if (trimmed.length < 2) {
      setSaveError("Skabelonnavn skal indeholde mindst 2 tegn.");
      return;
    }

    setSaving(true);
    try {
      const created = await createTemplateFromSchedule({
        name: trimmed,
        source_schedule_id: detail.id,
        weeks_count: saveWeeks,
      });
      setSaveOpen(false);
      await loadTemplates();
      onFeedback(
        `Vagtskabelonen “${created.name}” (${created.weeks_count} ${created.weeks_count === 1 ? "uge" : "uger"}, ${created.items.length} vagter) er gemt.`
      );
    } catch (err) {
      setSaveError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke gemme skabelonen. Prøv igen."
      );
    } finally {
      setSaving(false);
    }
  }

  async function handleApplyTemplate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setApplyError(null);

    if (!selectedTemplateId) {
      setApplyError("Vælg en gemt vagtskabelon først.");
      return;
    }
    if (applyMode === "replace" && !replaceConfirmed) {
      setApplyError(
        "Bekræft venligst, at eksisterende kladdevagter i datointervallet må erstattes."
      );
      return;
    }

    const chosen = templates.find((t) => t.id === selectedTemplateId);
    setApplying(true);
    try {
      const result = await applyTemplateToDraft(selectedTemplateId, {
        target_schedule_id: detail.id,
        start_date: applyStartDate,
        mode: applyMode,
      });
      setApplyOpen(false);
      onApplied(result, chosen?.name ?? "Skabelon");
    } catch (err) {
      setApplyError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke anvende skabelonen. Prøv igen."
      );
    } finally {
      setApplying(false);
    }
  }

  async function handleDeleteTemplate(templateId: string) {
    setDeletingId(templateId);
    setApplyError(null);
    try {
      await deleteTemplate(templateId);
      await loadTemplates();
    } catch (err) {
      setApplyError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke slette skabelonen."
      );
    } finally {
      setDeletingId(null);
    }
  }

  const isDraft = detail.status === "KLADDE";

  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={openSaveModal}
          disabled={detail.shifts.length === 0}
          title={
            detail.shifts.length === 0
              ? "Tilføj mindst én vagt, før vagtplanen kan gemmes som skabelon"
              : "Gem vagtplanens vagter som en 1-, 2- eller 4-ugers skabelon"
          }
          className="inline-flex min-h-[40px] items-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3 py-1.5 text-xs font-semibold text-stone-800 transition hover:bg-stone-50 disabled:opacity-50"
        >
          <Save className="h-3.5 w-3.5" aria-hidden={true} />
          Gem som skabelon
        </button>

        <button
          type="button"
          onClick={openApplyModal}
          disabled={!isDraft}
          title={
            isDraft
              ? "Anvend en gemt 1-, 2- eller 4-ugers skabelon på denne kladde"
              : "Skabeloner kan kun anvendes på vagtplaner i kladde (KLADDE)"
          }
          className="inline-flex min-h-[40px] items-center gap-1.5 rounded-xl border border-brand-200 bg-brand-50 px-3 py-1.5 text-xs font-semibold text-brand-900 transition hover:bg-brand-100 disabled:opacity-50"
        >
          <Copy className="h-3.5 w-3.5" aria-hidden={true} />
          Anvend skabelon ({templates.length})
        </button>
      </div>

      {/* Save as Template Modal */}
      {saveOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="save-template-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-stone-950/50 p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget && !saving) setSaveOpen(false);
          }}
        >
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3
                  id="save-template-title"
                  className="text-lg font-semibold text-brand-900"
                >
                  Gem vagtplan som skabelon
                </h3>
                <p className="mt-1 text-xs text-stone-600">
                  Gemmer vagttype, ugedag, klokkeslæt, pause og medarbejder fra “
                  {detail.name}” til genbrug i fremtidige kladder.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSaveOpen(false)}
                disabled={saving}
                aria-label="Luk vindue"
                className="inline-flex min-h-[40px] min-w-[40px] items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100"
              >
                <X className="h-5 w-5" aria-hidden={true} />
              </button>
            </div>

            {saveError && (
              <div
                role="alert"
                className="mt-3 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden={true} />
                <span>{saveError}</span>
              </div>
            )}

            <form
              onSubmit={(e) => void handleSaveTemplate(e)}
              className="mt-4 space-y-4"
            >
              <div>
                <label
                  htmlFor="template-name"
                  className="block text-sm font-medium text-stone-700"
                >
                  Skabelonnavn
                </label>
                <input
                  id="template-name"
                  type="text"
                  required
                  minLength={2}
                  maxLength={150}
                  value={saveName}
                  onChange={(e) => setSaveName(e.target.value)}
                  className="mt-1.5 w-full min-h-[44px] rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </div>

              <div>
                <span className="block text-sm font-medium text-stone-700">
                  Rul-længde
                </span>
                <div className="mt-1.5 grid grid-cols-3 gap-2">
                  {([1, 2, 4] as const).map((w) => (
                    <button
                      key={w}
                      type="button"
                      onClick={() => setSaveWeeks(w)}
                      className={`min-h-[44px] rounded-xl border px-3 py-2 text-xs font-semibold transition ${
                        saveWeeks === w
                          ? "border-brand-700 bg-brand-800 text-white"
                          : "border-stone-300 bg-white text-stone-700 hover:bg-stone-50"
                      }`}
                    >
                      {w} {w === 1 ? "uge" : "uger"}
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex flex-col-reverse gap-2 pt-2 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  onClick={() => setSaveOpen(false)}
                  disabled={saving}
                  className="inline-flex min-h-[44px] items-center justify-center rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50"
                >
                  Annuller
                </button>
                <button
                  type="submit"
                  disabled={saving}
                  className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl bg-brand-800 px-5 py-2 text-sm font-semibold text-white hover:bg-brand-900 disabled:opacity-60"
                >
                  <Save className="h-4 w-4" aria-hidden={true} />
                  {saving ? "Gemmer…" : "Gem skabelon"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Apply Template Modal */}
      {applyOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="apply-template-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-stone-950/50 p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget && !applying) setApplyOpen(false);
          }}
        >
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3
                  id="apply-template-title"
                  className="text-lg font-semibold text-brand-900"
                >
                  Anvend vagtskabelon på kladde
                </h3>
                <p className="mt-1 text-xs text-stone-600">
                  Udruller vagter i “{detail.name}” og kører straks lovgivnings-,
                  kompetence- og utilgængelighedstjek.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setApplyOpen(false)}
                disabled={applying}
                aria-label="Luk vindue"
                className="inline-flex min-h-[40px] min-w-[40px] items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100"
              >
                <X className="h-5 w-5" aria-hidden={true} />
              </button>
            </div>

            {applyError && (
              <div
                role="alert"
                className="mt-3 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden={true} />
                <span>{applyError}</span>
              </div>
            )}

            {loadingTemplates ? (
              <p className="py-6 text-center text-sm text-stone-500">
                Henter gemte skabeloner…
              </p>
            ) : templates.length === 0 ? (
              <div className="mt-4 rounded-xl border border-dashed border-stone-300 p-6 text-center">
                <Layers className="mx-auto h-7 w-7 text-stone-400" aria-hidden={true} />
                <p className="mt-2 text-sm font-semibold text-stone-800">
                  Ingen gemte vagtskabeloner endnu
                </p>
                <p className="mt-1 text-xs text-stone-600">
                  Klik på &ldquo;Gem som skabelon&rdquo; på en eksisterende
                  vagtplan først.
                </p>
              </div>
            ) : (
              <form
                onSubmit={(e) => void handleApplyTemplate(e)}
                className="mt-4 space-y-4"
              >
                <div>
                  <label
                    htmlFor="apply-template-select"
                    className="block text-sm font-medium text-stone-700"
                  >
                    Vælg skabelon
                  </label>
                  <div className="mt-1.5 flex items-center gap-2">
                    <select
                      id="apply-template-select"
                      value={selectedTemplateId}
                      onChange={(e) => setSelectedTemplateId(e.target.value)}
                      className="w-full min-h-[44px] rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                    >
                      {templates.map((tpl) => (
                        <option key={tpl.id} value={tpl.id}>
                          {tpl.name} ({tpl.weeks_count}{" "}
                          {tpl.weeks_count === 1 ? "uge" : "uger"} ·{" "}
                          {tpl.items.length} vagter)
                        </option>
                      ))}
                    </select>
                    {selectedTemplateId && (
                      <button
                        type="button"
                        onClick={() => void handleDeleteTemplate(selectedTemplateId)}
                        disabled={deletingId === selectedTemplateId}
                        aria-label="Slet valgt skabelon"
                        title="Slet valgt skabelon"
                        className="inline-flex min-h-[44px] min-w-[44px] shrink-0 items-center justify-center rounded-xl border border-rose-200 bg-rose-50 text-rose-800 hover:bg-rose-100 disabled:opacity-50"
                      >
                        <Trash2 className="h-4 w-4" aria-hidden={true} />
                      </button>
                    )}
                  </div>
                </div>

                <div>
                  <label
                    htmlFor="apply-start-date"
                    className="block text-sm font-medium text-stone-700"
                  >
                    Startdato for udrulning
                  </label>
                  <input
                    id="apply-start-date"
                    type="date"
                    required
                    min={detail.start_date}
                    max={detail.end_date}
                    value={applyStartDate}
                    onChange={(e) => setApplyStartDate(e.target.value)}
                    className="mt-1.5 w-full min-h-[44px] rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-sm tabular-nums text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  />
                </div>

                <fieldset className="space-y-2">
                  <legend className="text-sm font-medium text-stone-700">
                    Håndtering af eksisterende kladdevagter
                  </legend>
                  <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-stone-200 p-3 text-xs hover:bg-stone-50">
                    <input
                      type="radio"
                      name="apply-mode"
                      value="merge"
                      checked={applyMode === "merge"}
                      onChange={() => {
                        setApplyMode("merge");
                        setReplaceConfirmed(false);
                      }}
                      className="mt-0.5"
                    />
                    <span>
                      <strong className="text-stone-900">
                        Flet (anbefalet standard)
                      </strong>
                      <span className="block text-stone-600">
                        Tilføjer skabelonens vagter side om side med eksisterende
                        kladdevagter.
                      </span>
                    </span>
                  </label>

                  <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50/50 p-3 text-xs hover:bg-amber-50">
                    <input
                      type="radio"
                      name="apply-mode"
                      value="replace"
                      checked={applyMode === "replace"}
                      onChange={() => setApplyMode("replace")}
                      className="mt-0.5"
                    />
                    <span>
                      <strong className="text-amber-950">
                        Erstat eksisterende kladdevagter
                      </strong>
                      <span className="block text-amber-900">
                        Sletter eksisterende kladdevagter i det valgte
                        datointerval og erstatter dem med skabelonen.
                      </span>
                    </span>
                  </label>

                  {applyMode === "replace" && (
                    <label className="flex cursor-pointer items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-950">
                      <input
                        type="checkbox"
                        checked={replaceConfirmed}
                        onChange={(e) => setReplaceConfirmed(e.target.checked)}
                        className="mt-0.5"
                      />
                      <span className="flex items-start gap-1.5">
                        <AlertTriangle
                          className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-700"
                          aria-hidden={true}
                        />
                        Jeg bekræfter, at eksisterende kladdevagter i
                        skabelonens datointerval skal erstattes.
                      </span>
                    </label>
                  )}
                </fieldset>

                <div className="flex flex-col-reverse gap-2 pt-2 sm:flex-row sm:justify-end">
                  <button
                    type="button"
                    onClick={() => setApplyOpen(false)}
                    disabled={applying}
                    className="inline-flex min-h-[44px] items-center justify-center rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50"
                  >
                    Annuller
                  </button>
                  <button
                    type="submit"
                    disabled={applying}
                    className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl bg-brand-800 px-5 py-2 text-sm font-semibold text-white hover:bg-brand-900 disabled:opacity-60"
                  >
                    <Copy className="h-4 w-4" aria-hidden={true} />
                    {applying ? "Anvender…" : "Anvend skabelon"}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}
    </>
  );
}
