/**
 * Authentication and role context for BodyShift PWA (T021).
 *
 * Manages cookie-backed session state via `/api/v1/auth/*` without storing
 * credentials or tokens in browser storage. Uses a generation-guarded
 * `AuthSessionStore` with `AbortController` so stale in-flight auth responses
 * can NEVER restore a previous session after logout, revocation, or user switch.
 */

import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  ApiError,
  changeOwnPassword,
  fetchCurrentUser,
  loginWithCredentials,
  logoutSession,
  subscribeApiAuthEvents,
} from "../api/client";
import type {
  ChangePasswordRequest,
  CurrentUser,
  LoginRequest,
} from "../api/types";
import { unbindCurrentDevicePushSubscription } from "../utils/webPush";

export type AuthStatus = "loading" | "authenticated" | "unauthenticated";

export interface AuthStateSnapshot {
  user: CurrentUser | null;
  status: AuthStatus;
  revocationMessage: string | null;
}

export interface AuthSessionDependencies {
  fetchCurrentUser: (signal?: AbortSignal) => Promise<CurrentUser>;
  loginWithCredentials: (payload: LoginRequest) => Promise<CurrentUser>;
  logoutSession: () => Promise<void>;
  changeOwnPassword: (payload: ChangePasswordRequest) => Promise<CurrentUser>;
  unbindDevicePushSubscription: () => Promise<void>;
}

const DEFAULT_AUTH_DEPS: AuthSessionDependencies = {
  fetchCurrentUser,
  loginWithCredentials,
  logoutSession,
  changeOwnPassword,
  unbindDevicePushSubscription: async () => {
    await unbindCurrentDevicePushSubscription({
      unsubscribeBrowser: false,
      suppressAuthEvents: true,
    });
  },
};

/**
 * Pure generation-guarded authentication state machine shared by `AuthProvider`
 * and automated regression tests.
 */
export class AuthSessionStore {
  private state: AuthStateSnapshot = {
    user: null,
    status: "loading",
    revocationMessage: null,
  };

  private generation = 0;
  private inflightBootstrapAbort: AbortController | null = null;
  private readonly listeners = new Set<(snapshot: AuthStateSnapshot) => void>();
  private readonly deps: AuthSessionDependencies;

  constructor(deps: Partial<AuthSessionDependencies> = {}) {
    this.deps = { ...DEFAULT_AUTH_DEPS, ...deps };
  }

  getSnapshot(): AuthStateSnapshot {
    return this.state;
  }

  subscribe(listener: (snapshot: AuthStateSnapshot) => void): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  private setState(next: AuthStateSnapshot): void {
    this.state = next;
    for (const listener of this.listeners) {
      listener(this.state);
    }
  }

  private abortInflightRefresh(): void {
    if (this.inflightBootstrapAbort) {
      this.inflightBootstrapAbort.abort();
      this.inflightBootstrapAbort = null;
    }
  }

  async refreshUser(): Promise<CurrentUser | null> {
    this.abortInflightRefresh();
    const requestGen = ++this.generation;
    const controller = new AbortController();
    this.inflightBootstrapAbort = controller;

    try {
      const profile = await this.deps.fetchCurrentUser(controller.signal);
      if (requestGen !== this.generation) {
        return null;
      }
      this.inflightBootstrapAbort = null;
      this.setState({
        user: profile,
        status: "authenticated",
        revocationMessage: this.state.revocationMessage,
      });
      return profile;
    } catch (err) {
      if (requestGen !== this.generation) {
        return null;
      }
      this.inflightBootstrapAbort = null;
      if (err instanceof DOMException && err.name === "AbortError") {
        return null;
      }
      if (err instanceof ApiError) {
        if (err.status === 401 || err.status === 404) {
          this.setState({
            user: null,
            status: "unauthenticated",
            revocationMessage: this.state.revocationMessage,
          });
          return null;
        }
        if (err.isServiceOutage) {
          // Preserve existing authenticated user & unsaved form state during 503/network outage.
          if (this.state.status === "loading") {
            this.setState({
              user: null,
              status: "unauthenticated",
              revocationMessage: this.state.revocationMessage,
            });
          }
          return null;
        }
      }
      if (this.state.status === "loading") {
        this.setState({
          user: null,
          status: "unauthenticated",
          revocationMessage: this.state.revocationMessage,
        });
      }
      return null;
    }
  }

  async signIn(credentials: LoginRequest): Promise<CurrentUser> {
    this.abortInflightRefresh();
    const requestGen = ++this.generation;
    const profile = await this.deps.loginWithCredentials(credentials);
    if (requestGen !== this.generation) {
      return profile;
    }
    this.setState({
      user: profile,
      status: "authenticated",
      revocationMessage: null,
    });
    return profile;
  }

  async signOut(): Promise<void> {
    // Invalidate all in-flight auth refreshes immediately BEFORE awaiting network logout
    // so a stale `/auth/me` response can never restore the signed-out session.
    this.abortInflightRefresh();
    this.generation += 1;
    this.setState({
      user: null,
      status: "unauthenticated",
      revocationMessage: null,
    });
    // Unbind this device's W3C Web Push endpoint BEFORE invalidating the session
    // cookie so a subsequent user on the same phone/browser never receives alerts
    // belonging to the signed-out account (T174).
    try {
      await this.deps.unbindDevicePushSubscription();
    } catch {
      // Best-effort cleanup; never block sign-out.
    }
    try {
      await this.deps.logoutSession();
    } catch {
      // Session is already cleared locally even if server-side session already expired.
    }
  }

  async updatePassword(payload: ChangePasswordRequest): Promise<CurrentUser> {
    this.abortInflightRefresh();
    const requestGen = ++this.generation;
    const updated = await this.deps.changeOwnPassword(payload);
    if (requestGen !== this.generation) {
      return updated;
    }
    this.setState({
      user: updated,
      status: "authenticated",
      revocationMessage: null,
    });
    return updated;
  }

  handleSessionRevoked(reasonDa?: string): void {
    this.abortInflightRefresh();
    this.generation += 1;
    this.setState({
      user: null,
      status: "unauthenticated",
      revocationMessage:
        reasonDa || "Din session er afsluttet. Log venligst ind igen.",
    });
  }

  handleUnauthorizedEvent(detail?: string): void {
    if (this.state.status === "authenticated" && this.state.user !== null) {
      this.handleSessionRevoked(detail);
      return;
    }
    this.abortInflightRefresh();
    this.generation += 1;
    if (this.state.status !== "unauthenticated" || this.state.user !== null) {
      this.setState({
        user: null,
        status: "unauthenticated",
        revocationMessage: this.state.revocationMessage,
      });
    }
  }

  markPasswordChangeRequired(): void {
    if (this.state.user && !this.state.user.must_change_password) {
      this.setState({
        ...this.state,
        user: { ...this.state.user, must_change_password: true },
      });
    }
  }

  clearRevocationMessage(): void {
    if (this.state.revocationMessage !== null) {
      this.setState({
        ...this.state,
        revocationMessage: null,
      });
    }
  }

  dispose(): void {
    this.abortInflightRefresh();
    this.generation += 1;
    this.listeners.clear();
  }
}

export interface AuthContextValue {
  user: CurrentUser | null;
  status: AuthStatus;
  isAuthenticated: boolean;
  isManager: boolean;
  mustChangePassword: boolean;
  revocationMessage: string | null;
  refreshUser: () => Promise<CurrentUser | null>;
  signIn: (credentials: LoginRequest) => Promise<CurrentUser>;
  signOut: () => Promise<void>;
  updatePassword: (payload: ChangePasswordRequest) => Promise<CurrentUser>;
  handleSessionRevoked: (reasonDa?: string) => void;
  markPasswordChangeRequired: () => void;
  clearRevocationMessage: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const storeRef = useRef<AuthSessionStore | null>(null);
  if (storeRef.current === null) {
    storeRef.current = new AuthSessionStore();
  }
  const store = storeRef.current;

  const [snapshot, setSnapshot] = useState<AuthStateSnapshot>(() =>
    store.getSnapshot()
  );

  useEffect(() => {
    const unsubscribeStore = store.subscribe(setSnapshot);
    const unsubscribeAuthEvents = subscribeApiAuthEvents((event) => {
      if (event.type === "unauthorized") {
        store.handleUnauthorizedEvent(event.detail);
      } else if (event.type === "password_change_required") {
        store.markPasswordChangeRequired();
      }
    });

    void store.refreshUser();

    return () => {
      unsubscribeAuthEvents();
      unsubscribeStore();
      store.dispose();
    };
  }, [store]);

  const value = useMemo<AuthContextValue>(
    () => ({
      user: snapshot.user,
      status: snapshot.status,
      isAuthenticated:
        snapshot.status === "authenticated" && snapshot.user !== null,
      isManager: snapshot.user?.role === "BUTIKSCHEF",
      mustChangePassword: Boolean(snapshot.user?.must_change_password),
      revocationMessage: snapshot.revocationMessage,
      refreshUser: () => store.refreshUser(),
      signIn: (credentials) => store.signIn(credentials),
      signOut: () => store.signOut(),
      updatePassword: (payload) => store.updatePassword(payload),
      handleSessionRevoked: (reasonDa) => store.handleSessionRevoked(reasonDa),
      markPasswordChangeRequired: () => store.markPasswordChangeRequired(),
      clearRevocationMessage: () => store.clearRevocationMessage(),
    }),
    [snapshot, store]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside <AuthProvider>.");
  }
  return ctx;
}
