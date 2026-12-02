/**
 * Reusable Danish shift checklist & handover-notes panel (T132, US-17, FR-028).
 *
 * Used across `MinVagtplanPage` (employee mobile workflow), `PlanlaeggerPage`
 * (manager live completion progress & handover inspection), and `ShiftCard`.
 * - Interactive checkboxes toggle completion without ever blocking clock-out.
 * - Handover notes display author name and Copenhagen timestamp for the same
 *   business day plus the previous open business day (skipping closed days).
 */

import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ClipboardCheck,
  NotebookPen,
  RefreshCw,
  Send,
} from "lucide-react";
import {
  ApiError,
  createShiftHandoverNote,
  fetchShiftChecklist,
  fetchShiftHandoverNotes,
  toggleShiftChecklistItem,
} from "../api/client";
import type {
  ChecklistItemStatusRead,
  HandoverNoteRead,
  ShiftRead,
} from "../api/types";

interface ShiftChecklistHandoverPanelProps {
  shift: ShiftRead;
  compact?: boolean;
}

function formatCopenhagenTimestampDa(iso: string): string {
  try {
    return new Intl.DateTimeFormat("da-DK", {
      timeZone: "Europe/Copenhagen",
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    })
      .format(new Date(iso))
      .replace(".", ":");
  } catch {
    return iso;
  }
}

function formatCopenhagenTimeOnlyDa(iso: string): string {
  try {
    return new Intl.DateTimeFormat("da-DK", {
      timeZone: "Europe/Copenhagen",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    })
      .format(new Date(iso))
      .replace(".", ":");
  } catch {
    return "";
  }
}

export function ShiftChecklistHandoverPanel({
  shift,
  compact = false,
}: ShiftChecklistHandoverPanelProps) {
  const [checklist, setChecklist] = useState<ChecklistItemStatusRead[]>([]);
  const [notes, setNotes] = useState<HandoverNoteRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [togglingId, setTogglingId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const [noteDraft, setNoteDraft] = useState("");
  const [submittingNote, setSubmittingNote] = useState(false);

  const loadData = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      setLoadError(null);
      try {
        const [items, handoverNotes] = await Promise.all([
          fetchShiftChecklist(shift.id, signal),
          fetchShiftHandoverNotes(shift.id, signal),
        ]);
        setChecklist(items);
        setNotes(handoverNotes);
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        setLoadError(
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke indlæse vagttjekliste og overleveringsnoter."
        );
      } finally {
        setLoading(false);
      }
    },
    [shift.id]
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadData(controller.signal);
    return () => controller.abort();
  }, [loadData]);

  const handleToggleItem = async (item: ChecklistItemStatusRead) => {
    setTogglingId(item.checklist_item_id);
    setActionError(null);
    const nextCompleted = !item.is_completed;
    try {
      const updated = await toggleShiftChecklistItem(shift.id, {
        checklist_item_id: item.checklist_item_id,
        completed: nextCompleted,
      });
      setChecklist(updated);
    } catch (err) {
      setActionError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke opdatere tjeklistepunktet."
      );
    } finally {
      setTogglingId(null);
    }
  };

  const handleSubmitNote = async (e: FormEvent) => {
    e.preventDefault();
    const trimmed = noteDraft.trim();
    if (!trimmed) {
      return;
    }
    setSubmittingNote(true);
    setActionError(null);
    try {
      const created = await createShiftHandoverNote(shift.id, {
        note_body: trimmed,
      });
      setNotes((prev) => [...prev, created]);
      setNoteDraft("");
    } catch (err) {
      setActionError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke gemme overleveringsnoten. Din tekst er bevaret."
      );
    } finally {
      setSubmittingNote(false);
    }
  };

  const completedCount = checklist.filter((i) => i.is_completed).length;
  const totalCount = checklist.length;
  const progressPct =
    totalCount > 0 ? Math.round((completedCount / totalCount) * 100) : 0;

  return (
    <div className={compact ? "space-y-4" : "space-y-5"}>
      {loadError && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-900"
        >
          <span className="inline-flex items-center gap-1.5">
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden={true} />
            {loadError}
          </span>
          <button
            type="button"
            onClick={() => void loadData()}
            className="inline-flex min-h-[36px] items-center gap-1 rounded-lg border border-red-300 bg-white px-2.5 py-1 text-xs font-semibold text-red-900 hover:bg-red-100"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden={true} />
            Prøv igen
          </button>
        </div>
      )}

      {actionError && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-900"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden={true} />
          <span>{actionError}</span>
        </div>
      )}

      {/* Section 1: Vagttjekliste */}
      <section
        aria-label={`Vagttjekliste for ${shift.shift_type_name_da}`}
        className="rounded-xl border border-stone-200 bg-stone-50/60 p-3.5"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="inline-flex items-center gap-1.5 text-sm font-semibold text-brand-900">
            <ClipboardCheck className="h-4 w-4" aria-hidden={true} />
            Vagttjekliste · {shift.shift_type_name_da}
          </h4>
          {totalCount > 0 && (
            <span
              className={[
                "inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold tabular-nums",
                completedCount === totalCount
                  ? "bg-emerald-100 text-emerald-900"
                  : "bg-brand-100 text-brand-900",
              ].join(" ")}
            >
              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden={true} />
              {completedCount} / {totalCount} udført
            </span>
          )}
        </div>

        {totalCount > 0 && (
          <div
            className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-stone-200"
            aria-hidden={true}
          >
            <div
              style={{ width: `${progressPct}%` }}
              className="h-full rounded-full bg-brand-700 transition-all duration-200"
            />
          </div>
        )}

        {loading ? (
          <p className="mt-3 text-xs text-stone-500">Indlæser tjekliste…</p>
        ) : totalCount === 0 ? (
          <p className="mt-2.5 text-xs text-stone-600">
            Ingen tjeklistepunkter oprettet for {shift.shift_type_name_da} endnu.
          </p>
        ) : (
          <ul className="mt-3 space-y-1.5">
            {checklist.map((item) => {
              const busy = togglingId === item.checklist_item_id;
              return (
                <li key={item.checklist_item_id}>
                  <label
                    className={[
                      "flex min-h-[44px] cursor-pointer items-start gap-3 rounded-xl border px-3 py-2.5 transition",
                      item.is_completed
                        ? "border-emerald-200 bg-emerald-50/70"
                        : "border-stone-200 bg-white hover:border-brand-300",
                      busy ? "opacity-60" : "",
                    ].join(" ")}
                  >
                    <input
                      type="checkbox"
                      checked={item.is_completed}
                      disabled={busy}
                      onChange={() => void handleToggleItem(item)}
                      className="mt-0.5 h-5 w-5 shrink-0 rounded border-stone-300 text-brand-800 focus:ring-brand-700"
                    />
                    <span className="min-w-0 flex-1">
                      <span
                        className={[
                          "block text-sm font-medium",
                          item.is_completed
                            ? "text-stone-600 line-through"
                            : "text-stone-900",
                        ].join(" ")}
                      >
                        {item.item_text_da}
                      </span>
                      {item.is_completed && item.completed_by_name && (
                        <span className="mt-0.5 block text-[11px] text-emerald-800">
                          Udført af {item.completed_by_name}
                          {item.completed_at
                            ? ` kl. ${formatCopenhagenTimeOnlyDa(item.completed_at)}`
                            : ""}
                        </span>
                      )}
                    </span>
                  </label>
                </li>
              );
            })}
          </ul>
        )}

        <p className="mt-2.5 text-[11px] text-stone-500">
          Tjeklisten er til daglig drift og spærrer aldrig for udstempling.
        </p>
      </section>

      {/* Section 2: Overleveringsnoter */}
      <section
        aria-label="Overleveringsnoter mellem vagter"
        className="rounded-xl border border-stone-200 bg-stone-50/60 p-3.5"
      >
        <div className="flex items-center justify-between gap-2">
          <h4 className="inline-flex items-center gap-1.5 text-sm font-semibold text-brand-900">
            <NotebookPen className="h-4 w-4" aria-hidden={true} />
            Overleveringsnoter
          </h4>
          <span className="text-[11px] text-stone-500">
            Samme dag &amp; forrige åbningsdag
          </span>
        </div>

        {loading ? (
          <p className="mt-3 text-xs text-stone-500">Indlæser noter…</p>
        ) : notes.length === 0 ? (
          <p className="mt-2.5 text-xs text-stone-600">
            Ingen overleveringsnoter endnu. Skriv en besked til næste vagthold
            nedenfor (fx manglende byttepenge eller kundeaftaler).
          </p>
        ) : (
          <ul className="mt-3 space-y-2">
            {notes.map((note) => (
              <li
                key={note.id}
                className="rounded-xl border border-stone-200 bg-white p-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-1 text-[11px] text-stone-500">
                  <span className="font-semibold text-stone-800">
                    {note.author_name}
                  </span>
                  <time dateTime={note.created_at} className="tabular-nums">
                    {formatCopenhagenTimestampDa(note.created_at)}
                  </time>
                </div>
                <p className="mt-1 whitespace-pre-wrap text-sm text-stone-800">
                  {note.note_body}
                </p>
              </li>
            ))}
          </ul>
        )}

        <form onSubmit={(e) => void handleSubmitNote(e)} className="mt-3 space-y-2">
          <label
            htmlFor={`handover-note-${shift.id}`}
            className="sr-only"
          >
            Skriv ny overleveringsnote
          </label>
          <textarea
            id={`handover-note-${shift.id}`}
            rows={2}
            maxLength={1000}
            enterKeyHint="send"
            value={noteDraft}
            onChange={(e) => setNoteDraft(e.target.value)}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                if (noteDraft.trim() && !submittingNote) {
                  void handleSubmitNote(e);
                }
              }
            }}
            placeholder="Skriv overleveringsnote til næste vagt (fx 'Mangler byttepenge i kasse 1')…"
            className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900 placeholder:text-stone-500 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
          />
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] tabular-nums text-stone-600">
              {noteDraft.trim().length} / 1000 tegn
              <span className="hidden sm:inline">
                {" "}· Enter gemmer (Shift+Enter for linjeskift)
              </span>
            </span>
            <button
              type="submit"
              disabled={submittingNote || !noteDraft.trim()}
              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl bg-brand-900 px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-brand-800 disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" aria-hidden={true} />
              {submittingNote ? "Gemmer…" : "Tilføj note"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
