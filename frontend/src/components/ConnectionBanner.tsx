/**
 * Danish connection & outage banner (T021).
 *
 * Surfaces offline state, HTTP 503 database outages, and WebSocket reconnections
 * with non-colour-only cues (icon + clear Danish text + retry action) while
 * guaranteeing that unsaved form state in the active page is never wiped.
 */

import { useEffect, useState } from "react";
import { AlertTriangle, RefreshCw, WifiOff } from "lucide-react";
import {
  checkHealth,
  getApiConnectionState,
  subscribeApiConnectionState,
  type ApiConnectionState,
} from "../api/client";
import { useNotifications } from "../context/NotificationContext";

export function ConnectionBanner() {
  const { wsStatus } = useNotifications();
  const [apiState, setApiState] = useState<ApiConnectionState>(() =>
    getApiConnectionState()
  );
  const [isOffline, setIsOffline] = useState<boolean>(
    typeof navigator !== "undefined" ? !navigator.onLine : false
  );
  const [isRetrying, setIsRetrying] = useState<boolean>(false);

  useEffect(() => {
    return subscribeApiConnectionState(setApiState);
  }, []);

  useEffect(() => {
    const handleOnline = () => setIsOffline(false);
    const handleOffline = () => setIsOffline(true);
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, []);

  const handleRetryHealth = async () => {
    setIsRetrying(true);
    try {
      await checkHealth();
    } catch {
      // client.ts updates outage state automatically without clearing page state.
    } finally {
      setIsRetrying(false);
    }
  };

  if (isOffline) {
    return (
      <div
        role="alert"
        aria-live="assertive"
        className="border-b border-red-200 bg-red-50 px-4 py-3 text-sm text-red-900"
      >
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <WifiOff
              className="h-4 w-4 shrink-0 text-red-700"
              aria-hidden="true"
            />
            <span>
              <strong>Ingen internetforbindelse.</strong> Dine ikke-gemte
              ændringer er bevaret lokalt i browseren – prøv igen, når
              forbindelsen er tilbage.
            </span>
          </div>
        </div>
      </div>
    );
  }

  if (apiState.isOutage) {
    return (
      <div
        role="alert"
        aria-live="assertive"
        className="border-b border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950"
      >
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <AlertTriangle
              className="h-4 w-4 shrink-0 text-amber-700"
              aria-hidden="true"
            />
            <span>
              {apiState.messageDa ??
                "Tjenesten kan midlertidigt ikke kontakte databasen. Dine ikke-gemte ændringer er bevaret – prøv igen om et øjeblik."}
            </span>
          </div>
          <button
            type="button"
            onClick={handleRetryHealth}
            disabled={isRetrying}
            className="inline-flex min-h-[44px] items-center gap-2 rounded-xl border border-amber-400 bg-white px-4 py-2 text-xs font-semibold text-amber-950 shadow-sm transition hover:bg-amber-100 disabled:opacity-60"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${isRetrying ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            {isRetrying ? "Tjekker forbindelse…" : "Prøv igen"}
          </button>
        </div>
      </div>
    );
  }

  if (wsStatus === "reconnecting") {
    return (
      <div
        role="status"
        aria-live="polite"
        className="border-b border-stone-200 bg-stone-100 px-4 py-2 text-xs text-stone-700"
      >
        <div className="mx-auto flex max-w-6xl items-center gap-2">
          <RefreshCw
            className="h-3.5 w-3.5 shrink-0 animate-spin text-brand-700"
            aria-hidden="true"
          />
          <span>
            Genopretter live-forbindelse til vagtchat og notifikationer… Dine
            ændringer er bevaret.
          </span>
        </div>
      </div>
    );
  }

  return null;
}
