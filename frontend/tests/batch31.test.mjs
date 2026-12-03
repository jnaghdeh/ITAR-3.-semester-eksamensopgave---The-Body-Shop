/**
 * Frontend unit & regression tests for Phase 27 / Batch 31 (T160–T164):
 * - T160: FravaerskalenderPage is strictly read-only; UtilgaengelighedPage hosts manager
 *   approve/reject + 409 VACATION_SHIFT_CONFLICT modal; pending-action badge moved to
 *   /utilgaengelighed (0 on /fravaer).
 * - T161: LoenkontrolOgEksportPage places ScheduleBudgetPanel at the bottom after time entries.
 * - T162 & T163: Auto-released sick shifts surface red error toast when 0 eligible colleagues
 *   exist and green success toast when > 0 eligible colleagues exist.
 * - T164: NotificationStore.markAllAsRead() optimistically clears unreadCount & calls
 *   markAllNotificationsRead; NotificationBell renders "Markér alt som læst".
 */

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  NotificationStore,
  computeNavBadgeCounts,
} from "../src/context/NotificationContext.tsx";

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

test("T160: FravaerskalenderPage is strictly read-only and UtilgaengelighedPage owns manager approvals & badge", () => {
  const calSrc = readSrc("pages/FravaerskalenderPage.tsx");
  assert.equal(
    calSrc.includes("reviewVacationWish"),
    false,
    "FravaerskalenderPage must not import or call reviewVacationWish"
  );
  assert.equal(
    calSrc.includes("handleApproveVacation"),
    false,
    "FravaerskalenderPage must not contain approve handler"
  );
  assert.equal(
    calSrc.includes("reject-vacation-title"),
    false,
    "FravaerskalenderPage must not render a reject modal"
  );
  assert.equal(
    calSrc.includes("conflict-shifts-title"),
    false,
    "FravaerskalenderPage must not render a conflicting-shifts modal"
  );

  const unavailSrc = readSrc("pages/UtilgaengelighedPage.tsx");
  assert.match(unavailSrc, /reviewVacationWish/);
  assert.match(unavailSrc, /VACATION_SHIFT_CONFLICT/);
  assert.match(unavailSrc, /conflict-shifts-title/);
  assert.match(unavailSrc, /reject-absence-title/);
  assert.equal(
    unavailSrc.includes("Gå til godkendelse"),
    false,
    "UtilgaengelighedPage must replace the old redirect button with inline approvals"
  );

  const mgrCounts = computeNavBadgeCounts({
    userId: "mgr-anna",
    isManager: true,
    unreadChatCount: 0,
    announcements: [],
    swapRequests: [],
    openShifts: [],
    confirmations: [],
    unavailability: [{ id: "u1", status: "AFVENTER" }],
    sickReports: [{ id: "s1", status: "AFVENTER_CHEF" }],
    timeEntries: [],
  });
  assert.equal(mgrCounts["/utilgaengelighed"], 2);
  assert.equal(mgrCounts["/fravaer"], 0);
});

test("T161: LoenkontrolOgEksportPage renders ScheduleBudgetPanel below the time-entries section", () => {
  const payrollSrc = readSrc("pages/LoenkontrolOgEksportPage.tsx");
  const entriesSectionIdx = payrollSrc.indexOf(
    'aria-label="Tidsregistreringer i lønperioden"'
  );
  const budgetPanelIdx = payrollSrc.indexOf("<ScheduleBudgetPanel");
  assert.ok(entriesSectionIdx > 0, "Expected time-entries section in LoenkontrolOgEksportPage");
  assert.ok(budgetPanelIdx > 0, "Expected ScheduleBudgetPanel in LoenkontrolOgEksportPage");
  assert.ok(
    budgetPanelIdx > entriesSectionIdx,
    "ScheduleBudgetPanel must be rendered after the time-entries section at the bottom of the page"
  );
});

test("T162 & T163: Sick shift release shows red error toast when 0 eligible colleagues and green success when > 0", () => {
  const swapSrc = readSrc("pages/LedigeVagterOgByttePage.tsx");
  assert.match(swapSrc, /variant:\s*count > 0 \? "success" : "error"/);

  const unavailSrc = readSrc("pages/UtilgaengelighedPage.tsx");
  assert.match(unavailSrc, /eligible_colleagues_notified/);
  assert.match(unavailSrc, /variant:\s*notifiedCount > 0 \? "success" : "error"/);
  assert.match(
    unavailSrc,
    /Ingen ledige kolleger opfylder alle vagtens kompetence- og arbejdstidsregler i øjeblikket\./
  );
});

test("T164: NotificationStore.markAllAsRead marks all items read and NotificationBell renders Markér alt som læst", async () => {
  let apiCalled = 0;
  const store = new NotificationStore({
    fetchNotifications: async () => ({
      unread_count: 2,
      items: [
        {
          id: "n-1",
          category: "CRITICAL_SHIFT",
          title_da: "Ny vagtplan",
          body_da: "December er udgivet.",
          link_path: "/min-vagtplan",
          is_read: false,
          created_at: "2026-12-03T10:00:00Z",
        },
        {
          id: "n-2",
          category: "ANNOUNCEMENT",
          title_da: "Nyt opslag",
          body_da: "Kampagne klar.",
          link_path: "/opslagstavle",
          is_read: false,
          created_at: "2026-12-03T11:00:00Z",
        },
      ],
    }),
    markNotificationRead: async () => {
      throw new Error("Should not be called");
    },
    markAllNotificationsRead: async () => {
      apiCalled += 1;
      return { marked_read_count: 2, unread_count: 0 };
    },
    toastTtlMs: 6000,
  });

  store.syncSession("user-1", true);
  await store.refreshNotifications();
  assert.equal(store.getSnapshot().unreadCount, 2);

  await store.markAllAsRead();
  assert.equal(apiCalled, 1);
  assert.equal(store.getSnapshot().unreadCount, 0);
  assert.equal(
    store.getSnapshot().notifications.every((n) => n.is_read),
    true
  );
  store.dispose();

  const bellSrc = readSrc("components/NotificationBell.tsx");
  assert.match(bellSrc, /Markér alt som læst/);
  assert.match(bellSrc, /markAllAsRead/);
});
