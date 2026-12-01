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
import { Construction } from "lucide-react";
import { AppShell } from "./components/AppShell";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { NotificationProvider } from "./context/NotificationContext";
import { ChangePasswordPage } from "./pages/ChangePasswordPage";
import { IndstillingerPage } from "./pages/IndstillingerPage";
import { LoginPage } from "./pages/LoginPage";
import { MedarbejderePage } from "./pages/MedarbejderePage";
import { PlanlaeggerPage } from "./pages/PlanlaeggerPage";
import { UtilgaengelighedPage } from "./pages/UtilgaengelighedPage";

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
            <Route path="/login" element={<LoginPage />} />
            <Route
              path="/skift-adgangskode"
              element={
                <RequirePasswordChange>
                  <ChangePasswordPage />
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
                element={<UtilgaengelighedPage />}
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
                element={<IndstillingerPage />}
              />

              {/* Manager-only routes (BUTIKSCHEF) */}
              <Route
                path="/planlaegger"
                element={
                  <RequireManager>
                    <PlanlaeggerPage />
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
                    <MedarbejderePage />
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
