/**
 * Reusable Danish compliance warning & manager emergency-override modal (T052, US-05, FR-011/FR-012).
 *
 * Used when saving/editing a shift (`POST /schedules/{id}/shifts`, `PATCH /shifts/{id}`),
 * publishing a schedule (`POST /schedules/{id}/publish`), or approving a swap triggers
 * HTTP `409 ComplianceConflictError`.
 *
 * Accessibility & Governance:
 * - Non-colour-only cues: pairs distinct colour, icon, severity badge, and Danish rule label.
 * - Strictly hides/disables override when any blocking rule has `can_override === false`
 *   (e.g., double-booking `SHIFT_CONFLICT`).
 * - Enforces manager checkbox confirmation + written justification (`>= 5` non-whitespace chars)
 *   before dispatching an immutable `compliance_overrides` request.
 */

import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Ban,
  CalendarClock,
  Clock,
  Coffee,
  KeyRound,
  ShieldAlert,
  Sprout,
  Users,
  X,
} from "lucide-react";
import type {
  ComplianceRuleCode,
  ComplianceWarning,
  OverrideInput,
} from "../api/types";

export const MIN_OVERRIDE_JUSTIFICATION_CHARS = 5;

export interface ComplianceRuleMeta {
  labelDa: string;
  Icon: typeof AlertCircle;
}

export function getComplianceRuleMeta(
  ruleCode: ComplianceRuleCode
): ComplianceRuleMeta {
  switch (ruleCode) {
    case "REST_11H":
      return { labelDa: "11-timers hvileperiode", Icon: CalendarClock };
    case "WEEKLY_DAY_OFF":
      return { labelDa: "Ugentligt fridøgn", Icon: CalendarClock };
    case "MAX_48H_AVG":
      return { labelDa: "48-timers reglen (17 uger)", Icon: CalendarClock };
    case "MANDATORY_BREAK_6H":
      return { labelDa: "Lovpligtig pause (≥ 6 timer)", Icon: Coffee };
    case "SHIFT_CONFLICT":
      return { labelDa: "Vagt- eller fraværskonflikt", Icon: Ban };
    case "KEYHOLDER_COVERAGE":
      return { labelDa: "Åbne-/lukkeansvarlig", Icon: KeyRound };
    case "NYANSAT_SUPERVISION":
      return { labelDa: "Tilsyn med nyansat", Icon: Sprout };
    case "MIN_STAFFING_2":
      return { labelDa: "Minimum 2 på arbejde", Icon: Users };
    case "SHIFT_TYPE_HOURS":
      return { labelDa: "Vagttype og åbningstid", Icon: Clock };
  }
}

function formatIsoDateDa(isoDate: string): string {
  const parts = isoDate.split("-").map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) {
    return isoDate;
  }
  const [year, month, day] = parts;
  return new Intl.DateTimeFormat("da-DK", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  }).format(new Date(year, month - 1, day));
}

export interface ComplianceWarningModalProps {
  isOpen: boolean;
  title?: string;
  subtitle?: string;
  warnings: ComplianceWarning[];
  canManagerOverride?: boolean;
  submitting?: boolean;
  errorMessage?: string | null;
  confirmLabel?: string;
  onCancel: () => void;
  onConfirmOverride: (override: OverrideInput) => void | Promise<void>;
}

export function ComplianceWarningModal({
  isOpen,
  title = "Regel- eller kompetencebrud opdaget",
  subtitle = "Handlingen blev blokeret af BodyShifts arbejdstids- og kompetenceregler.",
  warnings,
  canManagerOverride = true,
  submitting = false,
  errorMessage = null,
  confirmLabel = "Gem med nød-override",
  onCancel,
  onConfirmOverride,
}: ComplianceWarningModalProps) {
  const [overrideConfirmed, setOverrideConfirmed] = useState(false);
  const [justification, setJustification] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  const closeButtonRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (isOpen) {
      setOverrideConfirmed(false);
      setJustification("");
      setLocalError(null);
      closeButtonRef.current?.focus();
    }
  }, [isOpen, warnings]);

  useEffect(() => {
    if (!isOpen) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !submitting) {
        onCancel();
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onCancel, submitting]);

  if (!isOpen) {
    return null;
  }

  const blockingWarnings = warnings.filter((w) => w.severity === "BLOCKING");
  const hasNonOverridable = blockingWarnings.some((w) => !w.can_override);
  const allowOverride =
    canManagerOverride && blockingWarnings.length > 0 && !hasNonOverridable;

  const trimmedJustification = justification.trim();
  const justificationValid =
    trimmedJustification.length >= MIN_OVERRIDE_JUSTIFICATION_CHARS;
  const canSubmitOverride =
    allowOverride && overrideConfirmed && justificationValid && !submitting;

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    setLocalError(null);

    if (!allowOverride) {
      return;
    }
    if (!overrideConfirmed) {
      setLocalError(
        "Markér venligst bekræftelsesfeltet for at gennemføre en nød-override."
      );
      return;
    }
    if (!justificationValid) {
      setLocalError(
        `Begrundelse for nød-override skal indeholde mindst ${MIN_OVERRIDE_JUSTIFICATION_CHARS} tegn.`
      );
      return;
    }

    void onConfirmOverride({
      override_confirmed: true,
      justification: trimmedJustification,
    });
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="compliance-modal-title"
      className="fixed inset-0 z-[60] flex items-center justify-center p-4"
    >
      <div
        className="fixed inset-0 bg-stone-950/60"
        onClick={() => {
          if (!submitting) {
            onCancel();
          }
        }}
      />

      <div className="origin-modal relative flex max-h-[90vh] w-full max-w-lg flex-col overflow-hidden rounded-2xl bg-white shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-red-100 bg-red-50/80 px-5 py-4">
          <div className="flex items-start gap-3">
            <span className="mt-0.5 inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-red-100 text-red-800">
              <ShieldAlert className="h-5 w-5" aria-hidden={true} />
            </span>
            <div>
              <h3
                id="compliance-modal-title"
                className="text-base font-semibold text-red-950"
              >
                {title}
              </h3>
              <p className="mt-0.5 text-xs text-red-900/90">{subtitle}</p>
            </div>
          </div>

          <button
            ref={closeButtonRef}
            type="button"
            disabled={submitting}
            onClick={onCancel}
            aria-label="Luk regeladvarsel"
            className="inline-flex min-h-[44px] min-w-[44px] shrink-0 items-center justify-center rounded-xl text-red-900 hover:bg-red-100 disabled:opacity-50"
          >
            <X className="h-5 w-5" aria-hidden={true} />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {/* Violated Rules List */}
          <div className="space-y-2.5">
            <p className="text-xs font-semibold uppercase tracking-wide text-stone-600">
              Overtrådte regler ({warnings.length})
            </p>
            <ul className="space-y-2">
              {warnings.map((warn, idx) => {
                const { labelDa, Icon } = getComplianceRuleMeta(warn.rule_code);
                const isBlocking = warn.severity === "BLOCKING";
                return (
                  <li
                    key={`${warn.rule_code}-${warn.local_date ?? "none"}-${idx}`}
                    className={[
                      "rounded-xl border p-3 text-sm",
                      isBlocking
                        ? "border-red-200 bg-red-50/70 text-red-950"
                        : "border-amber-200 bg-amber-50/80 text-amber-950",
                    ].join(" ")}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <span className="inline-flex items-center gap-1.5 text-xs font-semibold">
                        <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden={true} />
                        {labelDa}
                      </span>

                      <div className="flex flex-wrap items-center gap-1.5">
                        {warn.local_date && (
                          <span className="rounded-md bg-white/80 px-1.5 py-0.5 text-[11px] font-medium text-stone-700">
                            {formatIsoDateDa(warn.local_date)}
                          </span>
                        )}
                        <span
                          className={[
                            "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold",
                            isBlocking
                              ? "bg-red-100 text-red-900"
                              : "bg-amber-100 text-amber-950",
                          ].join(" ")}
                        >
                          {isBlocking ? (
                            <>
                              <AlertCircle className="h-3 w-3" aria-hidden={true} />
                              {warn.can_override
                                ? "Blokerende"
                                : "Kan ikke tilsidesættes"}
                            </>
                          ) : (
                            <>
                              <AlertTriangle className="h-3 w-3" aria-hidden={true} />
                              Advarsel
                            </>
                          )}
                        </span>
                      </div>
                    </div>

                    <p className="mt-1.5 text-xs leading-relaxed">
                      {warn.message_da}
                    </p>
                  </li>
                );
              })}
            </ul>
          </div>

          {/* Non-overridable notice OR Manager Emergency Override Form */}
          {hasNonOverridable ? (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-xl border border-red-300 bg-red-50 p-3.5 text-xs text-red-950"
            >
              <Ban
                className="mt-0.5 h-4 w-4 shrink-0 text-red-800"
                aria-hidden={true}
              />
              <div>
                <p className="font-semibold">Nød-override er ikke mulig</p>
                <p className="mt-0.5 leading-relaxed">
                  Én eller flere overtrædelser (fx dobbeltbooking af samme
                  medarbejder) kan ikke tilsidesættes. Ret vagten og prøv igen.
                </p>
              </div>
            </div>
          ) : allowOverride ? (
            <form
              id="compliance-override-form"
              onSubmit={handleSubmit}
              className="space-y-3 rounded-xl border border-amber-300 bg-amber-50/70 p-4"
            >
              <div className="flex items-start gap-2">
                <AlertTriangle
                  className="mt-0.5 h-4 w-4 shrink-0 text-amber-800"
                  aria-hidden={true}
                />
                <div className="text-xs text-amber-950">
                  <p className="font-semibold">
                    Nød-override (kun for butikschef)
                  </p>
                  <p className="mt-0.5 leading-relaxed">
                    Brug kun nød-override ved akut bemandingsbehov.
                    Begrundelsen gemmes permanent i revisionsloggen, og den
                    berørte medarbejder får besked om at acceptere eller afvise
                    vagten.
                  </p>
                </div>
              </div>

              <label className="flex min-h-[44px] cursor-pointer items-start gap-2.5 rounded-lg border border-amber-200 bg-white px-3 py-2.5 text-xs text-stone-800">
                <input
                  type="checkbox"
                  checked={overrideConfirmed}
                  disabled={submitting}
                  onChange={(e) => {
                    setOverrideConfirmed(e.target.checked);
                    setLocalError(null);
                  }}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-stone-300 text-brand-900 focus:ring-brand-700"
                />
                <span className="font-medium leading-snug">
                  Jeg bekræfter som butikschef, at jeg vil tilsidesætte
                  ovenstående regelbrud i denne nødsituation.
                </span>
              </label>

              <div>
                <div className="flex items-center justify-between">
                  <label
                    htmlFor="override-justification"
                    className="block text-xs font-semibold text-stone-800"
                  >
                    Skriftlig begrundelse (påkrævet, mindst{" "}
                    {MIN_OVERRIDE_JUSTIFICATION_CHARS} tegn)
                  </label>
                  <span
                    className={[
                      "text-[11px] font-medium",
                      justificationValid ? "text-emerald-800" : "text-stone-500",
                    ].join(" ")}
                  >
                    {trimmedJustification.length} /{" "}
                    {MIN_OVERRIDE_JUSTIFICATION_CHARS}+ tegn
                  </span>
                </div>
                <textarea
                  id="override-justification"
                  rows={3}
                  required
                  minLength={MIN_OVERRIDE_JUSTIFICATION_CHARS}
                  disabled={submitting}
                  value={justification}
                  onChange={(e) => {
                    setJustification(e.target.value);
                    setLocalError(null);
                  }}
                  placeholder="Fx Akut nødbemanding ved pludselig sygdom – mundtligt aftalt med medarbejderen."
                  className="mt-1 w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900 placeholder:text-stone-400 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </div>

              {(localError || errorMessage) && (
                <div
                  role="alert"
                  className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2.5 text-xs text-red-900"
                >
                  <AlertCircle
                    className="mt-0.5 h-4 w-4 shrink-0"
                    aria-hidden={true}
                  />
                  <span>{localError ?? errorMessage}</span>
                </div>
              )}
            </form>
          ) : null}
        </div>

        {/* Footer */}
        <div className="flex flex-wrap justify-end gap-2 border-t border-stone-200 bg-stone-50 px-5 py-3.5">
          <button
            type="button"
            disabled={submitting}
            onClick={onCancel}
            className="min-h-[44px] rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-semibold text-stone-800 hover:bg-stone-100 disabled:opacity-60"
          >
            {allowOverride ? "Annullér og ret vagt" : "Luk og ret vagt"}
          </button>

          {allowOverride && (
            <button
              type="submit"
              form="compliance-override-form"
              disabled={!canSubmitOverride}
              className="min-h-[44px] rounded-xl bg-amber-700 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-amber-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? "Logger nød-override…" : confirmLabel}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
