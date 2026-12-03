/**
 * Frontend unit & regression tests for Phase 26 (T154–T158):
 * - T154: PlanlaeggerPage weekend/opening-hours defaults & budget panel moved exclusively
 *   to LoenkontrolOgEksportPage.
 * - T155: VagtOgTeamChatPage handles `chat.read` WS events and displays Leveret / Læst receipts.
 * - T156: computeNavBadgeCounts calculates exact red badge counts for manager & staff roles,
 *   and AppShell renders navBadges across sidebar & mobile bottom tabs.
 * - T157: FravaerskalenderPage separates pending vacation (F?) vs pending unavailability (U?)
 *   with locked dark-mode contrast classes in index.css.
 * - T158: IndstillingerPage locks critical alerts ON and StempelOgTimerPage removes manual
 *   shift picker in favour of today's auto-bound shift.
 */

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { computeNavBadgeCounts } from "../src/context/NotificationContext.tsx";

const candidateRoots = [
  path.resolve(process.cwd(), "src"),
  path.resolve(process.cwd(), "frontend", "src"),
  path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "src"),
];
const frontendSrcRoot = candidateRoots.find((dir) => fs.existsSync(dir));
if (!frontendSrcRoot) {
  throw new Error(`Could not locate frontend/src from: ${candidateRoots.join(", ")}`);
}

function readSrc(relPath) {
  return fs.readFileSync(path.join(frontendSrcRoot, relPath), "utf8");
}

test("T154: ScheduleBudgetPanel moved out of PlanlaeggerPage into LoenkontrolOgEksportPage and weekend shift defaults adapt to opening hours", () => {
  const plannerSrc = readSrc("pages/PlanlaeggerPage.tsx");
  assert.equal(
    plannerSrc.includes("ScheduleBudgetPanel"),
    false,
    "PlanlaeggerPage must not render ScheduleBudgetPanel (moved exclusively to Lønkontrol)"
  );
  assert.match(plannerSrc, /getStoreHoursForDate/);
  assert.match(plannerSrc, /openingHours/);

  const payrollSrc = readSrc("pages/LoenkontrolOgEksportPage.tsx");
  assert.match(payrollSrc, /import \{ ScheduleBudgetPanel \}/);
  assert.match(payrollSrc, /<ScheduleBudgetPanel/);
});

test("T155: VagtOgTeamChatPage subscribes to chat.read WS event and renders Leveret/Læst receipts", () => {
  const chatSrc = readSrc("pages/VagtOgTeamChatPage.tsx");
  assert.match(chatSrc, /envelope\.event === "chat\.read"/);
  assert.match(chatSrc, /read_receipts/);
  assert.match(chatSrc, /Leveret/);
  assert.match(chatSrc, /CheckCheck/);
});

test("T156: computeNavBadgeCounts computes accurate action badge counts for both staff and manager", () => {
  const staffCounts = computeNavBadgeCounts({
    userId: "emp-freja",
    isManager: false,
    unreadChatCount: 2,
    announcements: [
      { id: "a1", author_id: "mgr-anna", is_read_by_me: false },
      { id: "a2", author_id: "mgr-anna", is_read_by_me: true },
    ],
    swapRequests: [
      { id: "s1", status: "AFVENTER_KOLLEGA", target_employee_id: "emp-freja", requester_id: "emp-maja", source_shift_id: "sh-1" },
      { id: "s2", status: "AFVENTER_CHEF", target_employee_id: "emp-freja", requester_id: "emp-freja", source_shift_id: "sh-claimed" },
    ],
    openShifts: [
      { is_eligible: true, shift: { id: "sh-open-1", employee: { id: "emp-maja" } } },
      { is_eligible: true, shift: { id: "sh-claimed", employee: { id: "emp-jasmina" } } },
      { is_eligible: false, shift: { id: "sh-inelig", employee: { id: "emp-maja" } } },
    ],
    confirmations: [
      { id: "c1", status: "AFVENTER_MEDARBEJDER", employee_id: "emp-freja" },
    ],
    unavailability: [{ id: "u1", status: "AFVENTER" }],
    sickReports: [{ id: "sr1", status: "AFVENTER_CHEF" }],
    timeEntries: [{ id: "te1", status: "AFVENTER_GODKENDELSE" }],
  });

  assert.equal(staffCounts["/chat"], 2);
  assert.equal(staffCounts["/opslagstavle"], 1);
  assert.equal(staffCounts["/vagtbytte"], 2); // 1 awaiting colleague reply + 1 unclaimed eligible open shift
  assert.equal(staffCounts["/min-vagtplan"], 1);
  assert.equal(staffCounts["/utilgaengelighed"], 0);
  assert.equal(staffCounts["/fravaer"], 0);
  assert.equal(staffCounts["/loenkontrol"], 0);

  const managerCounts = computeNavBadgeCounts({
    userId: "mgr-anna",
    isManager: true,
    unreadChatCount: 1,
    announcements: [
      { id: "a1", author_id: "mgr-anna", is_read_by_me: false },
    ],
    swapRequests: [
      { id: "s1", status: "AFVENTER_CHEF", target_employee_id: "emp-freja", requester_id: "emp-maja", source_shift_id: "sh-1" },
      { id: "s2", status: "AFVENTER_KOLLEGA", target_employee_id: "emp-freja", requester_id: "emp-maja", source_shift_id: "sh-2" },
    ],
    openShifts: [],
    confirmations: [],
    unavailability: [
      { id: "u1", status: "AFVENTER" },
      { id: "u2", status: "GODKENDT" },
    ],
    sickReports: [{ id: "sr1", status: "AFVENTER_CHEF" }],
    timeEntries: [
      { id: "te1", status: "AFVENTER_GODKENDELSE" },
      { id: "te2", status: "GODKENDT" },
    ],
  });

  assert.equal(managerCounts["/chat"], 1);
  assert.equal(managerCounts["/opslagstavle"], 0); // author's own announcement excluded
  assert.equal(managerCounts["/vagtbytte"], 1); // AFVENTER_CHEF swaps
  assert.equal(managerCounts["/utilgaengelighed"], 2); // 1 pending absence + 1 pending sick report (moved from /fravaer in T160)
  assert.equal(managerCounts["/fravaer"], 0); // Fraværskalender is strictly read-only (T160)
  assert.equal(managerCounts["/loenkontrol"], 1); // 1 pending time deviation

  const shellSrc = readSrc("components/AppShell.tsx");
  assert.match(shellSrc, /navBadges\[item\.to\]/);
});

test("T157: FravaerskalenderPage distinguishes F? vs U? with dark-mode safe CSS classes", () => {
  const calSrc = readSrc("pages/FravaerskalenderPage.tsx");
  assert.match(calSrc, /Afventer ferie \(F\?\)/);
  assert.match(calSrc, /Afventer utilg\. \(U\?\)/);
  assert.match(calSrc, /timeline-cell-pending-vac/);
  assert.match(calSrc, /timeline-cell-pending-unavail/);

  const css = readSrc("index.css");
  assert.ok(css.includes("html.dark .timeline-cell-pending-vac"));
  assert.ok(css.includes("html.dark .timeline-cell-pending-unavail"));
});

test("T158: IndstillingerPage locks critical alerts ON and StempelOgTimerPage removes manual shift picker", () => {
  const settingsSrc = readSrc("pages/IndstillingerPage.tsx");
  assert.match(settingsSrc, /Altid slået til/);
  assert.match(settingsSrc, /checked=\{true\}/);

  const timerSrc = readSrc("pages/StempelOgTimerPage.tsx");
  assert.equal(
    timerSrc.includes('id="shift-picker"'),
    false,
    "StempelOgTimerPage must not render a manual shift picker dropdown"
  );
  assert.match(timerSrc, /Ingen planlagt vagt i dag/);
});
