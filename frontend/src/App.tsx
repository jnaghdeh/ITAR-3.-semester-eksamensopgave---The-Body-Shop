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
import { AppShell } from "./components/AppShell";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { NotificationProvider } from "./context/NotificationContext";
import { ChangePasswordPage } from "./pages/ChangePasswordPage";
import { FravaerskalenderPage } from "./pages/FravaerskalenderPage";
import { IndstillingerPage } from "./pages/IndstillingerPage";
import { LedigeVagterOgByttePage } from "./pages/LedigeVagterOgByttePage";
import { LoenkontrolOgEksportPage } from "./pages/LoenkontrolOgEksportPage";
import { LoginPage } from "./pages/LoginPage";
import { MedarbejderePage } from "./pages/MedarbejderePage";
import { MinVagtplanPage } from "./pages/MinVagtplanPage";
import { OpslagstavlePage } from "./pages/OpslagstavlePage";
import { PlanlaeggerPage } from "./pages/PlanlaeggerPage";
import { StempelOgTimerPage } from "./pages/StempelOgTimerPage";
import { TeamoversigtPage } from "./pages/TeamoversigtPage";
import { UtilgaengelighedPage } from "./pages/UtilgaengelighedPage";
import { VagtOgTeamChatPage } from "./pages/VagtOgTeamChatPage";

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
              <Route path="/min-vagtplan" element={<MinVagtplanPage />} />
              <Route path="/teamoversigt" element={<TeamoversigtPage />} />
              <Route
                path="/vagtoversigt"
                element={<Navigate to="/teamoversigt" replace />}
              />
              <Route
                path="/utilgaengelighed"
                element={<UtilgaengelighedPage />}
              />
              <Route
                path="/fravaersanmodning"
                element={<Navigate to="/utilgaengelighed" replace />}
              />
              <Route path="/vagtbytte" element={<LedigeVagterOgByttePage />} />
              <Route path="/chat" element={<VagtOgTeamChatPage />} />
              <Route path="/opslagstavle" element={<OpslagstavlePage />} />
              <Route path="/timer" element={<StempelOgTimerPage />} />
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
                    <FravaerskalenderPage />
                  </RequireManager>
                }
              />
              <Route
                path="/loenkontrol"
                element={
                  <RequireManager>
                    <LoenkontrolOgEksportPage />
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
