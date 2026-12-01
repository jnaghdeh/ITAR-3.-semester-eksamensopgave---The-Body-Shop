/**
 * Root React Router configuration and auth/role guards for BodyShift PWA (T021).
 *
 * Route guards:
 * - Unauthenticated users are redirected to `/login`.
 * - Users with `must_change_password === true` are strictly redirected to
 *   `/skift-adgangskode` (FR-002).
 * - Manager routes (`/planlaegger`, `/fravaer`, `/loenkontrol`, `/medarbejdere`)
 *   require `role === "BUTIKSCHEF"` (UX guard backed by server-side `403 FORBIDDEN_ROLE`).
 *
 * Note: Dedicated `/login` & `/skift-adgangskode` pages (`T031`) and domain feature
 * pages (`T026`–`T132`) are deliberately rendered as clearly labelled Danish
 * placeholders in Phase 2 (T021).
 */

import type { ReactNode } from "react";
import {
  BrowserRouter,
  Navigate,
  Route,
  Routes,
  useLocation,
} from "react-router-dom";
import { Construction, KeyRound, Lock } from "lucide-react";
import { AppShell } from "./components/AppShell";
import { ConnectionBanner } from "./components/ConnectionBanner";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { NotificationProvider } from "./context/NotificationContext";

function LoadingScreen() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-stone-50 p-6">
      <div className="text-center">
        <div className="mx-auto mb-3 h-8 w-8 animate-spin rounded-full border-2 border-brand-200 border-t-brand-800" />
        <p className="text-sm font-medium text-stone-600">Indlæser BodyShift…</p>
      </div>
    </div>
  );
}

function RequireAuth({ children }: { children: ReactNode }) {
  const { status, isAuthenticated, mustChangePassword } = useAuth();
  const location = useLocation();

  if (status === "loading") {
    return <LoadingScreen />;
  }
  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }
  if (mustChangePassword) {
    return <Navigate to="/skift-adgangskode" replace />;
  }
  return <>{children}</>;
}

function RequireManager({ children }: { children: ReactNode }) {
  const { isManager } = useAuth();
  if (!isManager) {
    return <Navigate to="/min-vagtplan" replace />;
  }
  return <>{children}</>;
}

function RequirePasswordChange({ children }: { children: ReactNode }) {
  const { status, isAuthenticated } = useAuth();
  if (status === "loading") {
    return <LoadingScreen />;
  }
  if (!isAuthenticated) {
    return <Navigate to="/login" replace />;
  }
  return <>{children}</>;
}

/**
 * Phase 2 foundation placeholder for `/login` — replaced by `LoginPage.tsx` in US-02 (T031).
 */
function LoginPlaceholderView() {
  const { status, isAuthenticated, mustChangePassword, revocationMessage } =
    useAuth();

  if (status === "loading") {
    return <LoadingScreen />;
  }
  if (isAuthenticated) {
    return (
      <Navigate
        to={mustChangePassword ? "/skift-adgangskode" : "/min-vagtplan"}
        replace
      />
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-stone-50">
      <ConnectionBanner />
      <main className="flex flex-1 items-center justify-center p-4">
        <section className="w-full max-w-md rounded-2xl border border-stone-200 bg-white p-6 shadow-sm sm:p-8">
          <div className="mb-5 text-center">
            <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-brand-900 text-lg font-bold text-white">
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
              className="mb-4 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950"
            >
              {revocationMessage}
            </div>
          )}

          <div className="rounded-xl border border-stone-200 bg-stone-50 p-4">
            <div className="inline-flex items-center gap-1.5 rounded-full bg-amber-100 px-2.5 py-1 text-xs font-semibold text-amber-900">
              <Lock className="h-3.5 w-3.5" aria-hidden={true} />
              Under opbygning (Pladsholder)
            </div>
            <h2 className="mt-2.5 text-base font-semibold text-stone-900">
              Login-siden implementeres i US-02
            </h2>
            <p className="mt-1.5 text-sm text-stone-600">
              App-skal, cookie-baseret API-klient og WebSocket-forbindelse er
              klargjort. Selve login-formularen og sessions-endpointet tilføjes i
              næste fase (US-02).
            </p>
          </div>
        </section>
      </main>
    </div>
  );
}

/**
 * Phase 2 foundation placeholder for `/skift-adgangskode` — replaced by `ChangePasswordPage.tsx` in US-02 (T031).
 */
function ChangePasswordPlaceholderView() {
  const { signOut } = useAuth();

  return (
    <div className="flex min-h-screen flex-col bg-stone-50">
      <ConnectionBanner />
      <main className="flex flex-1 items-center justify-center p-4">
        <section className="w-full max-w-md rounded-2xl border border-stone-200 bg-white p-6 shadow-sm sm:p-8">
          <div className="inline-flex items-center gap-1.5 rounded-full bg-amber-100 px-2.5 py-1 text-xs font-semibold text-amber-900">
            <KeyRound className="h-3.5 w-3.5" aria-hidden={true} />
            Under opbygning (Pladsholder)
          </div>
          <h1 className="mt-3 text-xl font-semibold text-brand-900">
            Tvunget adgangskodeskift (US-02)
          </h1>
          <p className="mt-2 text-sm text-stone-600">
            Denne side sikrer, at medarbejdere med midlertidig adgangskode
            skifter adgangskode før adgang til butiksdata. Selve formularen
            implementeres i US-02.
          </p>

          <button
            type="button"
            onClick={() => void signOut()}
            className="mt-5 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-800 transition hover:bg-stone-100"
          >
            Log ud
          </button>
        </section>
      </main>
    </div>
  );
}

function PlaceholderPage({
  title,
  description,
  storyRef,
}: {
  title: string;
  description: string;
  storyRef: string;
}) {
  return (
    <section className="rounded-2xl border border-dashed border-stone-300 bg-white p-6 shadow-sm">
      <div className="inline-flex items-center gap-1.5 rounded-full bg-amber-100 px-3 py-1 text-xs font-semibold text-amber-900">
        <Construction className="h-3.5 w-3.5" aria-hidden={true} />
        Under opbygning · Pladsholder ({storyRef})
      </div>
      <h2 className="mt-3 text-lg font-semibold text-brand-900">{title}</h2>
      <p className="mt-1.5 text-sm text-stone-600">{description}</p>
    </section>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <NotificationProvider>
          <Routes>
            <Route path="/login" element={<LoginPlaceholderView />} />
            <Route
              path="/skift-adgangskode"
              element={
                <RequirePasswordChange>
                  <ChangePasswordPlaceholderView />
                </RequirePasswordChange>
              }
            />

            <Route
              element={
                <RequireAuth>
                  <AppShell />
                </RequireAuth>
              }
            >
              <Route index element={<Navigate to="/min-vagtplan" replace />} />
              <Route
                path="/min-vagtplan"
                element={
                  <PlaceholderPage
                    title="Min vagtplan"
                    description="Dine udgivne vagter, pauser, kolleger på vagt og kalendersynkronisering vises her."
                    storyRef="US-07"
                  />
                }
              />
              <Route
                path="/teamoversigt"
                element={
                  <PlaceholderPage
                    title="Teamoversigt"
                    description="Den samlede udgivne vagtplan for butikken vises her i realtid."
                    storyRef="US-07"
                  />
                }
              />
              <Route
                path="/utilgaengelighed"
                element={
                  <PlaceholderPage
                    title="Utilgængelighed og ferieønsker"
                    description="Indmeld utilgængelighed og ferieønsker inden planlægningsdeadline."
                    storyRef="US-03"
                  />
                }
              />
              <Route
                path="/vagtbytte"
                element={
                  <PlaceholderPage
                    title="Ledige vagter & vagtbytte"
                    description="Se ledige vagter, akut sygdomsdækning og dine aktive bytteanmodninger."
                    storyRef="US-10 – US-13"
                  />
                }
              />
              <Route
                path="/chat"
                element={
                  <PlaceholderPage
                    title="Vagt- og teamchat"
                    description="Kontekstbaseret vagtchat, butiksgruppechat og direkte beskeder."
                    storyRef="US-14 & US-16"
                  />
                }
              />
              <Route
                path="/opslagstavle"
                element={
                  <PlaceholderPage
                    title="Opslagstavle"
                    description="Officielle driftsbeskeder fra butikschefen med læsekvittering."
                    storyRef="US-15"
                  />
                }
              />
              <Route
                path="/timer"
                element={
                  <PlaceholderPage
                    title="Stempel & mine timer"
                    description="Stempel ind og ud, indsend afvigelser og se din månedlige timeoversigt."
                    storyRef="US-18"
                  />
                }
              />
              <Route
                path="/indstillinger"
                element={
                  <PlaceholderPage
                    title="Indstillinger"
                    description="Notifikationspræferencer for fritidsro samt butiksindstillinger."
                    storyRef="US-04 & US-16"
                  />
                }
              />

              {/* Manager-only routes (BUTIKSCHEF) */}
              <Route
                path="/planlaegger"
                element={
                  <RequireManager>
                    <PlaceholderPage
                      title="Vagtplanlægger"
                      description="Udarbejd vagtplankladder med automatisk dansk arbejdstids- og kompetencekontrol."
                      storyRef="US-04 – US-08"
                    />
                  </RequireManager>
                }
              />
              <Route
                path="/fravaer"
                element={
                  <RequireManager>
                    <PlaceholderPage
                      title="Fraværskalender"
                      description="Samlet overblik over ferieønsker, godkendt fravær og nøglebærer-overlap."
                      storyRef="US-09"
                    />
                  </RequireManager>
                }
              />
              <Route
                path="/loenkontrol"
                element={
                  <RequireManager>
                    <PlaceholderPage
                      title="Lønkontrol & salary.dk eksport"
                      description="Kontrollér registrerede timer, beregn tillæg og eksportér løngrundlag til salary.dk."
                      storyRef="US-19"
                    />
                  </RequireManager>
                }
              />
              <Route
                path="/medarbejdere"
                element={
                  <RequireManager>
                    <PlaceholderPage
                      title="Medarbejdere"
                      description="Administrér medarbejderprofiler, normtimer, kompetencer og deaktivering."
                      storyRef="US-01"
                    />
                  </RequireManager>
                }
              />
            </Route>

            <Route path="*" element={<Navigate to="/min-vagtplan" replace />} />
          </Routes>
        </NotificationProvider>
      </AuthProvider>
    </BrowserRouter>
  );
}
