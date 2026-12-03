/**
 * Frontend unit & regression tests for Phase 30 / Batch 34 (T173–T175):
 * - T173: `mergeContiguousTeamShifts` visually merges adjacent non-sick, non-open
 *   same-day shifts for the same employee in Teamoversigt (Day, Week, Month views)
 *   without mutating underlying shift records or merging sick/open/split shifts.
 * - T174: Per-user W3C Web Push binding — `AuthSessionStore.signOut()` unbinds the
 *   current device endpoint BEFORE `logoutSession()`, and login/session restore
 *   re-syncs or clears browser PushManager subscriptions strictly for the active user.
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

import { AuthSessionStore } from "../src/context/AuthContext.tsx";
import { mergeContiguousTeamShifts } from "../src/utils/teamShifts.ts";
import {
  base64UrlToUint8Array,
  syncDevicePushSubscriptionForUser,
  unbindCurrentDevicePushSubscription,
} from "../src/utils/webPush.ts";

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

function makeShift(overrides = {}) {
  return {
    id: "shift-1",
    schedule_id: "sched-1",
    shift_type_id: "type-mid",
    shift_type_code: "MELLEMVAGT",
    shift_type_name_da: "Mellemvagt",
    color_hex: "#0EA5E9",
    employee: {
      id: "emp-laura",
      full_name: "Laura Bjerre",
      role: "BUTIKSMEDARBEJDER",
      competencies: ["ERFAREN"],
      is_active: true,
    },
    local_date: "2026-12-04",
    starts_at: "2026-12-04T09:00:00Z", // 10:00 CET
    ends_at: "2026-12-04T13:30:00Z", // 14:30 CET
    break_minutes: 0,
    open_status: "NONE",
    is_sick_reported: false,
    notes: null,
    co_workers: [],
    warnings: [],
    pending_confirmation_id: null,
    version: 1,
    ...overrides,
  };
}

function makeFakeSubscription({
  endpoint = "https://web.push.apple.com/device-1",
  vapidKey = "AQIDBAUGBwgJCgsMDQ4PEA",
  p256dh = "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQ",
  auth = "tBHItJI5svbpez7KI4CCXg",
} = {}) {
  let unsubscribed = false;
  return {
    endpoint,
    options: {
      applicationServerKey: vapidKey
        ? base64UrlToUint8Array(vapidKey).buffer
        : null,
    },
    getKey(name) {
      if (name === "p256dh") {
        return base64UrlToUint8Array(p256dh).buffer;
      }
      if (name === "auth") {
        return base64UrlToUint8Array(auth).buffer;
      }
      return null;
    },
    async unsubscribe() {
      unsubscribed = true;
      return true;
    },
    wasUnsubscribed() {
      return unsubscribed;
    },
  };
}

describe("T173: Teamoversigt contiguous shift visual merging", () => {
  it("merges adjacent same-day shifts for Laura (10:00–14:30 + 14:30–19:00) into one 10:00–19:00 entry", () => {
    const claimedMorning = makeShift({
      id: "shift-morning",
      shift_type_code: "AABNEVAGT",
      shift_type_name_da: "Åbnevagt",
      color_hex: "#0D9488",
      starts_at: "2026-12-04T09:00:00Z",
      ends_at: "2026-12-04T13:30:00Z",
      break_minutes: 0,
      notes: "Overtaget sygevagt",
      co_workers: [
        {
          id: "emp-jasmina",
          full_name: "Jasmina El-Khoury",
          role: "BUTIKSMEDARBEJDER",
          competencies: ["AABNE_LUKKEANSVARLIG"],
          is_active: true,
        },
      ],
    });
    const ownEvening = makeShift({
      id: "shift-evening",
      shift_type_code: "LUKKEVAGT",
      shift_type_name_da: "Lukkevagt",
      color_hex: "#7C3AED",
      starts_at: "2026-12-04T13:30:00Z",
      ends_at: "2026-12-04T18:00:00Z",
      break_minutes: 30,
      notes: "Lukkeansvar",
      co_workers: [
        {
          id: "emp-freja",
          full_name: "Freja Lindholm",
          role: "BUTIKSMEDARBEJDER",
          competencies: ["ERFAREN"],
          is_active: true,
        },
      ],
    });

    // Pass unsorted to prove sorting works reliably
    const result = mergeContiguousTeamShifts([ownEvening, claimedMorning]);
    assert.equal(result.length, 1);
    assert.equal(result[0].id, "shift-morning");
    assert.equal(result[0].starts_at, "2026-12-04T09:00:00Z");
    assert.equal(result[0].ends_at, "2026-12-04T18:00:00Z");
    assert.equal(result[0].shift_type_name_da, "Åbnevagt + Lukkevagt");
    assert.equal(result[0].break_minutes, 30);
    assert.equal(result[0].notes, "Overtaget sygevagt · Lukkeansvar");
    assert.equal(result[0].co_workers.length, 2);

    // Original shift objects must remain unmutated
    assert.equal(claimedMorning.ends_at, "2026-12-04T13:30:00Z");
    assert.equal(ownEvening.starts_at, "2026-12-04T13:30:00Z");
  });

  it("merges three consecutive shifts and deduplicates identical shift-type labels", () => {
    const s1 = makeShift({
      id: "s1",
      shift_type_name_da: "Mellemvagt",
      starts_at: "2026-12-04T09:00:00Z",
      ends_at: "2026-12-04T11:00:00Z",
      break_minutes: 0,
    });
    const s2 = makeShift({
      id: "s2",
      shift_type_name_da: "Mellemvagt",
      starts_at: "2026-12-04T11:00:00Z",
      ends_at: "2026-12-04T14:00:00Z",
      break_minutes: 15,
    });
    const s3 = makeShift({
      id: "s3",
      shift_type_name_da: "Lukkevagt",
      starts_at: "2026-12-04T14:00:00Z",
      ends_at: "2026-12-04T18:00:00Z",
      break_minutes: 15,
    });

    const result = mergeContiguousTeamShifts([s1, s2, s3]);
    assert.equal(result.length, 1);
    assert.equal(result[0].starts_at, "2026-12-04T09:00:00Z");
    assert.equal(result[0].ends_at, "2026-12-04T18:00:00Z");
    assert.equal(result[0].shift_type_name_da, "Mellemvagt + Lukkevagt");
    assert.equal(result[0].break_minutes, 30);
  });

  it("keeps non-adjacent split shifts, sick shifts, open shifts, unassigned shifts, and different employees separate", () => {
    const splitA = makeShift({
      id: "split-a",
      starts_at: "2026-12-04T08:00:00Z",
      ends_at: "2026-12-04T10:00:00Z",
    });
    const splitB = makeShift({
      id: "split-b",
      starts_at: "2026-12-04T14:00:00Z",
      ends_at: "2026-12-04T18:00:00Z",
    });
    const sickAdjacent = makeShift({
      id: "sick-adj",
      starts_at: "2026-12-04T10:00:00Z",
      ends_at: "2026-12-04T14:00:00Z",
      is_sick_reported: true,
    });
    const openAdjacent = makeShift({
      id: "open-adj",
      starts_at: "2026-12-04T10:00:00Z",
      ends_at: "2026-12-04T14:00:00Z",
      open_status: "LEDIG_VAGT",
    });
    const unassignedA = makeShift({
      id: "unassigned-a",
      employee: null,
      starts_at: "2026-12-04T09:00:00Z",
      ends_at: "2026-12-04T13:00:00Z",
    });
    const unassignedB = makeShift({
      id: "unassigned-b",
      employee: null,
      starts_at: "2026-12-04T13:00:00Z",
      ends_at: "2026-12-04T18:00:00Z",
    });
    const frejaShift = makeShift({
      id: "freja-shift",
      employee: {
        id: "emp-freja",
        full_name: "Freja Lindholm",
        role: "BUTIKSMEDARBEJDER",
        competencies: ["ERFAREN"],
        is_active: true,
      },
      starts_at: "2026-12-04T10:00:00Z",
      ends_at: "2026-12-04T14:00:00Z",
    });

    const result = mergeContiguousTeamShifts([
      splitA,
      splitB,
      sickAdjacent,
      openAdjacent,
      unassignedA,
      unassignedB,
      frejaShift,
    ]);
    assert.equal(result.length, 7);
  });

  it("TeamoversigtPage applies mergeContiguousTeamShifts to shiftsByDate (Day, Week, Month)", () => {
    const pageSrc = readSrc("pages/TeamoversigtPage.tsx");
    assert.match(pageSrc, /import\s*\{\s*mergeContiguousTeamShifts\s*\}\s*from\s*"\.\.\/utils\/teamShifts"/);
    assert.match(pageSrc, /mergeContiguousTeamShifts\(filteredShifts\)/);
  });
});

describe("T174: Per-user W3C Web Push binding on signOut and account switch", () => {
  it("AuthSessionStore.signOut unbinds device push subscription BEFORE calling logoutSession", async () => {
    const order = [];
    const store = new AuthSessionStore({
      unbindDevicePushSubscription: async () => {
        order.push("unbind-push");
      },
      logoutSession: async () => {
        order.push("logout");
      },
    });

    await store.signOut();
    assert.deepEqual(order, ["unbind-push", "logout"]);
    assert.equal(store.getSnapshot().status, "unauthenticated");

    // Failure during push unbinding must NEVER block logout
    const order2 = [];
    const store2 = new AuthSessionStore({
      unbindDevicePushSubscription: async () => {
        order2.push("unbind-fail");
        throw new Error("Network blip");
      },
      logoutSession: async () => {
        order2.push("logout");
      },
    });
    await store2.signOut();
    assert.deepEqual(order2, ["unbind-fail", "logout"]);
  });

  it("unbindCurrentDevicePushSubscription deletes endpoint from backend and falls back to browser unsubscribe on failure", async () => {
    const deletedEndpoints = [];
    const subOk = makeFakeSubscription({
      endpoint: "https://web.push.apple.com/anna-iphone",
    });

    const handled = await unbindCurrentDevicePushSubscription({
      unsubscribeBrowser: false,
      deps: {
        isSupported: () => true,
        getExistingSubscription: async () => subOk,
        deletePushSubscription: async (ep) => {
          deletedEndpoints.push(ep);
        },
      },
    });
    assert.equal(handled, true);
    assert.deepEqual(deletedEndpoints, [
      "https://web.push.apple.com/anna-iphone",
    ]);
    assert.equal(subOk.wasUnsubscribed(), false);

    // If backend DELETE fails (e.g. session already expired), must unsubscribe browser PushManager
    const subFallback = makeFakeSubscription({
      endpoint: "https://web.push.apple.com/anna-expired",
    });
    await unbindCurrentDevicePushSubscription({
      unsubscribeBrowser: false,
      deps: {
        isSupported: () => true,
        getExistingSubscription: async () => subFallback,
        deletePushSubscription: async () => {
          throw new Error("401");
        },
      },
    });
    assert.equal(subFallback.wasUnsubscribed(), true);
  });

  it("syncDevicePushSubscriptionForUser re-binds active subscription to newly logged-in user when web_push_enabled=true", async () => {
    const registered = [];
    const vapidKey = "AQIDBAUGBwgJCgsMDQ4PEA";
    const activeSub = makeFakeSubscription({
      endpoint: "https://web.push.apple.com/shared-phone",
      vapidKey,
    });

    const outcome = await syncDevicePushSubscriptionForUser({
      deps: {
        isSupported: () => true,
        isSecureContext: () => true,
        getNotificationPermission: () => "granted",
        getExistingSubscription: async () => activeSub,
        subscribeWithVapidKey: async () => activeSub,
        fetchNotificationPreferences: async () => ({
          mute_group_chat: false,
          quiet_on_days_off: true,
          receive_critical_shift_alerts: true,
          web_push_enabled: true,
        }),
        fetchVapidPublicKey: async () => ({ vapid_public_key: vapidKey }),
        registerPushSubscription: async (payload) => {
          registered.push(payload);
          return payload;
        },
        deletePushSubscription: async () => {},
      },
    });

    assert.equal(outcome, "bound");
    assert.equal(registered.length, 1);
    assert.equal(
      registered[0].endpoint,
      "https://web.push.apple.com/shared-phone"
    );
    assert.equal(activeSub.wasUnsubscribed(), false);
  });

  it("syncDevicePushSubscriptionForUser clears stale device subscription when newly logged-in user has web_push_enabled=false", async () => {
    const deleted = [];
    const staleAnnaSub = makeFakeSubscription({
      endpoint: "https://web.push.apple.com/anna-stale-phone",
    });

    const outcome = await syncDevicePushSubscriptionForUser({
      deps: {
        isSupported: () => true,
        isSecureContext: () => true,
        getNotificationPermission: () => "granted",
        getExistingSubscription: async () => staleAnnaSub,
        subscribeWithVapidKey: async () => {
          throw new Error("Must not subscribe when web_push_enabled=false");
        },
        fetchNotificationPreferences: async () => ({
          mute_group_chat: false,
          quiet_on_days_off: true,
          receive_critical_shift_alerts: true,
          web_push_enabled: false,
        }),
        fetchVapidPublicKey: async () => {
          throw new Error("Must not fetch VAPID when web_push_enabled=false");
        },
        registerPushSubscription: async () => {
          throw new Error("Must not register when web_push_enabled=false");
        },
        deletePushSubscription: async (ep) => {
          deleted.push(ep);
        },
      },
    });

    assert.equal(outcome, "unbound");
    assert.deepEqual(deleted, [
      "https://web.push.apple.com/anna-stale-phone",
    ]);
    assert.equal(staleAnnaSub.wasUnsubscribed(), true);
  });

  it("client, NotificationContext, and IndstillingerPage wire DELETE /notifications/push-subscriptions and per-user sync", () => {
    const clientSrc = readSrc("api/client.ts");
    assert.match(clientSrc, /export function deletePushSubscription\(/);
    assert.match(clientSrc, /apiDelete<void>\("\/notifications\/push-subscriptions"/);

    const notifCtxSrc = readSrc("context/NotificationContext.tsx");
    assert.match(notifCtxSrc, /syncDevicePushSubscriptionForUser/);

    const settingsSrc = readSrc("pages/IndstillingerPage.tsx");
    assert.match(settingsSrc, /unbindCurrentDevicePushSubscription/);
  });
});
