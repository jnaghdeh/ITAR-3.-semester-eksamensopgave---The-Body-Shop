/**
 * Real-time notification, toast, and WebSocket event hub for BodyShift PWA (T021).
 *
 * Maintains a single shared same-origin `/ws` connection scoped to the active
 * authenticated `user.id` (never opened while `must_change_password === true`),
 * clears ALL private notifications, unread counts, toasts, and timers on logout
 * or user switch, aborts stale in-flight fetches, enforces immediate logout on
 * `session.revoked`/`4401`, and immediately enforces password change on `4403`.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  ApiError,
  fetchAnnouncements,
  fetchNotifications,
  fetchOpenShifts,
  fetchShiftChangeConfirmations,
  fetchSickReports,
  fetchSwapRequests,
  fetchTimeEntries,
  fetchUnavailability,
  markAllNotificationsRead,
  markNotificationRead,
} from "../api/client";
import type {
  AnnouncementRead,
  NotificationCategory,
  NotificationListResponse,
  NotificationMarkAllReadResponse,
  NotificationRead,
  OpenShiftRead,
  ShiftChangeConfirmationRead,
  SickReportRead,
  SwapRequestRead,
  TimeEntryDetailWithSupplements,
  UnavailabilityRead,
  WebSocketEnvelope,
} from "../api/types";
import {
  useWebSocket,
  type WebSocketConnectionStatus,
} from "../api/useWebSocket";
import { syncDevicePushSubscriptionForUser } from "../utils/webPush";
import { useAuth } from "./AuthContext";

export interface ToastItem {
  id: string;
  titleDa: string;
  bodyDa: string;
  linkPath: string | null;
  category?: NotificationCategory;
  variant: "info" | "success" | "warning" | "error";
}

export type WsEventSubscriber = (envelope: WebSocketEnvelope) => void;

export interface NotificationStateSnapshot {
  notifications: NotificationRead[];
  unreadCount: number;
  isLoading: boolean;
  toasts: ToastItem[];
}

export interface NotificationStoreDependencies {
  fetchNotifications: (signal?: AbortSignal) => Promise<NotificationListResponse>;
  markNotificationRead: (notificationId: string) => Promise<NotificationRead>;
  markAllNotificationsRead: () => Promise<NotificationMarkAllReadResponse>;
  toastTtlMs: number;
}

const DEFAULT_NOTIFICATION_DEPS: NotificationStoreDependencies = {
  fetchNotifications,
  markNotificationRead,
  markAllNotificationsRead,
  toastTtlMs: 6000,
};

function isNotificationPayload(data: unknown): data is NotificationRead {
  if (typeof data !== "object" || data === null) {
    return false;
  }
  const candidate = data as Record<string, unknown>;
  return (
    typeof candidate.id === "string" &&
    typeof candidate.title_da === "string" &&
    typeof candidate.body_da === "string"
  );
}

/**
 * Pure generation- and user-scoped notification & toast state machine shared by
 * `NotificationProvider` and automated regression tests.
 */
export class NotificationStore {
  private state: NotificationStateSnapshot = {
    notifications: [],
    unreadCount: 0,
    isLoading: false,
    toasts: [],
  };

  private activeUserId: string | null = null;
  private generation = 0;
  private inflightAbort: AbortController | null = null;
  private readonly toastTimers = new Map<string, ReturnType<typeof setTimeout>>();
  private readonly listeners = new Set<
    (snapshot: NotificationStateSnapshot) => void
  >();
  private readonly deps: NotificationStoreDependencies;

  constructor(deps: Partial<NotificationStoreDependencies> = {}) {
    this.deps = { ...DEFAULT_NOTIFICATION_DEPS, ...deps };
  }

  getSnapshot(): NotificationStateSnapshot {
    return this.state;
  }

  getActiveUserId(): string | null {
    return this.activeUserId;
  }

  getActiveToastTimerCount(): number {
    return this.toastTimers.size;
  }

  subscribe(
    listener: (snapshot: NotificationStateSnapshot) => void
  ): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  private setState(next: NotificationStateSnapshot): void {
    this.state = next;
    for (const listener of this.listeners) {
      listener(this.state);
    }
  }

  private abortInflightFetch(): void {
    if (this.inflightAbort) {
      this.inflightAbort.abort();
      this.inflightAbort = null;
    }
  }

  private clearAllToastTimers(): void {
    for (const timer of this.toastTimers.values()) {
      clearTimeout(timer);
    }
    this.toastTimers.clear();
  }

  /**
   * Synchronise store ownership with the authenticated user.
   * Any logout, password-change block, or user-ID change immediately wipes all
   * private notifications, unread counts, toasts, and timers and aborts in-flight fetches.
   */
  syncSession(userId: string | null, enabled: boolean): void {
    const nextUserId = enabled && userId ? userId : null;
    if (nextUserId === this.activeUserId) {
      return;
    }

    this.abortInflightFetch();
    this.clearAllToastTimers();
    this.generation += 1;
    this.activeUserId = nextUserId;

    this.setState({
      notifications: [],
      unreadCount: 0,
      isLoading: false,
      toasts: [],
    });

    if (nextUserId !== null) {
      void this.refreshNotifications();
    }
  }

  async refreshNotifications(): Promise<void> {
    if (this.activeUserId === null) {
      return;
    }
    this.abortInflightFetch();
    const requestGen = ++this.generation;
    const ownerUserId = this.activeUserId;
    const controller = new AbortController();
    this.inflightAbort = controller;

    this.setState({ ...this.state, isLoading: true });
    try {
      const response = await this.deps.fetchNotifications(controller.signal);
      if (
        requestGen !== this.generation ||
        this.activeUserId !== ownerUserId
      ) {
        return;
      }
      this.inflightAbort = null;
      this.setState({
        ...this.state,
        notifications: response.items,
        unreadCount: response.unread_count,
        isLoading: false,
      });
    } catch (err) {
      if (
        requestGen !== this.generation ||
        this.activeUserId !== ownerUserId
      ) {
        return;
      }
      this.inflightAbort = null;
      if (err instanceof DOMException && err.name === "AbortError") {
        this.setState({ ...this.state, isLoading: false });
        return;
      }
      // Tolerate 404 before /api/v1/notifications route is wired in Phase 16 (T102).
      if (err instanceof ApiError && err.status === 404) {
        this.setState({
          ...this.state,
          notifications: [],
          unreadCount: 0,
          isLoading: false,
        });
        return;
      }
      this.setState({ ...this.state, isLoading: false });
    }
  }

  async markAsRead(notificationId: string): Promise<void> {
    if (this.activeUserId === null) {
      return;
    }
    const ownerUserId = this.activeUserId;
    const requestGen = this.generation;

    let wasUnread = false;
    const optimistic = this.state.notifications.map((item) => {
      if (item.id === notificationId && !item.is_read) {
        wasUnread = true;
        return { ...item, is_read: true };
      }
      return item;
    });

    this.setState({
      ...this.state,
      notifications: optimistic,
      unreadCount: wasUnread
        ? Math.max(0, this.state.unreadCount - 1)
        : this.state.unreadCount,
    });

    try {
      const updated = await this.deps.markNotificationRead(notificationId);
      if (
        requestGen !== this.generation ||
        this.activeUserId !== ownerUserId
      ) {
        return;
      }
      this.setState({
        ...this.state,
        notifications: this.state.notifications.map((item) =>
          item.id === updated.id ? updated : item
        ),
      });
    } catch {
      // Keep optimistic state if backend is temporarily unreachable; refresh later.
    }
  }

  async markAllAsRead(): Promise<void> {
    if (this.activeUserId === null) {
      return;
    }
    const ownerUserId = this.activeUserId;
    const requestGen = this.generation;

    const optimistic = this.state.notifications.map((item) =>
      item.is_read ? item : { ...item, is_read: true }
    );
    this.setState({
      ...this.state,
      notifications: optimistic,
      unreadCount: 0,
    });

    try {
      await this.deps.markAllNotificationsRead();
      if (
        requestGen !== this.generation ||
        this.activeUserId !== ownerUserId
      ) {
        return;
      }
    } catch {
      // Keep optimistic state if backend is temporarily unreachable; refresh later.
    }
  }

  markChatThreadReadLocally(threadId?: string): void {
    if (this.activeUserId === null) {
      return;
    }
    const targetLink = threadId ? `/chat?threadId=${threadId}` : null;
    let markedCount = 0;
    const updated = this.state.notifications.map((item) => {
      if (item.is_read) {
        return item;
      }
      const isChatCategory =
        item.category === "DIRECT_CHAT" || item.category === "GROUP_CHAT";
      if (!isChatCategory) {
        return item;
      }
      if (
        targetLink &&
        item.link_path &&
        item.link_path !== targetLink &&
        item.link_path !== "/chat"
      ) {
        return item;
      }
      markedCount += 1;
      return { ...item, is_read: true };
    });

    if (markedCount > 0) {
      this.setState({
        ...this.state,
        notifications: updated,
        unreadCount: Math.max(0, this.state.unreadCount - markedCount),
      });
    }
  }

  pushToast(toast: Omit<ToastItem, "id">): string {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    const entry: ToastItem = { ...toast, id };
    const nextToasts = [entry, ...this.state.toasts];
    const dropped = nextToasts.slice(4);
    for (const old of dropped) {
      const oldTimer = this.toastTimers.get(old.id);
      if (oldTimer !== undefined) {
        clearTimeout(oldTimer);
        this.toastTimers.delete(old.id);
      }
    }

    this.setState({
      ...this.state,
      toasts: nextToasts.slice(0, 4),
    });

    const timer = setTimeout(() => {
      this.dismissToast(id);
    }, this.deps.toastTtlMs);
    this.toastTimers.set(id, timer);
    return id;
  }

  dismissToast(toastId: string): void {
    const timer = this.toastTimers.get(toastId);
    if (timer !== undefined) {
      clearTimeout(timer);
      this.toastTimers.delete(toastId);
    }
    const remaining = this.state.toasts.filter((item) => item.id !== toastId);
    if (remaining.length !== this.state.toasts.length) {
      this.setState({
        ...this.state,
        toasts: remaining,
      });
    }
  }

  handleWsEnvelope(
    envelope: WebSocketEnvelope,
    expectedUserId: string | null
  ): boolean {
    if (this.activeUserId === null || this.activeUserId !== expectedUserId) {
      return false;
    }

    if (envelope.event === "notification.created") {
      if (isNotificationPayload(envelope.data)) {
        const incoming: NotificationRead = {
          id: envelope.data.id,
          category: envelope.data.category ?? "CRITICAL_SHIFT",
          title_da: envelope.data.title_da,
          body_da: envelope.data.body_da,
          link_path: envelope.data.link_path ?? null,
          is_read: Boolean(envelope.data.is_read),
          created_at: envelope.data.created_at ?? envelope.timestamp,
        };
        const alreadyExists = this.state.notifications.some(
          (existing) => existing.id === incoming.id
        );
        if (!alreadyExists) {
          this.setState({
            ...this.state,
            notifications: [incoming, ...this.state.notifications],
            unreadCount: incoming.is_read
              ? this.state.unreadCount
              : this.state.unreadCount + 1,
          });
        }
        this.pushToast({
          titleDa: incoming.title_da,
          bodyDa: incoming.body_da,
          linkPath: incoming.link_path,
          category: incoming.category,
          variant:
            incoming.category === "CRITICAL_SHIFT" ||
            incoming.category === "SWAP_AND_SICK"
              ? "warning"
              : "info",
        });
      } else {
        void this.refreshNotifications();
      }
    }

    return true;
  }

  dispose(): void {
    this.abortInflightFetch();
    this.clearAllToastTimers();
    this.generation += 1;
    this.activeUserId = null;
    this.listeners.clear();
  }
}

export interface NavBadgeCounts {
  "/chat": number;
  "/opslagstavle": number;
  "/vagtbytte": number;
  "/min-vagtplan": number;
  "/utilgaengelighed": number;
  "/fravaer": number;
  "/loenkontrol": number;
  [route: string]: number;
}

export const EMPTY_NAV_BADGES: NavBadgeCounts = {
  "/chat": 0,
  "/opslagstavle": 0,
  "/vagtbytte": 0,
  "/min-vagtplan": 0,
  "/utilgaengelighed": 0,
  "/fravaer": 0,
  "/loenkontrol": 0,
};

function getCurrentCopenhagenPayPeriod(): string {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Europe/Copenhagen",
    year: "numeric",
    month: "2-digit",
  }).formatToParts(new Date());
  const byType = Object.fromEntries(parts.map((p) => [p.type, p.value]));
  return `${byType.year}-${byType.month}`;
}

/**
 * Pure badge calculator shared by `NotificationProvider` and unit tests (T156).
 */
export function computeNavBadgeCounts(input: {
  userId: string;
  isManager: boolean;
  unreadChatCount: number;
  announcements: AnnouncementRead[];
  swapRequests: SwapRequestRead[];
  openShifts: OpenShiftRead[];
  confirmations: ShiftChangeConfirmationRead[];
  unavailability: UnavailabilityRead[];
  sickReports: SickReportRead[];
  timeEntries: TimeEntryDetailWithSupplements[];
}): NavBadgeCounts {
  const unreadAnnouncements = input.announcements.filter(
    (a) => !a.is_read_by_me && a.author_id !== input.userId
  ).length;

  let swapBadgeCount = 0;
  if (input.isManager) {
    swapBadgeCount = input.swapRequests.filter(
      (r) => r.status === "AFVENTER_CHEF"
    ).length;
  } else {
    const awaitingReply = input.swapRequests.filter(
      (r) =>
        r.status === "AFVENTER_KOLLEGA" &&
        r.target_employee_id === input.userId
    ).length;
    const ownPendingClaimShiftIds = new Set(
      input.swapRequests
        .filter(
          (r) =>
            r.requester_id === input.userId &&
            (r.status === "AFVENTER_CHEF" || r.status === "AFVENTER_KOLLEGA")
        )
        .map((r) => r.source_shift_id)
    );
    const eligibleOpen = input.openShifts.filter(
      (item) =>
        item.is_eligible &&
        item.shift.employee?.id !== input.userId &&
        !ownPendingClaimShiftIds.has(item.shift.id)
    ).length;
    swapBadgeCount = awaitingReply + eligibleOpen;
  }

  const pendingConfirmations = input.isManager
    ? 0
    : input.confirmations.filter(
        (c) =>
          c.status === "AFVENTER_MEDARBEJDER" && c.employee_id === input.userId
      ).length;

  const pendingAbsencesAndSick = input.isManager
    ? input.unavailability.filter((u) => u.status === "AFVENTER").length +
      input.sickReports.filter((s) => s.status === "AFVENTER_CHEF").length
    : 0;

  const pendingTimeDeviations = input.isManager
    ? input.timeEntries.filter((e) => e.status === "AFVENTER_GODKENDELSE")
        .length
    : 0;

  return {
    "/chat": input.unreadChatCount,
    "/opslagstavle": unreadAnnouncements,
    "/vagtbytte": swapBadgeCount,
    "/min-vagtplan": pendingConfirmations,
    "/utilgaengelighed": pendingAbsencesAndSick,
    "/fravaer": 0,
    "/loenkontrol": pendingTimeDeviations,
  };
}

export interface NotificationContextValue {
  notifications: NotificationRead[];
  unreadCount: number;
  unreadChatCount: number;
  navBadges: NavBadgeCounts;
  isLoading: boolean;
  wsStatus: WebSocketConnectionStatus;
  toasts: ToastItem[];
  refreshNotifications: () => Promise<void>;
  refreshNavBadges: () => Promise<void>;
  markAsRead: (notificationId: string) => Promise<void>;
  markAllAsRead: () => Promise<void>;
  markChatThreadReadLocally: (threadId?: string) => void;
  pushToast: (toast: Omit<ToastItem, "id">) => void;
  dismissToast: (toastId: string) => void;
  subscribeWsEvent: (subscriber: WsEventSubscriber) => () => void;
}

const NotificationContext = createContext<NotificationContextValue | undefined>(
  undefined
);

export function NotificationProvider({ children }: { children: ReactNode }) {
  const {
    user,
    isAuthenticated,
    mustChangePassword,
    handleSessionRevoked,
    markPasswordChangeRequired,
    refreshUser,
  } = useAuth();

  const storeRef = useRef<NotificationStore | null>(null);
  if (storeRef.current === null) {
    storeRef.current = new NotificationStore();
  }
  const store = storeRef.current;

  const [snapshot, setSnapshot] = useState<NotificationStateSnapshot>(() =>
    store.getSnapshot()
  );
  const wsSubscribersRef = useRef(new Set<WsEventSubscriber>());

  useEffect(() => {
    const unsubscribe = store.subscribe(setSnapshot);
    return () => {
      unsubscribe();
      store.dispose();
    };
  }, [store]);

  const wsEnabled = isAuthenticated && !mustChangePassword && user !== null;
  const activeUserId = wsEnabled ? user.id : null;
  const activeIsManager = wsEnabled && user.role === "BUTIKSCHEF";

  const [actionBadges, setActionBadges] =
    useState<NavBadgeCounts>(EMPTY_NAV_BADGES);
  const badgeFetchGenRef = useRef(0);

  const refreshNavBadges = useCallback(async () => {
    if (!activeUserId) {
      setActionBadges(EMPTY_NAV_BADGES);
      return;
    }
    const gen = ++badgeFetchGenRef.current;
    const period = getCurrentCopenhagenPayPeriod();

    const [
      announcements,
      swapRequests,
      openShifts,
      confirmations,
      unavailability,
      sickReports,
      timeResp,
    ] = await Promise.all([
      fetchAnnouncements().catch(() => [] as AnnouncementRead[]),
      fetchSwapRequests().catch(() => [] as SwapRequestRead[]),
      activeIsManager
        ? Promise.resolve([] as OpenShiftRead[])
        : fetchOpenShifts().catch(() => [] as OpenShiftRead[]),
      activeIsManager
        ? Promise.resolve([] as ShiftChangeConfirmationRead[])
        : fetchShiftChangeConfirmations().catch(
            () => [] as ShiftChangeConfirmationRead[]
          ),
      activeIsManager
        ? fetchUnavailability().catch(() => [] as UnavailabilityRead[])
        : Promise.resolve([] as UnavailabilityRead[]),
      activeIsManager
        ? fetchSickReports().catch(() => [] as SickReportRead[])
        : Promise.resolve([] as SickReportRead[]),
      activeIsManager
        ? fetchTimeEntries(period).catch(() => null)
        : Promise.resolve(null),
    ]);

    if (gen !== badgeFetchGenRef.current) {
      return;
    }

    const computed = computeNavBadgeCounts({
      userId: activeUserId,
      isManager: activeIsManager,
      unreadChatCount: 0,
      announcements,
      swapRequests,
      openShifts,
      confirmations,
      unavailability,
      sickReports,
      timeEntries: timeResp?.entries ?? [],
    });

    setActionBadges(computed);
  }, [activeUserId, activeIsManager]);

  useEffect(() => {
    store.syncSession(activeUserId, wsEnabled);
    void refreshNavBadges();

    if (!activeUserId) {
      return;
    }
    const pushSyncController = new AbortController();
    void syncDevicePushSubscriptionForUser({
      signal: pushSyncController.signal,
    });
    return () => {
      pushSyncController.abort();
    };
  }, [store, activeUserId, wsEnabled, refreshNavBadges]);

  const subscribeWsEvent = useCallback((subscriber: WsEventSubscriber) => {
    wsSubscribersRef.current.add(subscriber);
    return () => {
      wsSubscribersRef.current.delete(subscriber);
    };
  }, []);

  const handleWsEvent = useCallback(
    (envelope: WebSocketEnvelope) => {
      const accepted = store.handleWsEnvelope(envelope, activeUserId);
      if (!accepted) {
        return;
      }
      if (
        envelope.event === "notification.created" ||
        envelope.event === "swap.updated" ||
        envelope.event === "shift.updated" ||
        envelope.event === "schedule.published" ||
        envelope.event === "announcement.published"
      ) {
        void refreshNavBadges();
      }
      for (const subscriber of wsSubscribersRef.current) {
        subscriber(envelope);
      }
    },
    [store, activeUserId, refreshNavBadges]
  );

  const handleWsPasswordChangeRequired = useCallback(() => {
    // Enforce redirect immediately even if `/api/v1/auth/me` is transiently unavailable.
    markPasswordChangeRequired();
    void refreshUser();
  }, [markPasswordChangeRequired, refreshUser]);

  const { status: wsStatus } = useWebSocket({
    enabled: wsEnabled,
    connectionKey: activeUserId,
    onEvent: handleWsEvent,
    onSessionRevoked: handleSessionRevoked,
    onPasswordChangeRequired: handleWsPasswordChangeRequired,
  });

  const refreshNotifications = useCallback(
    () => store.refreshNotifications(),
    [store]
  );

  const markAsRead = useCallback(
    (id: string) => store.markAsRead(id),
    [store]
  );

  const markAllAsRead = useCallback(() => store.markAllAsRead(), [store]);

  const markChatThreadReadLocally = useCallback(
    (threadId?: string) => store.markChatThreadReadLocally(threadId),
    [store]
  );

  const pushToast = useCallback(
    (toast: Omit<ToastItem, "id">) => {
      store.pushToast(toast);
    },
    [store]
  );

  const dismissToast = useCallback(
    (id: string) => store.dismissToast(id),
    [store]
  );

  const value = useMemo<NotificationContextValue>(() => {
    const unreadChatCount = snapshot.notifications.filter(
      (n) =>
        !n.is_read &&
        (n.category === "DIRECT_CHAT" || n.category === "GROUP_CHAT")
    ).length;
    const navBadges: NavBadgeCounts = {
      ...actionBadges,
      "/chat": unreadChatCount,
    };
    return {
      notifications: snapshot.notifications,
      unreadCount: snapshot.unreadCount,
      unreadChatCount,
      navBadges,
      isLoading: snapshot.isLoading,
      wsStatus,
      toasts: snapshot.toasts,
      refreshNotifications,
      refreshNavBadges,
      markAsRead,
      markAllAsRead,
      markChatThreadReadLocally,
      pushToast,
      dismissToast,
      subscribeWsEvent,
    };
  }, [
    snapshot,
    actionBadges,
    wsStatus,
    refreshNotifications,
    refreshNavBadges,
    markAsRead,
    markAllAsRead,
    markChatThreadReadLocally,
    pushToast,
    dismissToast,
    subscribeWsEvent,
  ]);

  return (
    <NotificationContext.Provider value={value}>
      {children}
    </NotificationContext.Provider>
  );
}

export function useNotifications(): NotificationContextValue {
  const ctx = useContext(NotificationContext);
  if (!ctx) {
    throw new Error(
      "useNotifications must be used inside <NotificationProvider>."
    );
  }
  return ctx;
}
