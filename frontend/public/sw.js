/* BodyShift W3C Web Push Service Worker */

function normalizeSameOriginPath(rawUrl) {
  if (typeof rawUrl !== "string") {
    return "/";
  }

  const trimmed = rawUrl.trim();
  if (!trimmed.startsWith("/") || trimmed.startsWith("//") || trimmed.startsWith("/\\")) {
    return "/";
  }

  try {
    const resolved = new URL(trimmed, self.location.origin);
    if (resolved.origin !== self.location.origin) {
      return "/";
    }
    return `${resolved.pathname}${resolved.search}${resolved.hash}`;
  } catch {
    return "/";
  }
}

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("push", (event) => {
  let payload = {
    title: "BodyShift",
    body: "Du har en ny opdatering i BodyShift.",
    tag: "bodyshift-general",
    url: "/",
  };

  if (event.data) {
    try {
      const parsed = event.data.json();
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        payload = {
          title:
            typeof parsed.title === "string" && parsed.title.trim()
              ? parsed.title.trim()
              : payload.title,
          body: typeof parsed.body === "string" ? parsed.body : payload.body,
          tag:
            typeof parsed.tag === "string" && parsed.tag.trim()
              ? parsed.tag.trim()
              : payload.tag,
          url: normalizeSameOriginPath(parsed.url),
        };
      }
    } catch {
      const text = event.data.text();
      if (text) {
        payload.body = text;
      }
    }
  }

  event.waitUntil(
    self.registration.showNotification(payload.title, {
      body: payload.body,
      tag: payload.tag,
      renotify: true,
      icon: "/icons/icon-192.png",
      badge: "/icons/icon-192.png",
      data: { url: payload.url },
    })
  );
});

self.addEventListener("pushsubscriptionchange", (event) => {
  event.waitUntil(
    (async () => {
      try {
        const appServerKey =
          event.oldSubscription &&
          event.oldSubscription.options &&
          event.oldSubscription.options.applicationServerKey;
        if (!appServerKey) {
          return;
        }
        const renewed = await self.registration.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: appServerKey,
        });
        const p256dhBuf = renewed.getKey("p256dh");
        const authBuf = renewed.getKey("auth");
        if (!renewed.endpoint || !p256dhBuf || !authBuf) {
          return;
        }
        const toB64Url = (buf) => {
          const bytes = new Uint8Array(buf);
          let bin = "";
          for (let i = 0; i < bytes.byteLength; i += 1) {
            bin += String.fromCharCode(bytes[i]);
          }
          return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
        };
        await fetch("/api/v1/notifications/push-subscriptions", {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            endpoint: renewed.endpoint,
            p256dh_key: toB64Url(p256dhBuf),
            auth_key: toB64Url(authBuf),
          }),
        });
      } catch {
        // Best-effort renewal; user can also re-subscribe in Indstillinger.
      }
    })()
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();

  const rawTarget =
    event.notification.data && typeof event.notification.data.url === "string"
      ? event.notification.data.url
      : "/";
  const safePath = normalizeSameOriginPath(rawTarget);
  const targetUrl = new URL(safePath, self.location.origin).href;

  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        let sameOrigin = false;
        try {
          sameOrigin = new URL(client.url).origin === self.location.origin;
        } catch {
          sameOrigin = false;
        }
        if (sameOrigin && "focus" in client) {
          return client.focus().then((focusedClient) => {
            const targetClient = focusedClient || client;
            if ("navigate" in targetClient) {
              return targetClient.navigate(targetUrl);
            }
            return targetClient;
          });
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
      return undefined;
    })
  );
});
