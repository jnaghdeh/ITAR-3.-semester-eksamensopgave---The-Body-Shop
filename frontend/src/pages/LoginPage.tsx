/**
 * Mobile-first Danish login screen for BodyShift PWA (T031, US-02).
 *
 * Implements FR-002, FR-005, FR-006, and Constitution Principle VII:
 * - Authenticates via HttpOnly cookie session (`POST /api/v1/auth/login`) with zero
 *   browser-storage token persistence.
 * - Renders cleanly down to 375px viewport width with >= 44px touch targets.
 * - Displays clear Danish error feedback for invalid credentials, deactivated accounts,
 *   and revoked sessions without clearing unsaved email input on 503/network outages.
 * - Immediately routes users with `must_change_password === true` to `/skift-adgangskode`.
 */

import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { AlertCircle, Eye, EyeOff, Lock, ShieldCheck } from "lucide-react";
import { ApiError } from "../api/client";
import { ConnectionBanner } from "../components/ConnectionBanner";
import { useAuth } from "../context/AuthContext";

interface LocationState {
  from?: { pathname?: string };
}

function resolvePostLoginPath(state: unknown): string {
  const candidate = (state as LocationState | null)?.from?.pathname;
  if (
    !candidate ||
    !candidate.startsWith("/") ||
    candidate === "/login" ||
    candidate === "/skift-adgangskode"
  ) {
    return "/min-vagtplan";
  }
  return candidate;
}

export function LoginPage() {
  const {
    status,
    isAuthenticated,
    mustChangePassword,
    revocationMessage,
    signIn,
    clearRevocationMessage,
  } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (status === "loading") {
    return (
      <div className="flex min-h-screen items-center justify-center bg-stone-50 p-6">
        <div className="text-center">
          <div className="mx-auto mb-3 h-8 w-8 animate-spin rounded-full border-2 border-brand-200 border-t-brand-800" />
          <p className="text-sm font-medium text-stone-600">Indlæser BodyShift…</p>
        </div>
      </div>
    );
  }

  if (isAuthenticated) {
    return (
      <Navigate
        to={
          mustChangePassword
            ? "/skift-adgangskode"
            : resolvePostLoginPath(location.state)
        }
        replace
      />
    );
  }

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setErrorMessage(null);
    clearRevocationMessage();

    const cleanEmail = email.trim().toLowerCase();
    if (!cleanEmail || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(cleanEmail)) {
      setErrorMessage("Indtast venligst en gyldig arbejds-e-mailadresse.");
      return;
    }
    if (!password) {
      setErrorMessage("Indtast venligst din adgangskode.");
      return;
    }

    setSubmitting(true);
    try {
      const profile = await signIn({ email: cleanEmail, password });
      if (profile.must_change_password) {
        navigate("/skift-adgangskode", { replace: true });
      } else {
        navigate(resolvePostLoginPath(location.state), { replace: true });
      }
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.detail);
      } else {
        setErrorMessage(
          "Kunne ikke logge ind i øjeblikket. Prøv igen om et øjeblik."
        );
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen flex-col bg-stone-50">
      <ConnectionBanner />

      <main className="flex flex-1 items-center justify-center px-4 py-8">
        <section className="w-full max-w-md rounded-2xl border border-stone-200 bg-white p-6 shadow-sm sm:p-8">
          <div className="mb-6 text-center">
            <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-brand-900 text-lg font-bold tracking-tight text-white shadow-sm">
              BS
            </div>
            <h1 className="text-2xl font-semibold text-brand-900">BodyShift</h1>
            <p className="mt-1 text-sm text-stone-600">
              The Body Shop · Frederiksberg Centret
            </p>
          </div>

          {revocationMessage && (
            <div
              role="alert"
              className="mb-4 flex items-start gap-2.5 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950"
            >
              <AlertCircle
                className="mt-0.5 h-4 w-4 shrink-0 text-amber-800"
                aria-hidden={true}
              />
              <span>{revocationMessage}</span>
            </div>
          )}

          {errorMessage && (
            <div
              role="alert"
              className="mb-4 flex items-start gap-2.5 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-900"
            >
              <AlertCircle
                className="mt-0.5 h-4 w-4 shrink-0 text-red-700"
                aria-hidden={true}
              />
              <span>{errorMessage}</span>
            </div>
          )}

          <form
            onSubmit={handleSubmit}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.nativeEvent.isComposing &&
                !submitting &&
                e.target instanceof HTMLInputElement
              ) {
                e.preventDefault();
                e.currentTarget.requestSubmit();
              }
            }}
            className="space-y-4"
            noValidate
          >
            <div>
              <label
                htmlFor="login-email"
                className="block text-sm font-medium text-stone-800"
              >
                Arbejds-e-mail
              </label>
              <input
                id="login-email"
                name="email"
                type="email"
                autoComplete="username"
                autoCapitalize="none"
                autoCorrect="off"
                enterKeyHint="next"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="navn@bodyshift.dk"
                className="mt-1.5 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3.5 text-base text-stone-900 placeholder:text-stone-400 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200 sm:text-sm"
              />
            </div>

            <div>
              <label
                htmlFor="login-password"
                className="block text-sm font-medium text-stone-800"
              >
                Adgangskode
              </label>
              <div className="relative mt-1.5">
                <input
                  id="login-password"
                  name="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  enterKeyHint="go"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Indtast din adgangskode"
                  className="min-h-[44px] w-full rounded-xl border border-stone-300 bg-white pl-3.5 pr-12 text-base text-stone-900 placeholder:text-stone-400 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200 sm:text-sm"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={
                    showPassword ? "Skjul adgangskode" : "Vis adgangskode"
                  }
                  className="absolute right-1 top-1/2 inline-flex h-10 w-10 -translate-y-1/2 items-center justify-center rounded-lg text-stone-500 transition hover:bg-stone-100 hover:text-stone-800"
                >
                  {showPassword ? (
                    <EyeOff className="h-4 w-4" aria-hidden={true} />
                  ) : (
                    <Eye className="h-4 w-4" aria-hidden={true} />
                  )}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="mt-2 inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-xl bg-brand-900 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-700 disabled:opacity-60"
            >
              <Lock className="h-4 w-4" aria-hidden={true} />
              {submitting ? "Logger ind…" : "Log ind"}
            </button>
          </form>

          <div className="mt-6 flex items-start gap-2 rounded-xl border border-stone-200 bg-stone-50 p-3 text-xs text-stone-600">
            <ShieldCheck
              className="mt-0.5 h-4 w-4 shrink-0 text-brand-700"
              aria-hidden={true}
            />
            <p>
              Lukket arbejdsplatform for butiksteamet. Private telefonnumre og
              personlige lønoplysninger deles aldrig med kolleger.
            </p>
          </div>
        </section>
      </main>
    </div>
  );
}
