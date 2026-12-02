/**
 * Live *Normtimer & Lønbudget* panel for `PlanlaeggerPage` (`US-08`, T122).
 *
 * Displays:
 * - Aggregate planned hours, base pay, estimated supplements (`+29`/`+52`/`+58 kr./t`),
 *   and gross wage cost vs. store weekly wage budget (scaled to schedule length).
 * - Per-employee planned net hours vs. contracted weekly norm with non-colour-only badges.
 */

import { useMemo, useState } from "react";
import {
  AlertTriangle,
  Banknote,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  TrendingUp,
} from "lucide-react";
import type { ScheduleBudgetSummary } from "../api/types";

interface ScheduleBudgetPanelProps {
  budget: ScheduleBudgetSummary;
  startDate: string;
  endDate: string;
}

function formatDkNumber(value: number): string {
  return value.toFixed(2).replace(".", ",");
}

function formatDkCurrency(value: number): string {
  return `${new Intl.NumberFormat("da-DK", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value)} kr.`;
}

function computeScheduleWeeks(startDate: string, endDate: string): number {
  const start = new Date(`${startDate}T00:00:00Z`).getTime();
  const end = new Date(`${endDate}T00:00:00Z`).getTime();
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) return 1;
  const days = Math.round((end - start) / 86400000) + 1;
  return Math.max(1 / 7, days / 7);
}

export function ScheduleBudgetPanel({
  budget,
  startDate,
  endDate,
}: ScheduleBudgetPanelProps) {
  const [expanded, setExpanded] = useState(true);

  const scheduleWeeks = useMemo(
    () => computeScheduleWeeks(startDate, endDate),
    [startDate, endDate]
  );

  const periodBudgetDkk =
    budget.weekly_wage_budget_dkk !== null
      ? budget.weekly_wage_budget_dkk * scheduleWeeks
      : null;

  const isOverBudget =
    periodBudgetDkk !== null && budget.total_gross_pay_dkk > periodBudgetDkk;
  const budgetRatioPct =
    periodBudgetDkk !== null && periodBudgetDkk > 0
      ? Math.round((budget.total_gross_pay_dkk / periodBudgetDkk) * 100)
      : null;

  return (
    <section
      aria-label="Normtimer og lønbudget"
      className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm sm:p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand-100 text-brand-900">
            <Banknote className="h-5 w-5" aria-hidden={true} />
          </div>
          <div>
            <h3 className="text-sm font-bold text-brand-900">
              Normtimer &amp; estimeret lønbudget
            </h3>
            <p className="text-xs text-stone-600">
              Opdateres live inkl. aften-, lørdags- og søn-/helligdagstillæg (
              {formatDkNumber(scheduleWeeks)}{" "}
              {scheduleWeeks === 1 ? "uge" : "uger"}).
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={() => setExpanded((prev) => !prev)}
          aria-expanded={expanded}
          className="inline-flex min-h-[40px] items-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3 py-1.5 text-xs font-semibold text-stone-700 hover:bg-stone-50"
        >
          {expanded ? (
            <>
              Skjul detaljer
              <ChevronUp className="h-4 w-4" aria-hidden={true} />
            </>
          ) : (
            <>
              Vis detaljer ({budget.employees.length})
              <ChevronDown className="h-4 w-4" aria-hidden={true} />
            </>
          )}
        </button>
      </div>

      {/* KPI Strip */}
      <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-stone-200 bg-stone-50/70 p-3">
          <p className="text-xs font-medium text-stone-500">
            Planlagte nettotimer
          </p>
          <p className="mt-0.5 text-xl font-bold tabular-nums text-brand-900">
            {formatDkNumber(budget.total_planned_hours)} t
          </p>
        </div>

        <div className="rounded-xl border border-stone-200 bg-stone-50/70 p-3">
          <p className="text-xs font-medium text-stone-500">
            Estimeret grundløn
          </p>
          <p className="mt-0.5 text-xl font-bold tabular-nums text-stone-900">
            {formatDkCurrency(budget.total_base_pay_dkk)}
          </p>
        </div>

        <div className="rounded-xl border border-stone-200 bg-stone-50/70 p-3">
          <p className="text-xs font-medium text-stone-500">
            Estimerede tillæg
          </p>
          <p className="mt-0.5 text-xl font-bold tabular-nums text-brand-900">
            {formatDkCurrency(budget.total_supplements_dkk)}
          </p>
        </div>

        <div
          className={`rounded-xl border p-3 ${
            isOverBudget
              ? "border-rose-300 bg-rose-50"
              : "border-emerald-200 bg-emerald-50/70"
          }`}
        >
          <div className="flex items-center justify-between gap-1">
            <p className="text-xs font-medium text-stone-600">
              Samlet bruttoløn
            </p>
            {budgetRatioPct !== null && (
              <span
                className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold tabular-nums ${
                  isOverBudget
                    ? "bg-rose-200 text-rose-950"
                    : "bg-emerald-200 text-emerald-950"
                }`}
              >
                {isOverBudget ? (
                  <AlertTriangle className="h-3 w-3" aria-hidden={true} />
                ) : (
                  <CheckCircle2 className="h-3 w-3" aria-hidden={true} />
                )}
                {budgetRatioPct} % af budget
              </span>
            )}
          </div>
          <p
            className={`mt-0.5 text-xl font-bold tabular-nums ${
              isOverBudget ? "text-rose-900" : "text-emerald-900"
            }`}
          >
            {formatDkCurrency(budget.total_gross_pay_dkk)}
          </p>
          {periodBudgetDkk !== null && (
            <p className="mt-0.5 text-[11px] tabular-nums text-stone-600">
              Budget for perioden: {formatDkCurrency(periodBudgetDkk)} (
              {formatDkCurrency(budget.weekly_wage_budget_dkk ?? 0)}/uge)
            </p>
          )}
        </div>
      </div>

      {/* Per-Employee Norm Table */}
      {expanded && (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[600px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-stone-200 text-[11px] uppercase tracking-wide text-stone-500">
                <th className="py-2 pr-3 font-semibold">Medarbejder</th>
                <th className="px-3 py-2 font-semibold">Planlagt / Norm</th>
                <th className="px-3 py-2 font-semibold">Status</th>
                <th className="px-3 py-2 text-right font-semibold">Grundløn</th>
                <th className="px-3 py-2 text-right font-semibold">Tillæg</th>
                <th className="py-2 pl-3 text-right font-semibold">Bruttoløn</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-stone-100">
              {budget.employees.map((emp) => {
                const periodNorm = emp.contract_weekly_hours * scheduleWeeks;
                const diff = emp.planned_net_hours - periodNorm;
                const pct =
                  periodNorm > 0
                    ? Math.min(130, Math.round((emp.planned_net_hours / periodNorm) * 100))
                    : 0;
                const statusLabel =
                  diff > 0.5
                    ? `Over (+${formatDkNumber(diff)} t)`
                    : diff < -0.5
                      ? `Under (${formatDkNumber(diff)} t)`
                      : "På norm";
                const statusClass =
                  diff > 0.5
                    ? "border-amber-300 bg-amber-50 text-amber-950"
                    : diff < -0.5
                      ? "border-stone-200 bg-stone-50 text-stone-700"
                      : "border-emerald-200 bg-emerald-50 text-emerald-900";

                return (
                  <tr key={emp.employee_id} className="hover:bg-stone-50/70">
                    <td className="py-2.5 pr-3 font-semibold text-stone-900">
                      {emp.full_name}
                    </td>
                    <td className="px-3 py-2.5 tabular-nums">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-stone-900">
                          {formatDkNumber(emp.planned_net_hours)} t
                        </span>
                        <span className="text-stone-500">
                          / {formatDkNumber(periodNorm)} t
                        </span>
                        <span className="text-[11px] text-stone-400">
                          ({formatDkNumber(emp.contract_weekly_hours)} t/uge)
                        </span>
                      </div>
                      <div className="mt-1 h-1.5 w-36 overflow-hidden rounded-full bg-stone-200">
                        <div
                          className={`h-full rounded-full ${
                            diff > 0.5
                              ? "bg-amber-500"
                              : diff < -0.5
                                ? "bg-brand-500"
                                : "bg-emerald-600"
                          }`}
                          style={{ width: `${Math.min(100, pct)}%` }}
                        />
                      </div>
                    </td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold tabular-nums ${statusClass}`}
                      >
                        {diff > 0.5 ? (
                          <TrendingUp className="h-3 w-3" aria-hidden={true} />
                        ) : diff < -0.5 ? (
                          <Clock className="h-3 w-3" aria-hidden={true} />
                        ) : (
                          <CheckCircle2 className="h-3 w-3" aria-hidden={true} />
                        )}
                        {statusLabel}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-right tabular-nums text-stone-700">
                      {formatDkCurrency(emp.estimated_base_pay_dkk)}
                    </td>
                    <td className="px-3 py-2.5 text-right tabular-nums text-stone-700">
                      {formatDkCurrency(emp.estimated_supplements_dkk)}
                    </td>
                    <td className="py-2.5 pl-3 text-right font-semibold tabular-nums text-brand-900">
                      {formatDkCurrency(emp.estimated_gross_pay_dkk)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
