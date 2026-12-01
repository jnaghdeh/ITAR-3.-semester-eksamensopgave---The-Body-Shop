/**
 * Automated frontend regression tests for Batch 4 (T021):
 * - Typed `/api/v1` client (credentials, auth events, 409 warnings, 503 persistence,
 *   concurrent request ordering, buildUrl query merging)
 * - Same-origin `/ws` controller (zero query params, session.revoked, 4401, 4403,
 *   reconnect backoff, online recovery, ping/pong timeout, dispose/cross-user isolation)
 * - AuthSessionStore (stale fetch cancellation on logout/revocation, 503 user preservation,
 *   4403/403 password-change enforcement)
 * - NotificationStore (logout & user-switch wipe of notifications/toasts/timers, stale
 *   in-flight fetch rejection, WS user scoping & deduplication)
 * - AppShell route prefix matching
 */

import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, it } from "node:test";
import {
  ApiError,
  apiGet,
  apiPost,
  buildUrl,
  checkHealth,
  getApiConnectionState,
  resetApiClientStateForTests,
  subscribeApiAuthEvents,
} from "../src/api/client.ts";
import {
  WS_CLOSE_PASSWORD_CHANGE_REQUIRED,
  WS_CLOSE_PONG_TIMEOUT,
  WS_CLOSE_UNAUTHORIZED,
  buildSameOriginWebSocketUrl,
  createWebSocketController,
} from "../src/api/useWebSocket.ts";
import { AuthSessionStore } from "../src/context/AuthContext.tsx";
import { NotificationStore } from "../src/context/NotificationContext.tsx";
import { matchesNavRoute } from "../src/components/AppShell.tsx";

const ORIGINAL_FETCH = globalThis.fetch;

function makeJsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function makeUser(overrides = {}) {
  return {
    id: "11111111-1111-1111-1111-111111111111",
    full_name: "Freja Lindholm",
    email: "freja@bodyshift.dk",
    role: "BUTIKSMEDARBEJDER",
    competencies: ["ERFAREN"],
    is_active: true,
    contract_weekly_hours: 15,
    hourly_wage_dkk: 155,
    must_change_password: false,
    deactivated_at: null,
    created_at: "2026-12-01T08:00:00Z",
    ...overrides,
  };
}

function createDeferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

class FakeWebSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;
  static instances = [];

  constructor(url) {
    this.url = url;
    this.readyState = FakeWebSocket.CONNECTING;
    this.onopen = null;
    this.onmessage = null;
    this.onerror = null;
    this.onclose = null;
    this.sent = [];
    this.closeCalls = [];
    FakeWebSocket.instances.push(this);
  }

  send(data) {
    this.sent.push(data);
  }

  close(code = 1000, reason = "") {
    this.closeCalls.push({ code, reason });
    if (this.readyState === FakeWebSocket.CLOSED) return;
    this.readyState = FakeWebSocket.CLOSED;
    this.onclose?.({ code, reason });
  }

  emitOpen() {
    this.readyState = FakeWebSocket.OPEN;
    this.onopen?.({});
  }

  emitMessage(payload) {
    const data = typeof payload === "string" ? payload : JSON.stringify(payload);
    this.onmessage?.({ data });
  }

  emitServerClose(code, reason = "") {
    this.readyState = FakeWebSocket.CLOSED;
    this.onclose?.({ code, reason });
  }
}

// =============================================================================
// 1. API Client Regression Tests
// =============================================================================

describe("API client (frontend/src/api/client.ts)", () => {
  beforeEach(() => {
    resetApiClientStateForTests();
  });

  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH;
    resetApiClientStateForTests();
  });

  it("merges query parameters without producing duplicate question marks", () => {
    assert.equal(buildUrl("/health"), "/api/v1/health");
    assert.equal(buildUrl("/api/v1/health"), "/api/v1/health");
    assert.equal(
      buildUrl("/time-entries?period=2026-12", {
        status: "GODKENDT",
        empty: "",
        nil: null,
        undef: undefined,
      }),
      "/api/v1/time-entries?period=2026-12&status=GODKENDT"
    );
    assert.equal(
      buildUrl("/time-entries?period=2026-11", { period: "2026-12" }),
      "/api/v1/time-entries?period=2026-12"
    );
  });

  it("always sends credentials: include and emits 401 and 403 PASSWORD_CHANGE_REQUIRED auth events", async () => {
    const capturedCalls = [];
    const authEvents = [];
    subscribeApiAuthEvents((ev) => authEvents.push(ev));

    globalThis.fetch = async (url, init) => {
      capturedCalls.push({ url, init });
      if (url.endsWith("/health")) {
        return makeJsonResponse({ status: "ok", database: "connected" }, 200);
      }
      if (url.endsWith("/unauth")) {
        return makeJsonResponse(
          { code: "UNAUTHORIZED", detail: "Du skal være logget ind." },
          401
        );
      }
      return makeJsonResponse(
        { code: "PASSWORD_CHANGE_REQUIRED", detail: "Skift adgangskode først." },
        403
      );
    };

    const health = await checkHealth();
    assert.equal(health.status, "ok");
    assert.equal(capturedCalls[0].init.credentials, "include");

    await assert.rejects(
      () => apiGet("/unauth"),
      (err) => err instanceof ApiError && err.status === 401
    );
    await assert.rejects(
      () => apiGet("/needs-pw"),
      (err) =>
        err instanceof ApiError &&
        err.status === 403 &&
        err.code === "PASSWORD_CHANGE_REQUIRED"
    );

    assert.deepEqual(authEvents, [
      { type: "unauthorized", detail: "Du skal være logget ind." },
      {
        type: "password_change_required",
        detail: "Skift adgangskode først.",
      },
    ]);
  });

  it("extracts structured Danish ComplianceWarning arrays on HTTP 409", async () => {
    globalThis.fetch = async () =>
      makeJsonResponse(
        {
          code: "COMPLIANCE_VIOLATION",
          detail: "Handlingen blev blokeret pga. regelbrud.",
          warnings: [
            {
              rule_code: "REST_11H",
              severity: "BLOCKING",
              employee_id: "11111111-1111-1111-1111-111111111111",
              local_date: "2026-12-03",
              message_da: "Brud på 11-timers reglen.",
              can_override: true,
            },
          ],
        },
        409
      );

    await assert.rejects(
      () => apiPost("/schedules/1/shifts", { employee_id: "1" }),
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.status, 409);
        assert.equal(err.code, "COMPLIANCE_VIOLATION");
        assert.equal(err.warnings.length, 1);
        assert.equal(err.warnings[0].rule_code, "REST_11H");
        assert.equal(err.warnings[0].can_override, true);
        return true;
      }
    );
  });

  it("persists 503 outage across 404/422 errors and only clears on verified 2xx recovery", async () => {
    globalThis.fetch = async (url) => {
      if (url.endsWith("/down")) {
        return makeJsonResponse(
          { code: "DATABASE_UNAVAILABLE", detail: "Databasen er utilgængelig." },
          503
        );
      }
      if (url.endsWith("/missing")) {
        return makeJsonResponse({ code: "NOT_FOUND", detail: "Ikke fundet." }, 404);
      }
      if (url.endsWith("/invalid")) {
        return makeJsonResponse({ code: "VALIDATION_ERROR", detail: "Ugyldig." }, 422);
      }
      return makeJsonResponse({ status: "ok", database: "connected" }, 200);
    };

    await assert.rejects(() => apiGet("/down"));
    assert.equal(getApiConnectionState().isOutage, true);
    assert.equal(getApiConnectionState().statusCode, 503);

    // 404 and 422 must NOT clear an active database outage
    await assert.rejects(() => apiGet("/missing"));
    assert.equal(getApiConnectionState().isOutage, true);
    await assert.rejects(() => apiPost("/invalid", {}));
    assert.equal(getApiConnectionState().isOutage, true);

    // Verified 200 health check clears the outage
    await checkHealth();
    assert.equal(getApiConnectionState().isOutage, false);
  });

  it("preserves monotonic ordering for out-of-order concurrent outage and recovery responses", async () => {
    const req1 = createDeferred();
    const req2 = createDeferred();
    let call = 0;

    globalThis.fetch = () => {
      call += 1;
      return call === 1 ? req1.promise : req2.promise;
    };

    // Scenario A: older req1 starts first, newer req2 fails with 503, then stale req1 returns 200
    const p1 = apiGet("/slow-ok");
    const p2 = apiGet("/newer-503");

    req2.resolve(
      makeJsonResponse({ code: "DATABASE_UNAVAILABLE", detail: "DB nede" }, 503)
    );
    await assert.rejects(() => p2);
    assert.equal(getApiConnectionState().isOutage, true);

    req1.resolve(makeJsonResponse({ ok: true }, 200));
    await p1;
    // Stale req1 MUST NOT clear newer req2's outage
    assert.equal(getApiConnectionState().isOutage, true);

    // Scenario B: older req3 starts first, newer req4 recovers with 200, then stale req3 fails with network error
    const req3 = createDeferred();
    const req4 = createDeferred();
    call = 0;
    globalThis.fetch = () => {
      call += 1;
      return call === 1 ? req3.promise : req4.promise;
    };

    const p3 = apiGet("/stale-fail");
    const p4 = checkHealth();

    req4.resolve(makeJsonResponse({ status: "ok", database: "connected" }, 200));
    await p4;
    assert.equal(getApiConnectionState().isOutage, false);

    req3.reject(new TypeError("Failed to fetch"));
    await assert.rejects(() => p3);
    // Stale req3 MUST NOT re-open outage after newer verified recovery
    assert.equal(getApiConnectionState().isOutage, false);
  });
});

// =============================================================================
// 2. WebSocket Controller Regression Tests
// =============================================================================

describe("WebSocket controller (frontend/src/api/useWebSocket.ts)", () => {
  beforeEach(() => {
    FakeWebSocket.instances = [];
  });

  it("builds same-origin /ws URL with zero query parameters", () => {
    assert.equal(
      buildSameOriginWebSocketUrl({ protocol: "http:", host: "localhost:8080" }),
      "ws://localhost:8080/ws"
    );
    assert.equal(
      buildSameOriginWebSocketUrl({ protocol: "https:", host: "bodyshift.example.dk" }),
      "wss://bodyshift.example.dk/ws"
    );
  });

  it("handles session.revoked idempotently without reconnecting", async () => {
    const revocations = [];
    const statuses = [];
    const ctrl = createWebSocketController({
      url: "ws://localhost:8080/ws",
      WebSocketCtor: FakeWebSocket,
      onSessionRevoked: (reason) => revocations.push(reason),
      onStatusChange: (s) => statuses.push(s),
      initialReconnectDelayMs: 10,
      jitterFn: () => 0,
      addOnlineListener: () => {},
      removeOnlineListener: () => {},
    });

    ctrl.start();
    assert.equal(FakeWebSocket.instances.length, 1);
    const ws = FakeWebSocket.instances[0];
    ws.emitOpen();
    ws.emitMessage({
      event: "session.revoked",
      timestamp: "2026-12-01T12:00:00Z",
      data: { reason_da: "Din konto er blevet deaktiveret." },
    });
    // Server subsequently sends 4401 close
    ws.emitServerClose(WS_CLOSE_UNAUTHORIZED, "Unauthorized");

    await new Promise((r) => setTimeout(r, 30));
    assert.deepEqual(revocations, ["Din konto er blevet deaktiveret."]);
    assert.equal(FakeWebSocket.instances.length, 1);
    assert.equal(statuses.at(-1), "disconnected");
    ctrl.dispose();
  });

  it("triggers immediate revocation on close code 4401 and stops reconnecting", async () => {
    const revocations = [];
    const ctrl = createWebSocketController({
      url: "ws://localhost:8080/ws",
      WebSocketCtor: FakeWebSocket,
      onSessionRevoked: (reason) => revocations.push(reason),
      initialReconnectDelayMs: 10,
      jitterFn: () => 0,
      addOnlineListener: () => {},
      removeOnlineListener: () => {},
    });

    ctrl.start();
    FakeWebSocket.instances[0].emitServerClose(WS_CLOSE_UNAUTHORIZED, "Unauthorized");
    await new Promise((r) => setTimeout(r, 30));
    assert.equal(revocations.length, 1);
    assert.equal(FakeWebSocket.instances.length, 1);
    ctrl.dispose();
  });

  it("enforces password-change callback on close code 4403 without reconnecting", async () => {
    let pwRequiredCount = 0;
    const ctrl = createWebSocketController({
      url: "ws://localhost:8080/ws",
      WebSocketCtor: FakeWebSocket,
      onPasswordChangeRequired: () => {
        pwRequiredCount += 1;
      },
      initialReconnectDelayMs: 10,
      jitterFn: () => 0,
      addOnlineListener: () => {},
      removeOnlineListener: () => {},
    });

    ctrl.start();
    FakeWebSocket.instances[0].emitServerClose(
      WS_CLOSE_PASSWORD_CHANGE_REQUIRED,
      "Password change required"
    );
    await new Promise((r) => setTimeout(r, 30));
    assert.equal(pwRequiredCount, 1);
    assert.equal(FakeWebSocket.instances.length, 1);
    ctrl.dispose();
  });

  it("reconnects on transient disconnect, closes half-open sockets on pong timeout, and drops events after dispose", async () => {
    const events = [];
    let onlineHandler = null;
    const ctrl = createWebSocketController({
      url: "ws://localhost:8080/ws",
      WebSocketCtor: FakeWebSocket,
      onEvent: (ev) => events.push(ev),
      pingIntervalMs: 15,
      pongTimeoutMs: 15,
      initialReconnectDelayMs: 15,
      maxReconnectDelayMs: 50,
      jitterFn: () => 0,
      addOnlineListener: (h) => {
        onlineHandler = h;
      },
      removeOnlineListener: () => {
        onlineHandler = null;
      },
    });

    ctrl.start();
    const ws1 = FakeWebSocket.instances[0];
    ws1.emitOpen();

    // Wait for ping + pong timeout to close ws1 and trigger reconnect
    await new Promise((r) => setTimeout(r, 70));
    assert.ok(ws1.sent.includes("ping"));
    assert.ok(
      ws1.closeCalls.some((c) => c.code === WS_CLOSE_PONG_TIMEOUT),
      "Expected pong timeout to close half-open socket"
    );
    assert.ok(
      FakeWebSocket.instances.length >= 2,
      "Expected automatic reconnect after pong timeout"
    );

    const ws2 = FakeWebSocket.instances.at(-1);
    ws2.emitOpen();
    ws2.emitMessage({ event: "pong", timestamp: "2026-12-01T12:00:01Z", data: {} });
    ws2.emitMessage({
      event: "chat.message",
      timestamp: "2026-12-01T12:00:02Z",
      data: { id: "msg-1" },
    });
    assert.equal(events.length, 1);

    // Dispose (e.g. logout or user switch): late messages must be dropped
    ctrl.dispose();
    assert.equal(onlineHandler, null);
    ws2.emitMessage({
      event: "chat.message",
      timestamp: "2026-12-01T12:00:03Z",
      data: { id: "msg-late" },
    });
    assert.equal(events.length, 1);
  });
});

// =============================================================================
// 3. AuthSessionStore Regression Tests
// =============================================================================

describe("AuthSessionStore (frontend/src/context/AuthContext.tsx)", () => {
  it("prevents stale in-flight refreshUser from restoring a session after logout or revocation", async () => {
    const staleRefresh = createDeferred();
    let aborted = false;

    const store = new AuthSessionStore({
      fetchCurrentUser: (signal) => {
        signal?.addEventListener("abort", () => {
          aborted = true;
        });
        return staleRefresh.promise;
      },
      logoutSession: async () => {},
    });

    const refreshPromise = store.refreshUser();
    await store.signOut();
    assert.equal(aborted, true);
    assert.equal(store.getSnapshot().status, "unauthenticated");
    assert.equal(store.getSnapshot().user, null);

    // Stale response resolves after logout
    staleRefresh.resolve(makeUser());
    await refreshPromise;
    assert.equal(store.getSnapshot().status, "unauthenticated");
    assert.equal(store.getSnapshot().user, null);

    // Verify same protection on revocation
    const staleRefresh2 = createDeferred();
    const store2 = new AuthSessionStore({
      fetchCurrentUser: () => staleRefresh2.promise,
    });
    const p2 = store2.refreshUser();
    store2.handleSessionRevoked("Din konto er blevet deaktiveret.");
    staleRefresh2.resolve(makeUser());
    await p2;
    assert.equal(store2.getSnapshot().status, "unauthenticated");
    assert.equal(store2.getSnapshot().user, null);
    assert.equal(
      store2.getSnapshot().revocationMessage,
      "Din konto er blevet deaktiveret."
    );
  });

  it("preserves authenticated user across 503 outage and enforces markPasswordChangeRequired immediately", async () => {
    const freja = makeUser();
    let call = 0;
    const store = new AuthSessionStore({
      fetchCurrentUser: async () => {
        call += 1;
        if (call === 1) return freja;
        throw new ApiError({
          status: 503,
          code: "DATABASE_UNAVAILABLE",
          detail: "DB nede",
          isServiceOutage: true,
        });
      },
    });

    await store.refreshUser();
    assert.equal(store.getSnapshot().status, "authenticated");
    assert.equal(store.getSnapshot().user?.id, freja.id);

    // Transient 503 must not log user out
    await store.refreshUser();
    assert.equal(store.getSnapshot().status, "authenticated");
    assert.equal(store.getSnapshot().user?.id, freja.id);

    // 4403 / PASSWORD_CHANGE_REQUIRED immediately flips flag locally
    store.markPasswordChangeRequired();
    assert.equal(store.getSnapshot().user?.must_change_password, true);
  });
});

// =============================================================================
// 4. NotificationStore Regression Tests
// =============================================================================

describe("NotificationStore (frontend/src/context/NotificationContext.tsx)", () => {
  it("wipes private notifications, unread counts, toasts, and timers on logout and user switch", async () => {
    const userA = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
    const userB = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";

    const store = new NotificationStore({
      fetchNotifications: async () => ({
        unread_count: 1,
        items: [
          {
            id: "n-1",
            category: "DIRECT_CHAT",
            title_da: "Privat besked til A",
            body_da: "Fortrolig besked",
            link_path: "/chat",
            is_read: false,
            created_at: "2026-12-01T10:00:00Z",
          },
        ],
      }),
      toastTtlMs: 60000,
    });

    store.syncSession(userA, true);
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(store.getSnapshot().notifications.length, 1);
    assert.equal(store.getSnapshot().unreadCount, 1);

    // Live WS notification pushes private toast & starts timer
    store.handleWsEnvelope(
      {
        event: "notification.created",
        timestamp: "2026-12-01T10:01:00Z",
        data: {
          id: "n-2",
          category: "CRITICAL_SHIFT",
          title_da: "Akut vagtændring",
          body_da: "Kun til bruger A",
          link_path: "/min-vagtplan",
          is_read: false,
          created_at: "2026-12-01T10:01:00Z",
        },
      },
      userA
    );
    assert.equal(store.getSnapshot().toasts.length, 1);
    assert.equal(store.getSnapshot().toasts[0].variant, "warning");
    assert.equal(store.getSnapshot().unreadCount, 2);
    assert.equal(store.getActiveToastTimerCount(), 1);

    // Logout wipes everything including active toasts and timers
    store.syncSession(null, false);
    assert.equal(store.getSnapshot().notifications.length, 0);
    assert.equal(store.getSnapshot().unreadCount, 0);
    assert.equal(store.getSnapshot().toasts.length, 0);
    assert.equal(store.getActiveToastTimerCount(), 0);

    // Late WS event targeting User A after switching to User B is rejected
    store.syncSession(userB, true);
    const accepted = store.handleWsEnvelope(
      {
        event: "notification.created",
        timestamp: "2026-12-01T10:02:00Z",
        data: {
          id: "n-stale-a",
          category: "DIRECT_CHAT",
          title_da: "Stale A",
          body_da: "Må ikke ramme B",
          link_path: null,
          is_read: false,
          created_at: "2026-12-01T10:02:00Z",
        },
      },
      userA
    );
    assert.equal(accepted, false);
    store.dispose();
  });

  it("discards stale in-flight notification fetches after logout or user switch", async () => {
    const userA = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
    const userB = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
    const deferredA = createDeferred();
    const deferredB = createDeferred();
    let fetchCount = 0;

    const store = new NotificationStore({
      fetchNotifications: () => {
        fetchCount += 1;
        return fetchCount === 1 ? deferredA.promise : deferredB.promise;
      },
      toastTtlMs: 60000,
    });

    // User A starts loading notifications, then switches to User B before A finishes
    store.syncSession(userA, true);
    store.syncSession(userB, true);

    // Stale fetch for User A resolves first -> must be discarded
    deferredA.resolve({
      unread_count: 5,
      items: [
        {
          id: "user-a-secret",
          category: "DIRECT_CHAT",
          title_da: "User A",
          body_da: "Secret",
          link_path: null,
          is_read: false,
          created_at: "2026-12-01T10:00:00Z",
        },
      ],
    });
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(store.getSnapshot().notifications.length, 0);
    assert.equal(store.getSnapshot().unreadCount, 0);

    // User B's fetch resolves -> accepted
    deferredB.resolve({
      unread_count: 1,
      items: [
        {
          id: "user-b-item",
          category: "ANNOUNCEMENT",
          title_da: "User B",
          body_da: "Velkommen",
          link_path: "/opslagstavle",
          is_read: false,
          created_at: "2026-12-01T10:05:00Z",
        },
      ],
    });
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(store.getSnapshot().notifications.length, 1);
    assert.equal(store.getSnapshot().notifications[0].id, "user-b-item");
    assert.equal(store.getSnapshot().unreadCount, 1);
    store.dispose();
  });
});

// =============================================================================
// 5. AppShell Route Matching Regression Tests
// =============================================================================

describe("AppShell route matching (frontend/src/components/AppShell.tsx)", () => {
  it("matches exact and nested routes without false prefix collisions", () => {
    assert.equal(matchesNavRoute("/timer", "/timer"), true);
    assert.equal(matchesNavRoute("/timer/2026-12", "/timer"), true);
    assert.equal(matchesNavRoute("/timer-oversigt", "/timer"), false);
    assert.equal(matchesNavRoute("/min-vagtplan", "/min-vagtplan"), true);
    assert.equal(matchesNavRoute("/min-vagtplan-arkiv", "/min-vagtplan"), false);
  });
});
