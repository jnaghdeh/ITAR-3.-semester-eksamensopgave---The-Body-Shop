/**
 * Shared browser/PWA W3C Web Push lifecycle helpers (T170, T174, US-02, US-16).
 *
 * Ensures a shared browser/phone device's PushSubscription endpoint is strictly
 * bound to the currently authenticated user:
 * - On `signOut()`: removes the device's endpoint from the backend BEFORE the
 *   session cookie is invalidated (falling back to `subscription.unsubscribe()`
 *   if the server call fails).
 * - On login / session restore:
 *   - If `web_push_enabled === true`: re-binds any active `PushManager`
 *     subscription (or renews a stale VAPID key / re-subscribes when permission
 *     is already granted) to the newly authenticated user via
 *     `POST /api/v1/notifications/push-subscriptions`.
 *   - If `web_push_enabled === false`: clears any leftover browser subscription
 *     on both backend (`DELETE /api/v1/notifications/push-subscriptions`) and
 *     `PushManager` so a previous user's notifications can never leak onto the
 *     shared device.
 */

import {
  deletePushSubscription,
  fetchNotificationPreferences,
  fetchVapidPublicKey,
  registerPushSubscription,
} from "../api/client";
import type {
  NotificationPreferencesRead,
  PushSubscriptionCreate,
  VapidPublicKeyResponse,
} from "../api/types";

export interface PushSubscriptionLike {
  endpoint: string;
  options?: {
    applicationServerKey?: ArrayBuffer | null;
  };
  getKey: (name: "p256dh" | "auth") => ArrayBuffer | null;
  unsubscribe: () => Promise<boolean>;
}

export interface PushSyncDependencies {
  isSupported: () => boolean;
  isSecureContext: () => boolean;
  getNotificationPermission: () => NotificationPermission | "unsupported";
  getExistingSubscription: () => Promise<PushSubscriptionLike | null>;
  subscribeWithVapidKey: (
    applicationServerKey: Uint8Array<ArrayBuffer>
  ) => Promise<PushSubscriptionLike | null>;
  fetchNotificationPreferences: (
    signal?: AbortSignal
  ) => Promise<NotificationPreferencesRead>;
  fetchVapidPublicKey: (signal?: AbortSignal) => Promise<VapidPublicKeyResponse>;
  registerPushSubscription: (
    payload: PushSubscriptionCreate
  ) => Promise<PushSubscriptionCreate>;
  deletePushSubscription: (
    endpoint?: string | null,
    options?: { suppressAuthEvents?: boolean }
  ) => Promise<void>;
}

export function base64UrlToUint8Array(
  base64Url: string
): Uint8Array<ArrayBuffer> {
  const padding = "=".repeat((4 - (base64Url.length % 4)) % 4);
  const base64 = (base64Url + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = globalThis.atob(base64);
  const buffer = new ArrayBuffer(rawData.length);
  const bytes = new Uint8Array(buffer);
  for (let i = 0; i < rawData.length; i += 1) {
    bytes[i] = rawData.charCodeAt(i);
  }
  return bytes;
}

export function arrayBufferToBase64Url(buffer: ArrayBuffer | null): string {
  if (!buffer) {
    return "";
  }
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.byteLength; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return globalThis
    .btoa(binary)
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/g, "");
}

export function isWebPushSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof navigator !== "undefined" &&
    "Notification" in window &&
    "serviceWorker" in navigator &&
    "PushManager" in window
  );
}

export async function getActivePushSubscription(): Promise<PushSubscriptionLike | null> {
  if (!isWebPushSupported()) {
    return null;
  }
  try {
    const registration = await navigator.serviceWorker.getRegistration("/");
    if (!registration?.pushManager) {
      return null;
    }
    return await registration.pushManager.getSubscription();
  } catch {
    return null;
  }
}

async function defaultSubscribeWithVapidKey(
  applicationServerKey: Uint8Array<ArrayBuffer>
): Promise<PushSubscriptionLike | null> {
  if (!isWebPushSupported()) {
    return null;
  }
  const existingReg = await navigator.serviceWorker.getRegistration("/");
  if (!existingReg) {
    await navigator.serviceWorker.register("/sw.js");
  }
  const registration = await navigator.serviceWorker.ready;
  return await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey,
  });
}

const DEFAULT_PUSH_SYNC_DEPS: PushSyncDependencies = {
  isSupported: isWebPushSupported,
  isSecureContext: () =>
    typeof window !== "undefined" ? window.isSecureContext !== false : false,
  getNotificationPermission: () =>
    typeof window !== "undefined" && "Notification" in window
      ? window.Notification.permission
      : "unsupported",
  getExistingSubscription: getActivePushSubscription,
  subscribeWithVapidKey: defaultSubscribeWithVapidKey,
  fetchNotificationPreferences,
  fetchVapidPublicKey,
  registerPushSubscription,
  deletePushSubscription,
};

/**
 * Remove the current device's push endpoint from the backend (and optionally or
 * on server failure unsubscribe the browser `PushManager`).
 *
 * Safe to invoke on logout or in non-browser/test environments: never throws.
 */
export async function unbindCurrentDevicePushSubscription(options?: {
  unsubscribeBrowser?: boolean;
  suppressAuthEvents?: boolean;
  deps?: Partial<
    Pick<
      PushSyncDependencies,
      "isSupported" | "getExistingSubscription" | "deletePushSubscription"
    >
  >;
}): Promise<boolean> {
  const deps = {
    isSupported: options?.deps?.isSupported ?? DEFAULT_PUSH_SYNC_DEPS.isSupported,
    getExistingSubscription:
      options?.deps?.getExistingSubscription ??
      DEFAULT_PUSH_SYNC_DEPS.getExistingSubscription,
    deletePushSubscription:
      options?.deps?.deletePushSubscription ??
      DEFAULT_PUSH_SYNC_DEPS.deletePushSubscription,
  };

  if (!deps.isSupported()) {
    return false;
  }

  let sub: PushSubscriptionLike | null = null;
  try {
    sub = await deps.getExistingSubscription();
  } catch {
    return false;
  }

  if (!sub?.endpoint) {
    return false;
  }

  let serverDeleted = false;
  try {
    await deps.deletePushSubscription(sub.endpoint, {
      suppressAuthEvents: options?.suppressAuthEvents ?? true,
    });
    serverDeleted = true;
  } catch {
    serverDeleted = false;
  }

  if (options?.unsubscribeBrowser || !serverDeleted) {
    try {
      await sub.unsubscribe();
    } catch {
      // Best-effort browser cleanup
    }
  }

  return true;
}

export type PushSyncOutcome = "bound" | "unbound" | "skipped";

/**
 * Re-synchronise this browser/device's `PushManager` subscription with the
 * newly authenticated user on login or session restore (T174).
 *
 * Never prompts for Notification permission unsolicited; only binds an existing
 * subscription (or silently re-subscribes when permission is already `"granted"`
 * and `web_push_enabled` is `true`) and clears any stale subscription when
 * `web_push_enabled` is `false`.
 */
export async function syncDevicePushSubscriptionForUser(options?: {
  signal?: AbortSignal;
  deps?: Partial<PushSyncDependencies>;
}): Promise<PushSyncOutcome> {
  const deps: PushSyncDependencies = {
    ...DEFAULT_PUSH_SYNC_DEPS,
    ...options?.deps,
  };
  const signal = options?.signal;

  if (!deps.isSupported() || !deps.isSecureContext()) {
    return "skipped";
  }

  try {
    const [prefs, existingSub] = await Promise.all([
      deps.fetchNotificationPreferences(signal),
      deps.getExistingSubscription(),
    ]);

    if (signal?.aborted) {
      return "skipped";
    }

    if (!prefs.web_push_enabled) {
      if (existingSub?.endpoint) {
        try {
          await deps.deletePushSubscription(existingSub.endpoint, {
            suppressAuthEvents: true,
          });
        } catch {
          // Best-effort server cleanup
        }
        try {
          await existingSub.unsubscribe();
        } catch {
          // Best-effort browser cleanup
        }
        return "unbound";
      }
      return "skipped";
    }

    const permission = deps.getNotificationPermission();
    if (!existingSub && permission !== "granted") {
      return "skipped";
    }

    const { vapid_public_key } = await deps.fetchVapidPublicKey(signal);
    if (signal?.aborted) {
      return "skipped";
    }

    let sub: PushSubscriptionLike | null = existingSub;

    if (sub) {
      const existingKey = arrayBufferToBase64Url(
        sub.options?.applicationServerKey ?? null
      );
      if (!existingKey || existingKey !== vapid_public_key) {
        try {
          await sub.unsubscribe();
        } catch {
          // Continue to attempt fresh subscribe if permission is granted
        }
        sub = null;
      }
    }

    if (!sub && permission === "granted") {
      try {
        sub = await deps.subscribeWithVapidKey(
          base64UrlToUint8Array(vapid_public_key)
        );
      } catch {
        return "skipped";
      }
    }

    if (signal?.aborted || !sub?.endpoint) {
      return "skipped";
    }

    const p256dh = arrayBufferToBase64Url(sub.getKey("p256dh"));
    const auth = arrayBufferToBase64Url(sub.getKey("auth"));
    if (!p256dh || !auth) {
      return "skipped";
    }

    await deps.registerPushSubscription({
      endpoint: sub.endpoint,
      p256dh_key: p256dh,
      auth_key: auth,
    });
    return "bound";
  } catch {
    return "skipped";
  }
}
