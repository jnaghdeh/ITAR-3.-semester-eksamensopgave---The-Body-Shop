/**
 * Pure visual shift-merging helper for *Teamoversigt* (T173, US-07, US-13).
 *
 * When an employee claims an adjacent shift on the same day (e.g. `10:00–14:30`
 * followed immediately by `14:30–19:00`), the underlying database `shifts` rows
 * remain separate so sick-report reversal, shift checklists, and shift chat
 * threads remain intact, while *Teamoversigt* visually combines contiguous
 * non-sick, non-open shifts for the same employee on the same `local_date` into
 * one single row (`10:00–19:00`).
 */

import type {
  ComplianceWarning,
  EmployeeColleagueSummary,
  ShiftRead,
} from "../api/types";

function parseIsoMs(iso: string): number {
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? ms : 0;
}

function isMergeableShift(shift: ShiftRead): boolean {
  return (
    shift.employee !== null &&
    !shift.is_sick_reported &&
    shift.open_status === "NONE"
  );
}

function compareShiftsChronologically(a: ShiftRead, b: ShiftRead): number {
  const startDiff = parseIsoMs(a.starts_at) - parseIsoMs(b.starts_at);
  if (startDiff !== 0) {
    return startDiff;
  }
  const endDiff = parseIsoMs(a.ends_at) - parseIsoMs(b.ends_at);
  if (endDiff !== 0) {
    return endDiff;
  }
  const nameA = a.employee?.full_name ?? "";
  const nameB = b.employee?.full_name ?? "";
  return nameA.localeCompare(nameB, "da");
}

function combineShiftChain(chain: ShiftRead[]): ShiftRead {
  if (chain.length === 1) {
    return chain[0];
  }

  const first = chain[0];
  let latestEndShift = first;
  let latestEndMs = parseIsoMs(first.ends_at);

  const shiftTypeNames: string[] = [];
  const notesParts: string[] = [];
  const coWorkersById = new Map<string, EmployeeColleagueSummary>();
  const warningsSeen = new Set<string>();
  const combinedWarnings: ComplianceWarning[] = [];

  let totalBreakMinutes = 0;
  let pendingConfirmationId: string | null = null;

  for (const item of chain) {
    const endMs = parseIsoMs(item.ends_at);
    if (endMs > latestEndMs) {
      latestEndMs = endMs;
      latestEndShift = item;
    }

    totalBreakMinutes += item.break_minutes;

    const typeLabel = item.shift_type_name_da.trim();
    if (typeLabel && !shiftTypeNames.includes(typeLabel)) {
      shiftTypeNames.push(typeLabel);
    }

    const trimmedNote = item.notes?.trim() ?? "";
    if (trimmedNote && !notesParts.includes(trimmedNote)) {
      notesParts.push(trimmedNote);
    }

    if (pendingConfirmationId === null && item.pending_confirmation_id) {
      pendingConfirmationId = item.pending_confirmation_id;
    }

    for (const cw of item.co_workers) {
      if (cw.id !== first.employee?.id && !coWorkersById.has(cw.id)) {
        coWorkersById.set(cw.id, cw);
      }
    }

    for (const warning of item.warnings) {
      const key = `${warning.rule_code}|${warning.local_date ?? ""}|${warning.message_da}`;
      if (!warningsSeen.has(key)) {
        warningsSeen.add(key);
        combinedWarnings.push(warning);
      }
    }
  }

  return {
    ...first,
    starts_at: first.starts_at,
    ends_at: latestEndShift.ends_at,
    break_minutes: totalBreakMinutes,
    shift_type_name_da:
      shiftTypeNames.length > 0
        ? shiftTypeNames.join(" + ")
        : first.shift_type_name_da,
    notes: notesParts.length > 0 ? notesParts.join(" · ") : null,
    co_workers: Array.from(coWorkersById.values()),
    warnings: combinedWarnings,
    pending_confirmation_id: pendingConfirmationId,
  };
}

/**
 * Visually merge adjacent/contiguous non-sick, non-open shifts belonging to the
 * same employee on the same `local_date` (T173).
 *
 * Non-adjacent split shifts on the same day (e.g. `09:00–11:00` and `15:00–19:00`),
 * unassigned shifts, sick-reported shifts, and open shifts (`LEDIG_VAGT` /
 * `LEDIG_GRUNDET_SYGDOM`) remain distinct entries.
 */
export function mergeContiguousTeamShifts(shifts: ShiftRead[]): ShiftRead[] {
  if (shifts.length <= 1) {
    return [...shifts];
  }

  const unmergeable: ShiftRead[] = [];
  const buckets = new Map<string, ShiftRead[]>();

  for (const shift of shifts) {
    if (!isMergeableShift(shift)) {
      unmergeable.push(shift);
      continue;
    }
    const key = `${shift.local_date}::${shift.employee!.id}`;
    const list = buckets.get(key) ?? [];
    list.push(shift);
    buckets.set(key, list);
  }

  const merged: ShiftRead[] = [...unmergeable];

  for (const employeeDayShifts of buckets.values()) {
    const sorted = [...employeeDayShifts].sort(compareShiftsChronologically);
    let currentChain: ShiftRead[] = [sorted[0]];
    let currentEndMs = parseIsoMs(sorted[0].ends_at);

    for (let i = 1; i < sorted.length; i += 1) {
      const next = sorted[i];
      const nextStartMs = parseIsoMs(next.starts_at);
      const nextEndMs = parseIsoMs(next.ends_at);

      if (nextStartMs <= currentEndMs) {
        currentChain.push(next);
        if (nextEndMs > currentEndMs) {
          currentEndMs = nextEndMs;
        }
      } else {
        merged.push(combineShiftChain(currentChain));
        currentChain = [next];
        currentEndMs = nextEndMs;
      }
    }

    merged.push(combineShiftChain(currentChain));
  }

  return merged.sort((a, b) => {
    const dateDiff = a.local_date.localeCompare(b.local_date);
    if (dateDiff !== 0) {
      return dateDiff;
    }
    return compareShiftsChronologically(a, b);
  });
}
