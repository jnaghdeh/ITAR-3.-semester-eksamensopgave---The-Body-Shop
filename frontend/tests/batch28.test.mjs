/**
 * Frontend unit & regression tests for Batch 28 / Phase 25 (T149–T152):
 * - T149: Last-message preview formatting, internal pane scrolling (no whole-page scrollIntoView),
 *   and stable NotificationContext callbacks (preventing chat flicker/skeleton infinite loops).
 * - T150: Dark-mode CSS rules cover all translucent Tailwind surfaces, text-stone-950,
 *   purple acute-sickness accents, and shift-type pill contrast.
 * - T151: Swaps UI clarifies non-overridable double-booking vs overridable override and
 *   prominently highlights rejected swap requests.
 * - T152: PlanlaeggerPage recommends 09:45 default for Åbnevagt and UtilgaengelighedPage
 *   routes Butikschef to /fravaer ("Gå til godkendelse") on employee-submitted requests.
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
  throw new Error(`Could not locate frontend/src from: ${candidateRoots.join(", ")}`);
}

function readSrc(relPath) {
  return fs.readFileSync(path.join(frontendSrcRoot, relPath), "utf8");
}

test("T149: NotificationContext memoises action callbacks with useCallback to prevent chat reload loops", () => {
  const ctxSrc = readSrc("context/NotificationContext.tsx");
  assert.match(ctxSrc, /const refreshNotifications = useCallback\(/);
  assert.match(ctxSrc, /const markChatThreadReadLocally = useCallback\(/);
  assert.match(ctxSrc, /const markAsRead = useCallback\(/);
});

test("T149: VagtOgTeamChatPage scrolls only internal messages container and renders last_message preview", () => {
  const chatSrc = readSrc("pages/VagtOgTeamChatPage.tsx");
  assert.equal(
    chatSrc.includes("scrollIntoView"),
    false,
    "VagtOgTeamChatPage must not call scrollIntoView (prevents whole-page auto-scroll)"
  );
  assert.match(chatSrc, /messagesContainerRef\.current/);
  assert.match(chatSrc, /container\.scrollTop\s*=\s*container\.scrollHeight/);
  assert.match(chatSrc, /thread\.last_message/);
  assert.match(chatSrc, /formatLastMessagePreview/);
});

test("T150: index.css dark-mode rules cover translucent surfaces, text-stone-950, purple buttons, and shift badges", () => {
  const css = readSrc("index.css");
  const requiredSelectors = [
    "html.dark .text-stone-950",
    "html.dark .bg-stone-50\\/40",
    "html.dark .bg-stone-50\\/80",
    "html.dark .bg-stone-50\\/90",
    "html.dark .bg-brand-50\\/50",
    "html.dark .bg-brand-50\\/70",
    "html.dark .bg-brand-50\\/80",
    "html.dark .bg-emerald-50\\/80",
    "html.dark .bg-purple-50\\/80",
    "html.dark .text-purple-950",
    "html.dark .bg-red-50\\/30",
    "html.dark .shift-type-badge",
  ];
  for (const selector of requiredSelectors) {
    assert.ok(
      css.includes(selector),
      `Expected dark mode CSS selector missing in index.css: ${selector}`
    );
  }
});

test("T151: LedigeVagterOgByttePage highlights rejected swaps and clarifies non-overridable double-booking", () => {
  const swapSrc = readSrc("pages/LedigeVagterOgByttePage.tsx");
  assert.match(swapSrc, /Kan ikke godkendes \(dobbeltbooking\)/);
  assert.match(swapSrc, /Blokeret – dobbeltbooking kan ikke tilsidesættes/);
  assert.match(swapSrc, /Afvist af butikschefen/);
  assert.match(swapSrc, /hasOwnPendingClaim/);
});

test("T152: PlanlaeggerPage defaults Åbnevagt to 09:45 and UtilgaengelighedPage provides manager approval controls (moved in T160)", () => {
  const plannerSrc = readSrc("pages/PlanlaeggerPage.tsx");
  assert.match(plannerSrc, /start_time:\s*"09:45"/);
  assert.match(plannerSrc, /case "AABNEVAGT":/);

  const unavailSrc = readSrc("pages/UtilgaengelighedPage.tsx");
  assert.match(unavailSrc, /reviewVacationWish/);
  assert.match(unavailSrc, /handleApproveAbsenceRecord/);
});
