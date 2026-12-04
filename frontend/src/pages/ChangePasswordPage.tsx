/**
 * Mandatory first-login (and personal) password-change screen (T031, US-02, FR-002).
 *
 * Enforces:
 * - Minimum 8 non-whitespace characters
 * - Distinct from the current/temporary password
 * - Confirmation field matching
 * - Mobile-first 375px ergonomics (`>= 44px` touch targets) and non-colour-only cues
 */

import { useMemo, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Circle,
  KeyRound,
  LogOut,
} from "lucide-react";
import { ApiError } from "../api/client";
import { ConnectionBanner } from "../components/ConnectionBanner";
import { useAuth } from "../context/AuthContext";

function countNonWhitespaceChars(value: string): number {
  let count = 0;
  for (const ch of value) {
    if (!/\s/.test(ch)) {
      count += 1;
    }
  }
  return count;
}

export function ChangePasswordPage() {
  const { user, mustChangePassword, updatePassword, signOut } = useAuth();
  const navigate = useNavigate();

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const checks = useMemo(() => {
    const hasMinLength =
      newPassword.length >= 8 && countNonWhitespaceChars(newPassword) >= 8;
    const isDistinct =
      newPassword.length > 0 && newPassword !== currentPassword;
    const matchesConfirm =
      confirmPassword.length > 0 && newPassword === confirmPassword;
    return { hasMinLength, isDistinct, matchesConfirm };
  }, [confirmPassword, currentPassword, newPassword]);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setErrorMessage(null);

    if (!currentPassword) {
      setErrorMessage("Indtast din nuværende eller midlertidige adgangskode.");
      return;
    }
    if (!checks.hasMinLength) {
      setErrorMessage(
        "Den nye adgangskode skal indeholde mindst 8 tegn ud over mellemrum."
      );
      return;
    }
    if (!checks.isDistinct) {
      setErrorMessage(
        "Den nye adgangskode skal være forskellig fra din nuværende adgangskode."
      );
      return;
    }
    if (!checks.matchesConfirm) {
      setErrorMessage("De to nye adgangskoder er ikke ens.");
      return;
    }

    setSubmitting(true);
    try {
      await updatePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      navigate("/min-vagtplan", { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.detail);
      } else {
        setErrorMessage(
          "Kunne ikke opdatere adgangskoden. Prøv igen om et øjeblik."
        );
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleSignOut = async () => {
    await signOut();
    navigate("/login", { replace: true });
  };

  return (
    <div className="flex min-h-screen flex-col bg-stone-50">
      <ConnectionBanner />

      <main className="flex flex-1 items-center justify-center px-4 py-8">
        <section className="w-full max-w-md rounded-2xl border border-stone-200 bg-white p-6 shadow-sm sm:p-8">
          <div className="mb-5">
            <div className="inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-900">
              <KeyRound className="h-3.5 w-3.5" aria-hidden={true} />
              {mustChangePassword
                ? "Påkrævet ved første login"
                : "Skift adgangskode"}
            </div>
            <h1 className="mt-3 text-xl font-semibold text-brand-900">
              Vælg din personlige adgangskode
            </h1>
            <p className="mt-1.5 text-sm text-stone-600">
              {mustChangePassword ? (
                <>
                  Hej <span className="font-medium text-stone-900">{user?.full_name}</span>.
                  Du er logget ind med en midlertidig engangsadgangskode. Vælg en
                  ny personlig adgangskode, før du får adgang til vagtplanen og
                  butiksdata.
                </>
              ) : (
                "Opdatér din personlige adgangskode til BodyShift nedenfor."
              )}
            </p>
          </div>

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
                htmlFor="cp-current"
                className="block text-sm font-medium text-stone-800"
              >
                {mustChangePassword
                  ? "Midlertidig adgangskode"
                  : "Nuværende adgangskode"}
              </label>
              <input
                id="cp-current"
                name="current_password"
                type="password"
                autoComplete="current-password"
                required
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                className="mt-1.5 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3.5 text-base text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200 sm:text-sm"
              />
            </div>

            <div>
              <label
                htmlFor="cp-new"
                className="block text-sm font-medium text-stone-800"
              >
                Ny adgangskode
              </label>
              <input
                id="cp-new"
                name="new_password"
                type="password"
                autoComplete="new-password"
                required
                minLength={8}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="Mindst 8 tegn"
                className="mt-1.5 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3.5 text-base text-stone-900 placeholder:text-stone-400 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200 sm:text-sm"
              />
            </div>

            <div>
              <label
                htmlFor="cp-confirm"
                className="block text-sm font-medium text-stone-800"
              >
                Gentag ny adgangskode
              </label>
              <input
                id="cp-confirm"
                name="confirm_password"
                type="password"
                autoComplete="new-password"
                required
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                className="mt-1.5 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3.5 text-base text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200 sm:text-sm"
              />
            </div>

            {/* Live password policy checklist (non-colour-only cues) */}
            <ul className="space-y-1.5 rounded-xl border border-stone-200 bg-stone-50 p-3 text-xs">
              <li className="flex items-center gap-2 text-stone-700">
                {checks.hasMinLength ? (
                  <CheckCircle2
                    className="h-4 w-4 shrink-0 text-emerald-700"
                    aria-hidden={true}
                  />
                ) : (
                  <Circle
                    className="h-4 w-4 shrink-0 text-stone-400"
                    aria-hidden={true}
                  />
                )}
                <span>
                  Mindst 8 tegn ud over mellemrum{" "}
                  {checks.hasMinLength ? "(opfyldt)" : ""}
                </span>
              </li>
              <li className="flex items-center gap-2 text-stone-700">
                {checks.isDistinct ? (
                  <CheckCircle2
                    className="h-4 w-4 shrink-0 text-emerald-700"
                    aria-hidden={true}
                  />
                ) : (
                  <Circle
                    className="h-4 w-4 shrink-0 text-stone-400"
                    aria-hidden={true}
                  />
                )}
                <span>
                  Forskellig fra din nuværende adgangskode{" "}
                  {checks.isDistinct ? "(opfyldt)" : ""}
                </span>
              </li>
              <li className="flex items-center gap-2 text-stone-700">
                {checks.matchesConfirm ? (
                  <CheckCircle2
                    className="h-4 w-4 shrink-0 text-emerald-700"
                    aria-hidden={true}
                  />
                ) : (
                  <Circle
                    className="h-4 w-4 shrink-0 text-stone-400"
                    aria-hidden={true}
                  />
                )}
                <span>
                  De to nye adgangskoder er ens{" "}
                  {checks.matchesConfirm ? "(opfyldt)" : ""}
                </span>
              </li>
            </ul>

            <button
              type="submit"
              disabled={submitting}
              className="inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-xl bg-brand-900 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-700 disabled:opacity-60"
            >
              <KeyRound className="h-4 w-4" aria-hidden={true} />
              {submitting ? "Gemmer adgangskode…" : "Gem ny adgangskode"}
            </button>
          </form>

          <div className="mt-4 flex flex-col gap-2">
            {!mustChangePassword && (
              <Link
                to="/min-vagtplan"
                className="inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-800 transition hover:bg-stone-50"
              >
                <ArrowLeft className="h-4 w-4" aria-hidden={true} />
                Tilbage til Min vagtplan
              </Link>
            )}

            <button
              type="button"
              onClick={() => void handleSignOut()}
              className="inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700 transition hover:bg-stone-100"
            >
              <LogOut className="h-4 w-4" aria-hidden={true} />
              Log ud
            </button>
          </div>
        </section>
      </main>
    </div>
  );
}
