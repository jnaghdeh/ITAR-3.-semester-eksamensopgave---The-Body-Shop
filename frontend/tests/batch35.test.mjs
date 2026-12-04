/**
 * Frontend unit & regression tests for Phase 31 / Batch 35 (T176–T179):
 * - T176: Renamed Danish navigation labels (*Fraværsanmodning*, *Vagtoversigt*, *Chat* while
 *   keeping *Timer* in the mobile bottom bar), route aliases (`/vagtoversigt`, `/fravaersanmodning`),
 *   staff default tab `"NEW"` (*Nyt bytte*) in LedigeVagterOgByttePage, and ~1.5 s animated
 *   auto-fill loading feedback in PlanlaeggerPage.
 * - T177: Streamlined elongated shift cards on MinVagtplanPage with today-only inline
 *   *Stempel ind* / *Stempel ud* / finished status on the right, compact checklist dialog,
 *   no co-workers/Vagtchat/Meld syg on front-page cards, and row link into *Vagtoversigt*.
 * - T178: Expanded *Vagtoversigt* (TeamoversigtPage) defaulting to `"MINE"` for regular staff
 *   and `"ALL"` for Butikschef, deep-link opening (`?date=...&shiftId=...`), and clickable
 *   native `<dialog>` shift detail modal with co-workers, checklist, Vagtchat, Byt vagt & Meld syg.
 * - T179: Simplified *Lønkontrol & eksport* defaulting to `"ACTION_NEEDED"` (*Kræver kontrol*)
 *   when blocking items exist, date-grouped chronological sections, compact summary strip,
 *   and collapsed-by-default `<details>` wrapping `ScheduleBudgetPanel` at the bottom.
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

import { matchesNavRoute } from "../src/components/AppShell.tsx";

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

describe("T176: Navigation renames, default Nyt bytte tab, and auto-fill loading state", () => {
  it("AppShell uses Vagtoversigt, Chat, Fraværsanmodning and keeps Timer in bottom bar", () => {
    const shellSrc = readSrc("components/AppShell.tsx");
    assert.match(shellSrc, /to:\s*"\/teamoversigt",\s*label:\s*"Vagtoversigt"/);
    assert.match(shellSrc, /to:\s*"\/chat",\s*label:\s*"Chat"/);
    assert.match(shellSrc, /to:\s*"\/utilgaengelighed",\s*label:\s*"Fraværsanmodning"/);
    assert.match(shellSrc, /to:\s*"\/timer",\s*label:\s*"Stempel & timer",\s*shortLabel:\s*"Timer"/);
    assert.equal(shellSrc.includes('label: "Teamoversigt"'), false);
    assert.equal(shellSrc.includes('label: "Utilgængelighed"'), false);
    assert.equal(shellSrc.includes('label: "Vagt- og teamchat"'), false);

    assert.equal(matchesNavRoute("/vagtoversigt", "/teamoversigt"), true);
    assert.equal(matchesNavRoute("/fravaersanmodning", "/utilgaengelighed"), true);
  });

  it("App.tsx provides route aliases /vagtoversigt and /fravaersanmodning", () => {
    const appSrc = readSrc("App.tsx");
    assert.match(appSrc, /path="\/vagtoversigt"/);
    assert.match(appSrc, /path="\/fravaersanmodning"/);
  });

  it("FravaerskalenderPage and UtilgaengelighedPage reflect Fraværsanmodning naming", () => {
    const calSrc = readSrc("pages/FravaerskalenderPage.tsx");
    assert.match(calSrc, /Godkendelser håndteres under Fraværsanmodning/);

    const reqSrc = readSrc("pages/UtilgaengelighedPage.tsx");
    assert.match(reqSrc, /Fraværsanmodning/);
  });

  it("LedigeVagterOgByttePage defaults to NEW tab for non-managers and supports ?tab=&shiftId= deep links", () => {
    const swapSrc = readSrc("pages/LedigeVagterOgByttePage.tsx");
    assert.match(swapSrc, /useSearchParams/);
    assert.match(swapSrc, /isManager \? "APPROVALS" : "NEW"/);
    assert.match(swapSrc, /requestedShiftId/);
  });

  it("PlanlaeggerPage displays an animated loading state for at least ~1.5s on auto-fill", () => {
    const plannerSrc = readSrc("pages/PlanlaeggerPage.tsx");
    assert.match(plannerSrc, /setTimeout\(resolve,\s*1500\)/);
    assert.match(plannerSrc, /Beregner lovlig vagtplan/);
    assert.match(plannerSrc, /Loader2/);
  });
});

describe("T177: Streamlined MinVagtplanPage with today-only inline clock-in/out & row link", () => {
  it("renders elongated rows linking to Vagtoversigt with checklist dialog and inline clock-in/out", () => {
    const src = readSrc("pages/MinVagtplanPage.tsx");
    assert.match(src, /Vagtoversigt/);
    assert.match(src, /\/teamoversigt\?date=\$\{shift\.local_date\}&shiftId=\$\{shift\.id\}/);
    assert.match(src, /clockInTimeEntry/);
    assert.match(src, /clockOutTimeEntry/);
    assert.match(src, /Stempel ind/);
    assert.match(src, /Stempel ud/);
    assert.match(src, /Stemplet ud/);
    assert.match(src, /<dialog[\s\S]*checklistDialogRef/);

    // Front-page shift cards must NOT render inline co-worker rosters anymore
    assert.equal(src.includes("På vagt sammen med:"), false);
  });
});

describe("T178: Vagtoversigt defaults to own shifts for staff and opens rich detail dialog", () => {
  it("defaults employeeFilter to MINE for staff and ALL for managers with clickable detail modal", () => {
    const src = readSrc("pages/TeamoversigtPage.tsx");
    assert.match(src, /isManager \? "ALL" : "MINE"/);
    assert.match(src, /Vagtoversigt/);
    assert.match(src, /<dialog[\s\S]*detailDialogRef/);
    assert.match(src, /safe-modal/);
    assert.match(src, /På vagt sammen med/);
    assert.match(src, /ShiftChecklistHandoverPanel/);
    assert.match(src, /\/chat\?shiftId=\$\{primaryShift\.id\}/);
    assert.match(src, /\/vagtbytte\?tab=NEW&shiftId=\$\{primaryShift\.id\}/);
    assert.match(src, /createSickReport/);
  });
});

describe("T179: Simplified date-grouped LoenkontrolOgEksportPage", () => {
  it("defaults to ACTION_NEEDED when blocking items exist, hides Godkend on GODKENDT entries, groups by date, and wraps budget in collapsed <details>", () => {
    const src = readSrc("pages/LoenkontrolOgEksportPage.tsx");
    assert.match(src, /useState<StatusFilter>\("ACTION_NEEDED"\)/);
    assert.match(src, /data\.blocking_count > 0 \? "ACTION_NEEDED" : "ALL"/);
    assert.match(src, /groupedEntriesByDate/);
    assert.match(src, /const isAlreadyApproved = entry\.status === "GODKENDT"/);
    assert.match(src, /canQuickApprove && !isAlreadyApproved/);
    assert.match(src, /Vis tillægsfordeling/);
    assert.match(
      src,
      /<details[\s\S]*Normtimer &amp; estimeret lønbudget[\s\S]*<ScheduleBudgetPanel/
    );
  });

  it("LoginPage and ChangePasswordPage support IME-safe Enter-to-submit from input fields", () => {
    const loginSrc = readSrc("pages/LoginPage.tsx");
    assert.match(loginSrc, /e\.key === "Enter"/);
    assert.match(loginSrc, /requestSubmit\(\)/);
    assert.match(loginSrc, /enterKeyHint="go"/);

    const cpSrc = readSrc("pages/ChangePasswordPage.tsx");
    assert.match(cpSrc, /e\.key === "Enter"/);
    assert.match(cpSrc, /requestSubmit\(\)/);
  });
});
