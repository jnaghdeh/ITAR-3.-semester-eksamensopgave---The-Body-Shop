/**
 * Frontend unit tests for Batch 27 / Phase 23 (T143–T145):
 * - T144: Light/dark/system theme preference resolution and localStorage persistence.
 * - T145: NotificationStore.markChatThreadReadLocally decrements bell unreadCount
 *   only for matching chat notifications while preserving non-chat alerts.
 */

import test from "node:test";
import assert from "node:assert/strict";
import { NotificationStore } from "../src/context/NotificationContext.tsx";
import {
  THEME_STORAGE_KEY,
  applyThemePreference,
  getStoredThemePreference,
  resolveEffectiveTheme,
  setThemePreference,
} from "../src/utils/theme.ts";

test("T144: resolveEffectiveTheme respects system, light, and dark modes", () => {
  assert.equal(resolveEffectiveTheme("light", true), "light");
  assert.equal(resolveEffectiveTheme("dark", false), "dark");
  assert.equal(resolveEffectiveTheme("system", true), "dark");
  assert.equal(resolveEffectiveTheme("system", false), "light");
});

test("T144: setThemePreference persists to localStorage and toggles .dark + colorScheme on :root", () => {
  const storage = new Map();
  const classSet = new Set();
  const rootEl = {
    classList: {
      toggle(cls, force) {
        if (force) classSet.add(cls);
        else classSet.delete(cls);
      },
    },
    dataset: {},
    style: {},
  };

  const prevWindow = globalThis.window;
  const prevDocument = globalThis.document;
  globalThis.window = {
    localStorage: {
      getItem: (k) => (storage.has(k) ? storage.get(k) : null),
      setItem: (k, v) => storage.set(k, String(v)),
    },
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    dispatchEvent() {
      return true;
    },
  };
  globalThis.document = { documentElement: rootEl };

  try {
    assert.equal(getStoredThemePreference(), "system");
    assert.equal(setThemePreference("dark"), "dark");
    assert.equal(storage.get(THEME_STORAGE_KEY), "dark");
    assert.equal(classSet.has("dark"), true);
    assert.equal(rootEl.style.colorScheme, "dark");

    assert.equal(setThemePreference("light"), "light");
    assert.equal(classSet.has("dark"), false);
    assert.equal(rootEl.style.colorScheme, "light");

    assert.equal(applyThemePreference("system"), "light");
  } finally {
    globalThis.window = prevWindow;
    globalThis.document = prevDocument;
  }
});

test("T145: markChatThreadReadLocally decrements unreadCount for matching chat thread only", async () => {
  const store = new NotificationStore({
    fetchNotifications: async () => ({
      unread_count: 3,
      items: [
        {
          id: "n-chat-1",
          category: "DIRECT_CHAT",
          title_da: "Ny besked fra Anna",
          body_da: "Hej!",
          link_path: "/chat?threadId=thread-a",
          is_read: false,
          created_at: "2026-12-03T10:00:00Z",
        },
        {
          id: "n-chat-2",
          category: "GROUP_CHAT",
          title_da: "Butikschat",
          body_da: "Husk kampagne",
          link_path: "/chat?threadId=thread-b",
          is_read: false,
          created_at: "2026-12-03T10:01:00Z",
        },
        {
          id: "n-shift-1",
          category: "CRITICAL_SHIFT",
          title_da: "Ny vagtplan udgivet",
          body_da: "Tjek dine vagter",
          link_path: "/min-vagtplan",
          is_read: false,
          created_at: "2026-12-03T10:02:00Z",
        },
      ],
    }),
    markNotificationRead: async (id) => ({
      id,
      category: "DIRECT_CHAT",
      title_da: "",
      body_da: "",
      link_path: null,
      is_read: true,
      created_at: "2026-12-03T10:00:00Z",
    }),
  });

  store.syncSession("emp-1", true);
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(store.getSnapshot().unreadCount, 3);

  store.markChatThreadReadLocally("thread-a");
  const snap = store.getSnapshot();
  assert.equal(snap.unreadCount, 2);
  assert.equal(snap.notifications.find((n) => n.id === "n-chat-1")?.is_read, true);
  assert.equal(snap.notifications.find((n) => n.id === "n-chat-2")?.is_read, false);
  assert.equal(snap.notifications.find((n) => n.id === "n-shift-1")?.is_read, false);

  store.dispose();
});
