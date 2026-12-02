/**
 * Butikschef shift-type checklist template editor (T132, US-17, FR-028).
 *
 * Mounted on `IndstillingerPage` strictly for `BUTIKSCHEF` users.
 * Allows selecting any shift type (*Åbnevagt*, *Mellemvagt*, *Lukkevagt*,
 * *Vareopfyldning*), adding/reordering/removing Danish checklist items, and
 * saving atomically via `PUT /api/v1/shift-types/{id}/checklist-templates`.
 */

import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  ClipboardList,
  Plus,
  Save,
  Trash2,
} from "lucide-react";
import {
  ApiError,
  fetchChecklistTemplates,
  replaceChecklistTemplates,
} from "../api/client";
import type { ShiftTypeRead } from "../api/types";

interface ChecklistTemplateEditorProps {
  shiftTypes: ShiftTypeRead[];
}

interface DraftItem {
  localKey: string;
  item_text_da: string;
}

export function ChecklistTemplateEditor({
  shiftTypes,
}: ChecklistTemplateEditorProps) {
  const [selectedShiftTypeId, setSelectedShiftTypeId] = useState<string>(
    shiftTypes[0]?.id ?? ""
  );
  const [items, setItems] = useState<DraftItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [errorDa, setErrorDa] = useState<string | null>(null);
  const [successDa, setSuccessDa] = useState<string | null>(null);

  useEffect(() => {
    if (!selectedShiftTypeId && shiftTypes.length > 0) {
      setSelectedShiftTypeId(shiftTypes[0].id);
    }
  }, [selectedShiftTypeId, shiftTypes]);

  const loadTemplates = useCallback(
    async (shiftTypeId: string, signal?: AbortSignal) => {
      if (!shiftTypeId) {
        return;
      }
      setLoading(true);
      setErrorDa(null);
      setSuccessDa(null);
      try {
        const fetched = await fetchChecklistTemplates(shiftTypeId, signal);
        setItems(
          fetched.map((row) => ({
            localKey: row.id,
            item_text_da: row.item_text_da,
          }))
        );
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        setErrorDa(
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke indlæse tjeklisteskabelonen."
        );
      } finally {
        setLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    if (!selectedShiftTypeId) {
      return;
    }
    const controller = new AbortController();
    void loadTemplates(selectedShiftTypeId, controller.signal);
    return () => controller.abort();
  }, [selectedShiftTypeId, loadTemplates]);

  const handleAddItem = () => {
    setSuccessDa(null);
    setErrorDa(null);
    setItems((prev) => [
      ...prev,
      {
        localKey: `new-${Date.now()}-${prev.length}`,
        item_text_da: "",
      },
    ]);
  };

  const handleChangeText = (localKey: string, value: string) => {
    setSuccessDa(null);
    setItems((prev) =>
      prev.map((item) =>
        item.localKey === localKey ? { ...item, item_text_da: value } : item
      )
    );
  };

  const handleMove = (index: number, delta: -1 | 1) => {
    const target = index + delta;
    if (target < 0 || target >= items.length) {
      return;
    }
    setSuccessDa(null);
    setItems((prev) => {
      const next = [...prev];
      const [moved] = next.splice(index, 1);
      next.splice(target, 0, moved);
      return next;
    });
  };

  const handleRemove = (localKey: string) => {
    setSuccessDa(null);
    setItems((prev) => prev.filter((item) => item.localKey !== localKey));
  };

  const handleSave = async () => {
    if (!selectedShiftTypeId) {
      return;
    }
    const trimmed = items.map((item, idx) => ({
      item_text_da: item.item_text_da.trim(),
      sort_order: idx + 1,
    }));
    if (trimmed.some((item) => !item.item_text_da)) {
      setErrorDa(
        "Udfyld venligst tekst i alle tjeklistepunkter eller fjern tomme rækker."
      );
      return;
    }

    setSaving(true);
    setErrorDa(null);
    setSuccessDa(null);
    try {
      const saved = await replaceChecklistTemplates(selectedShiftTypeId, {
        items: trimmed,
      });
      setItems(
        saved.map((row) => ({
          localKey: row.id,
          item_text_da: row.item_text_da,
        }))
      );
      const activeType = shiftTypes.find((t) => t.id === selectedShiftTypeId);
      setSuccessDa(
        `Tjeklisteskabelonen for ${activeType?.name_da ?? "vagttypen"} er gemt (${saved.length} punkter).`
      );
    } catch (err) {
      setErrorDa(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke gemme tjeklisteskabelonen. Dine ændringer er bevaret."
      );
    } finally {
      setSaving(false);
    }
  };

  if (shiftTypes.length === 0) {
    return null;
  }

  return (
    <section
      aria-label="Vagttjeklister pr. vagttype"
      className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="inline-flex items-center gap-2 text-base font-semibold text-brand-900">
            <ClipboardList className="h-4 w-4" aria-hidden={true} />
            Vagttjeklister pr. vagttype
          </h2>
          <p className="mt-1 text-xs text-stone-600">
            Definér faste åbne- og lukkerutiner for hver vagttype. Medarbejdere
            ser og afkrydser listen direkte på deres vagt (kun butikschefen kan
            redigere skabelonerne).
          </p>
        </div>
      </div>

      {/* Shift-type tabs */}
      <div
        role="tablist"
        aria-label="Vælg vagttype til tjeklisteskabelon"
        className="mt-4 flex flex-wrap gap-2"
      >
        {shiftTypes.map((st) => {
          const isSelected = st.id === selectedShiftTypeId;
          return (
            <button
              key={st.id}
              type="button"
              role="tab"
              aria-selected={isSelected}
              onClick={() => setSelectedShiftTypeId(st.id)}
              className={[
                "inline-flex min-h-[44px] items-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-semibold transition",
                isSelected
                  ? "border-brand-800 bg-brand-900 text-white shadow-sm"
                  : "border-stone-200 bg-stone-50 text-stone-800 hover:bg-stone-100",
              ].join(" ")}
            >
              <span
                style={{ backgroundColor: st.color_hex }}
                className="h-2.5 w-2.5 rounded-full"
                aria-hidden={true}
              />
              {st.name_da}
            </button>
          );
        })}
      </div>

      {errorDa && (
        <div
          role="alert"
          className="mt-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-900"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden={true} />
          <span>{errorDa}</span>
        </div>
      )}

      {successDa && (
        <div
          role="status"
          className="mt-4 flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-900"
        >
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" aria-hidden={true} />
          <span>{successDa}</span>
        </div>
      )}

      {loading ? (
        <p className="mt-4 text-sm text-stone-500">
          Indlæser tjeklistepunkter…
        </p>
      ) : (
        <div className="mt-4 space-y-2.5">
          {items.length === 0 ? (
            <p className="rounded-xl border border-dashed border-stone-300 bg-stone-50 p-4 text-xs text-stone-600">
              Ingen punkter oprettet for denne vagttype endnu. Klik på{" "}
              <strong>Tilføj punkt</strong> for at oprette tjeklisten.
            </p>
          ) : (
            items.map((item, idx) => (
              <div
                key={item.localKey}
                className="flex flex-wrap items-center gap-2 rounded-xl border border-stone-200 bg-stone-50/70 p-2.5"
              >
                <span className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-white text-xs font-semibold tabular-nums text-stone-600 ring-1 ring-stone-200">
                  {idx + 1}
                </span>
                <input
                  type="text"
                  value={item.item_text_da}
                  aria-label={`Tjeklistepunkt ${idx + 1}`}
                  onChange={(e) =>
                    handleChangeText(item.localKey, e.target.value)
                  }
                  placeholder="Fx 'Tæl kassebeholdning og tjek byttepenge'"
                  className="min-h-[40px] min-w-[200px] flex-1 rounded-lg border border-stone-300 bg-white px-3 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    disabled={idx === 0}
                    onClick={() => handleMove(idx, -1)}
                    aria-label={`Flyt punkt ${idx + 1} op`}
                    className="inline-flex min-h-[40px] min-w-[40px] items-center justify-center rounded-lg border border-stone-200 bg-white text-stone-700 hover:bg-stone-100 disabled:opacity-40"
                  >
                    <ArrowUp className="h-4 w-4" aria-hidden={true} />
                  </button>
                  <button
                    type="button"
                    disabled={idx === items.length - 1}
                    onClick={() => handleMove(idx, 1)}
                    aria-label={`Flyt punkt ${idx + 1} ned`}
                    className="inline-flex min-h-[40px] min-w-[40px] items-center justify-center rounded-lg border border-stone-200 bg-white text-stone-700 hover:bg-stone-100 disabled:opacity-40"
                  >
                    <ArrowDown className="h-4 w-4" aria-hidden={true} />
                  </button>
                  <button
                    type="button"
                    onClick={() => handleRemove(item.localKey)}
                    aria-label={`Fjern punkt ${idx + 1}`}
                    className="inline-flex min-h-[40px] min-w-[40px] items-center justify-center rounded-lg border border-red-200 bg-red-50 text-red-800 hover:bg-red-100"
                  >
                    <Trash2 className="h-4 w-4" aria-hidden={true} />
                  </button>
                </div>
              </div>
            ))
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
            <button
              type="button"
              onClick={handleAddItem}
              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-brand-300 bg-brand-50 px-4 py-2 text-xs font-semibold text-brand-900 transition hover:bg-brand-100"
            >
              <Plus className="h-4 w-4" aria-hidden={true} />
              Tilføj punkt
            </button>

            <button
              type="button"
              disabled={saving}
              onClick={() => void handleSave()}
              className="inline-flex min-h-[44px] items-center gap-2 rounded-xl bg-brand-900 px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-800 disabled:opacity-60"
            >
              <Save className="h-4 w-4" aria-hidden={true} />
              {saving ? "Gemmer…" : "Gem tjeklisteskabelon"}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
