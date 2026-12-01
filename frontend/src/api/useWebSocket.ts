/**
 * Same-origin cookie-authenticated WebSocket hook (`/ws`) for BodyShift PWA (T021).
 *
 * Security & Protocol rules (`contracts/realtime-and-external-interfaces.md`):
 * - Connects strictly to same-origin `/ws` with ZERO query parameters
 *   (session tokens are NEVER passed in URLs; browser sends `HttpOnly` cookie automatically).
 * - Immediately logs out on `event === "session.revoked"` or close code `4401`.
 * - Immediately signals password-change enforcement on close code `4403` without reconnecting.
 * - Tears down and reconnects cleanly whenever `connectionKey` (authenticated user ID) changes
 *   so stale sockets/events can never bleed across users.
 * - Enforces `"ping"` / `"pong"` keepalive timeouts to detect half-open connections and
 *   uses bounded exponential backoff for transient disconnects.
 */

import { useEffect, useRef, useState } from "react";
import type { SessionRevokedPayload, WebSocketEnvelope } from "./types";

export const WS_CLOSE_UNAUTHORIZED = 4401;
export const WS_CLOSE_PASSWORD_CHANGE_REQUIRED = 4403;
export const WS_CLOSE_PONG_TIMEOUT = 4000;

export const DEFAULT_REVOCATION_REASON_DA = "Din konto er blevet deaktiveret.";

export type WebSocketConnectionStatus =
  | "idle"
  | "connecting"
  | "connected"
  | "reconnecting"
  | "disconnected";

export interface WebSocketLike {
  readonly readyState: number;
  onopen: ((ev: unknown) => void) | null;
  onmessage: ((ev: { data: unknown }) => void) | null;
  onerror: ((ev: unknown) => void) | null;
  onclose: ((ev: { code: number; reason?: string }) => void) | null;
  send(data: string): void;
  close(code?: number, reason?: string): void;
}

export interface WebSocketConstructorLike {
  readonly OPEN: number;
  readonly CLOSED: number;
  new (url: string): WebSocketLike;
}

export interface WebSocketControllerConfig {
  url: string;
  onEvent?: (envelope: WebSocketEnvelope) => void;
  onSessionRevoked?: (reasonDa: string) => void;
  onPasswordChangeRequired?: () => void;
  onStatusChange?: (status: WebSocketConnectionStatus) => void;
  WebSocketCtor?: WebSocketConstructorLike;
  pingIntervalMs?: number;
  pongTimeoutMs?: number;
  initialReconnectDelayMs?: number;
  maxReconnectDelayMs?: number;
  jitterFn?: () => number;
  addOnlineListener?: (handler: () => void) => void;
  removeOnlineListener?: (handler: () => void) => void;
}

export interface WebSocketController {
  start(): void;
  dispose(): void;
}

export interface UseWebSocketOptions {
  /** Only connect when the user is authenticated and password change is not required. */
  enabled: boolean;
  /** Authenticated user identity key; changing this tears down and re-establishes `/ws`. */
  connectionKey?: string | null;
  /** Called for every parsed server-to-client WebSocket envelope. */
  onEvent?: (envelope: WebSocketEnvelope) => void;
  /** Called immediately when the server sends `session.revoked` or closes with `4401`. */
  onSessionRevoked?: (reasonDa: string) => void;
  /** Called immediately when the server rejects `/ws` with `4403` (password change required). */
  onPasswordChangeRequired?: () => void;
}

export interface UseWebSocketResult {
  status: WebSocketConnectionStatus;
}

const DEFAULT_INITIAL_RECONNECT_DELAY_MS = 1000;
const DEFAULT_MAX_RECONNECT_DELAY_MS = 15000;
const DEFAULT_PING_INTERVAL_MS = 30000;
const DEFAULT_PONG_TIMEOUT_MS = 10000;

export function buildSameOriginWebSocketUrl(
  loc: Pick<Location, "protocol" | "host"> = window.location
): string {
  const protocol = loc.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${loc.host}/ws`;
}

function isWebSocketEnvelope(value: unknown): value is WebSocketEnvelope {
  return (
    typeof value === "object" &&
    value !== null &&
    "event" in value &&
    typeof (value as { event: unknown }).event === "string" &&
    "data" in value &&
    typeof (value as { data: unknown }).data === "object" &&
    (value as { data: unknown }).data !== null
  );
}

/**
 * Pure runtime WebSocket controller shared by `useWebSocket` and automated unit tests.
 */
export function createWebSocketController(
  config: WebSocketControllerConfig
): WebSocketController {
  const {
    url,
    onEvent,
    onSessionRevoked,
    onPasswordChangeRequired,
    onStatusChange,
    WebSocketCtor = globalThis.WebSocket as unknown as WebSocketConstructorLike,
    pingIntervalMs = DEFAULT_PING_INTERVAL_MS,
    pongTimeoutMs = DEFAULT_PONG_TIMEOUT_MS,
    initialReconnectDelayMs = DEFAULT_INITIAL_RECONNECT_DELAY_MS,
    maxReconnectDelayMs = DEFAULT_MAX_RECONNECT_DELAY_MS,
    jitterFn = () => Math.floor(Math.random() * 400),
    addOnlineListener = (handler) => {
      if (typeof window !== "undefined") {
        window.addEventListener("online", handler);
      }
    },
    removeOnlineListener = (handler) => {
      if (typeof window !== "undefined") {
        window.removeEventListener("online", handler);
      }
    },
  } = config;

  let isDisposed = false;
  let shouldReconnect = true;
  let revocationHandled = false;
  let reconnectAttempt = 0;
  let activeSocket: WebSocketLike | null = null;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let pingTimer: ReturnType<typeof setInterval> | null = null;
  let pongTimer: ReturnType<typeof setTimeout> | null = null;

  const setStatus = (next: WebSocketConnectionStatus) => {
    if (!isDisposed) {
      onStatusChange?.(next);
    }
  };

  const clearPongTimer = () => {
    if (pongTimer !== null) {
      clearTimeout(pongTimer);
      pongTimer = null;
    }
  };

  const clearAllTimers = () => {
    if (reconnectTimer !== null) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (pingTimer !== null) {
      clearInterval(pingTimer);
      pingTimer = null;
    }
    clearPongTimer();
  };

  const triggerRevocation = (reasonDa?: string) => {
    if (isDisposed || revocationHandled) {
      return;
    }
    revocationHandled = true;
    shouldReconnect = false;
    clearAllTimers();
    setStatus("disconnected");
    onSessionRevoked?.(reasonDa || DEFAULT_REVOCATION_REASON_DA);
  };

  const scheduleReconnect = () => {
    if (isDisposed || !shouldReconnect) {
      return;
    }
    setStatus("reconnecting");
    const baseDelay = Math.min(
      initialReconnectDelayMs * Math.pow(2, reconnectAttempt),
      maxReconnectDelayMs
    );
    const jitter = Math.max(0, jitterFn());
    reconnectAttempt += 1;
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      if (!isDisposed && shouldReconnect) {
        connect();
      }
    }, baseDelay + jitter);
  };

  const connect = () => {
    if (isDisposed || !shouldReconnect) {
      return;
    }
    clearAllTimers();
    setStatus(reconnectAttempt === 0 ? "connecting" : "reconnecting");

    let ws: WebSocketLike;
    try {
      ws = new WebSocketCtor(url);
    } catch {
      scheduleReconnect();
      return;
    }
    activeSocket = ws;

    ws.onopen = () => {
      if (isDisposed || activeSocket !== ws) {
        try {
          ws.close(1000, "Stale socket");
        } catch {
          // Ignore close errors.
        }
        return;
      }
      reconnectAttempt = 0;
      setStatus("connected");

      pingTimer = setInterval(() => {
        if (isDisposed || activeSocket !== ws || ws.readyState !== WebSocketCtor.OPEN) {
          return;
        }
        clearPongTimer();
        try {
          ws.send("ping");
        } catch {
          return;
        }
        pongTimer = setTimeout(() => {
          pongTimer = null;
          if (!isDisposed && activeSocket === ws && ws.readyState === WebSocketCtor.OPEN) {
            try {
              ws.close(WS_CLOSE_PONG_TIMEOUT, "Pong timeout");
            } catch {
              // Ignore close errors; onclose triggers reconnect.
            }
          }
        }, pongTimeoutMs);
      }, pingIntervalMs);
    };

    ws.onmessage = (messageEvent) => {
      if (isDisposed || activeSocket !== ws || typeof messageEvent.data !== "string") {
        return;
      }
      let parsed: unknown;
      try {
        parsed = JSON.parse(messageEvent.data);
      } catch {
        return;
      }
      if (!isWebSocketEnvelope(parsed)) {
        return;
      }

      if (parsed.event === "pong") {
        clearPongTimer();
        return;
      }

      if (parsed.event === "session.revoked") {
        const payload = parsed.data as SessionRevokedPayload;
        triggerRevocation(payload.reason_da);
        try {
          ws.close(1000, "Session revoked");
        } catch {
          // Socket may already be closing from server side.
        }
        return;
      }

      onEvent?.(parsed);
    };

    ws.onerror = () => {
      // Browser always follows onerror with onclose; let onclose handle backoff.
    };

    ws.onclose = (closeEvent) => {
      if (activeSocket !== ws) {
        return;
      }
      clearAllTimers();
      activeSocket = null;
      if (isDisposed) {
        return;
      }

      if (closeEvent.code === WS_CLOSE_UNAUTHORIZED) {
        triggerRevocation(
          closeEvent.reason === "Unauthorized"
            ? "Din session er udløbet eller din konto er blevet deaktiveret. Log venligst ind igen."
            : DEFAULT_REVOCATION_REASON_DA
        );
        return;
      }

      if (closeEvent.code === WS_CLOSE_PASSWORD_CHANGE_REQUIRED) {
        shouldReconnect = false;
        setStatus("disconnected");
        onPasswordChangeRequired?.();
        return;
      }

      if (shouldReconnect) {
        scheduleReconnect();
      } else {
        setStatus("disconnected");
      }
    };
  };

  const handleOnline = () => {
    if (
      !isDisposed &&
      shouldReconnect &&
      (!activeSocket || activeSocket.readyState === WebSocketCtor.CLOSED)
    ) {
      reconnectAttempt = 0;
      connect();
    }
  };

  return {
    start() {
      if (isDisposed) return;
      addOnlineListener(handleOnline);
      connect();
    },
    dispose() {
      if (isDisposed) return;
      isDisposed = true;
      shouldReconnect = false;
      removeOnlineListener(handleOnline);
      clearAllTimers();
      if (activeSocket) {
        const socketToClose = activeSocket;
        activeSocket = null;
        try {
          socketToClose.close(1000, "Client unmounted");
        } catch {
          // Ignore close errors during teardown.
        }
      }
    },
  };
}

export function useWebSocket({
  enabled,
  connectionKey,
  onEvent,
  onSessionRevoked,
  onPasswordChangeRequired,
}: UseWebSocketOptions): UseWebSocketResult {
  const [status, setStatus] = useState<WebSocketConnectionStatus>(
    enabled ? "connecting" : "idle"
  );

  const onEventRef = useRef(onEvent);
  const onSessionRevokedRef = useRef(onSessionRevoked);
  const onPasswordChangeRequiredRef = useRef(onPasswordChangeRequired);

  useEffect(() => {
    onEventRef.current = onEvent;
  }, [onEvent]);

  useEffect(() => {
    onSessionRevokedRef.current = onSessionRevoked;
  }, [onSessionRevoked]);

  useEffect(() => {
    onPasswordChangeRequiredRef.current = onPasswordChangeRequired;
  }, [onPasswordChangeRequired]);

  useEffect(() => {
    if (!enabled) {
      setStatus("idle");
      return;
    }

    const controller = createWebSocketController({
      url: buildSameOriginWebSocketUrl(),
      onEvent: (envelope) => onEventRef.current?.(envelope),
      onSessionRevoked: (reasonDa) => onSessionRevokedRef.current?.(reasonDa),
      onPasswordChangeRequired: () => onPasswordChangeRequiredRef.current?.(),
      onStatusChange: setStatus,
    });

    controller.start();

    return () => {
      controller.dispose();
    };
  }, [enabled, connectionKey]);

  return { status };
}
