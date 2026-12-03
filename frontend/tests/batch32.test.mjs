/**
 * Frontend unit & regression tests for Phase 28 / Batch 32 (T167–T169):
 * - T167: PlanlaeggerPage excludes BUTIKSCHEF from default assignable floor-worker list,
 *   and LoenkontrolOgEksportPage filters its employee selector to BUTIKSMEDARBEJDER only.
 * - T168: LoenkontrolOgEksportPage exposes a non-locking prototype schedule-preview CSV
 *   export ("Eksportér vagtplan-eksempel (CSV)") via `source=schedule_preview` alongside
 *   the FR-032 locked export ("Eksportér til salary.dk (CSV)").
 */

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const candidateRoots = [
  path.resolve(process.cwd(), "src"),
  path.resolve(process.cwd(), "frontend", "src"),
  path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "src"),
];
const frontendSrcRoot = candidateRoots.find((dir) => fs.existsSync(dir));
if (!frontendSrcRoot) {
  throw new Error(
    `Could not locate frontend/src from: ${candidateRoots.join(", ")}`
  );
}

function readSrc(relPath) {
  return fs.readFileSync(path.join(frontendSrcRoot, relPath), "utf8");
}

test("T167: PlanlaeggerPage excludes BUTIKSCHEF from default shift-assignment list", () => {
  const plannerSrc = readSrc("pages/PlanlaeggerPage.tsx");
  assert.match(
    plannerSrc,
    /empList\.filter\(\(e\)\s*=>\s*e\.is_active\s*&&\s*e\.role\s*!==\s*"BUTIKSCHEF"\)/,
    "PlanlaeggerPage must filter out BUTIKSCHEF from default floor-worker employees"
  );
});

test("T167: LoenkontrolOgEksportPage filters employee selector strictly to BUTIKSMEDARBEJDER", () => {
  const payrollSrc = readSrc("pages/LoenkontrolOgEksportPage.tsx");
  assert.match(
    payrollSrc,
    /employeesList\.filter\(\(emp\)\s*=>\s*emp\.role\s*!==\s*"BUTIKSCHEF"\)/,
    "LoenkontrolOgEksportPage must exclude BUTIKSCHEF from its employee selector"
  );
  assert.match(payrollSrc, /aria-label="Filtrér efter medarbejder"/);
});

test("T168: LoenkontrolOgEksportPage & API client support prototype schedule_preview CSV alongside FR-032 export", () => {
  const clientSrc = readSrc("api/client.ts");
  assert.match(clientSrc, /export type PayrollExportSource = "approved_entries" \| "schedule_preview"/);
  assert.match(clientSrc, /source:\s*PayrollExportSource\s*=\s*"approved_entries"/);
  assert.match(clientSrc, /if\s*\(source\s*!==\s*"approved_entries"\)/);

  const payrollSrc = readSrc("pages/LoenkontrolOgEksportPage.tsx");
  assert.match(payrollSrc, /Eksportér vagtplan-eksempel \(CSV\)/);
  assert.match(payrollSrc, /Eksportér til salary\.dk \(CSV\)/);
  assert.match(payrollSrc, /downloadPayrollCsv\(\s*selectedPeriod,\s*undefined,\s*"schedule_preview"\s*\)/);
});
