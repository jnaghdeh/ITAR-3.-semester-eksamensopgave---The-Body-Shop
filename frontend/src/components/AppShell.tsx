/**
 * Responsive mobile-first bottom-nav + desktop manager sidebar shell (T021).
 *
 * Implements Constitution Principles II & VIII and `CHK016` accessibility:
 * - 100 % Danish user-facing labels, badges, and empty states.
 * - Smartphone-first bottom navigation bar (`>= 44x44px` touch targets) + slide-over
 *   modal drawer with Escape dismissal, Tab focus trapping, and focus restoration.
 * - Desktop/tablet left sidebar with role-gated *Butiksledelse* section for `BUTIKSCHEF`.
 * - Notification bell popover with Escape & click-outside dismissal + `aria-haspopup`.
 * - Non-colour-only toast indicators (icon + Danish status label + border/surface styling).
 */

import { useEffect, useRef, useState, type ComponentType } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeftRight,
  Bell,
  Calendar,
  CalendarClock,
  CalendarDays,
  CalendarOff,
  CheckCircle2,
  Clock,
  FileSpreadsheet,
  Info,
  LogOut,
  Megaphone,
  Menu,
  MessageSquare,
  Settings,
  UserCog,
  Users,
  X,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { useNotifications, type ToastItem } from "../context/NotificationContext";
import { ConnectionBanner } from "./ConnectionBanner";

interface NavItem {
  to: string;
  label: string;
  shortLabel?: string;
  icon: ComponentType<{ className?: string; "aria-hidden"?: boolean }>;
  managerOnly?: boolean;
}

const DAILY_NAV_ITEMS: NavItem[] = [
  { to: "/min-vagtplan", label: "Min vagtplan", shortLabel: "Vagter", icon: Calendar },
  { to: "/teamoversigt", label: "Teamoversigt", icon: Users },
  { to: "/vagtbytte", label: "Ledige vagter & bytte", shortLabel: "Bytte", icon: ArrowLeftRight },
  { to: "/chat", label: "Vagt- og teamchat", shortLabel: "Chat", icon: MessageSquare },
  { to: "/opslagstavle", label: "Opslagstavle", shortLabel: "Opslag", icon: Megaphone },
  { to: "/timer", label: "Stempel & timer", shortLabel: "Timer", icon: Clock },
  { to: "/utilgaengelighed", label: "Utilgængelighed", icon: CalendarClock },
];

const MANAGER_NAV_ITEMS: NavItem[] = [
  { to: "/planlaegger", label: "Vagtplanlægger", icon: CalendarDays, managerOnly: true },
  { to: "/fravaer", label: "Fraværskalender", icon: CalendarOff, managerOnly: true },
  { to: "/loenkontrol", label: "Lønkontrol & eksport", icon: FileSpreadsheet, managerOnly: true },
  { to: "/medarbejdere", label: "Medarbejdere", icon: UserCog, managerOnly: true },
];

const ACCOUNT_NAV_ITEMS: NavItem[] = [
  { to: "/indstillinger", label: "Indstillinger", icon: Settings },
];

const MOBILE_BOTTOM_TABS: NavItem[] = [
  DAILY_NAV_ITEMS[0], // Min vagtplan
  DAILY_NAV_ITEMS[2], // Vagtbytte
  DAILY_NAV_ITEMS[3], // Chat
  DAILY_NAV_ITEMS[4], // Opslagstavle
  DAILY_NAV_ITEMS[5], // Timer
];

const ALL_NAV_ITEMS: NavItem[] = [
  ...DAILY_NAV_ITEMS,
  ...MANAGER_NAV_ITEMS,
  ...ACCOUNT_NAV_ITEMS,
];

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function matchesNavRoute(pathname: string, targetPath: string): boolean {
  return pathname === targetPath || pathname.startsWith(`${targetPath}/`);
}

function formatDanishTimestamp(iso: string): string {
  try {
    return new Intl.DateTimeFormat("da-DK", {
      timeZone: "Europe/Copenhagen",
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(iso));
  } catch {
    return "";
  }
}

function roleLabelDa(role: string | undefined): string {
  return role === "BUTIKSCHEF" ? "Butikschef" : "Butiksmedarbejder";
}

function toastPresentation(variant: ToastItem["variant"]): {
  labelDa: string;
  containerClass: string;
  badgeClass: string;
  Icon: ComponentType<{ className?: string; "aria-hidden"?: boolean }>;
} {
  switch (variant) {
    case "warning":
      return {
        labelDa: "Advarsel",
        containerClass: "border-amber-300 bg-amber-50",
        badgeClass: "text-amber-800",
        Icon: AlertTriangle,
      };
    case "error":
      return {
        labelDa: "Fejl",
        containerClass: "border-red-300 bg-red-50",
        badgeClass: "text-red-800",
        Icon: AlertCircle,
      };
    case "success":
      return {
        labelDa: "Bekræftet",
        containerClass: "border-emerald-300 bg-emerald-50",
        badgeClass: "text-emerald-800",
        Icon: CheckCircle2,
      };
    case "info":
    default:
      return {
        labelDa: "Info",
        containerClass: "border-stone-200 bg-white",
        badgeClass: "text-brand-800",
        Icon: Info,
      };
  }
}

export function AppShell() {
  const { user, isManager, signOut } = useAuth();
  const { notifications, unreadCount, toasts, markAsRead, dismissToast } =
    useNotifications();
  const location = useLocation();
  const navigate = useNavigate();

  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);

  const notifContainerRef = useRef<HTMLDivElement | null>(null);
  const notifButtonRef = useRef<HTMLButtonElement | null>(null);
  const mobileMenuButtonRef = useRef<HTMLButtonElement | null>(null);
  const mobileDrawerRef = useRef<HTMLDivElement | null>(null);
  const mobileCloseButtonRef = useRef<HTMLButtonElement | null>(null);

  const currentNav = ALL_NAV_ITEMS.find((item) =>
    matchesNavRoute(location.pathname, item.to)
  );
  const pageTitle = currentNav?.label ?? "BodyShift";

  // Close notification popover on Escape or outside click; return focus on Escape.
  useEffect(() => {
    if (!notifOpen) {
      return;
    }
    const handleMouseDown = (event: MouseEvent) => {
      if (
        notifContainerRef.current &&
        !notifContainerRef.current.contains(event.target as Node)
      ) {
        setNotifOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setNotifOpen(false);
        notifButtonRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", handleMouseDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleMouseDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [notifOpen]);

  // Modal drawer keyboard handling: move initial focus inside, trap Tab, close on Escape,
  // and restore focus to the menu button on close.
  useEffect(() => {
    if (!mobileMenuOpen) {
      return;
    }
    mobileCloseButtonRef.current?.focus();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setMobileMenuOpen(false);
        mobileMenuButtonRef.current?.focus();
        return;
      }
      if (event.key === "Tab" && mobileDrawerRef.current) {
        const focusables = Array.from(
          mobileDrawerRef.current.querySelectorAll<HTMLElement>(
            FOCUSABLE_SELECTOR
          )
        );
        if (focusables.length === 0) {
          return;
        }
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    };

    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [mobileMenuOpen]);

  const closeMobileMenu = () => {
    setMobileMenuOpen(false);
    mobileMenuButtonRef.current?.focus();
  };

  const handleSignOut = async () => {
    setMobileMenuOpen(false);
    setNotifOpen(false);
    await signOut();
    navigate("/login", { replace: true });
  };

  const handleNotificationClick = async (
    id: string,
    linkPath: string | null
  ) => {
    await markAsRead(id);
    setNotifOpen(false);
    if (linkPath) {
      navigate(linkPath);
    }
  };

  const renderSidebarLinks = (items: NavItem[], onNavigate?: () => void) => (
    <ul className="space-y-1">
      {items.map((item) => {
        const Icon = item.icon;
        return (
          <li key={item.to}>
            <NavLink
              to={item.to}
              onClick={onNavigate}
              className={({ isActive }) =>
                [
                  "flex min-h-[44px] items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium transition",
                  isActive
                    ? "bg-brand-800 text-white shadow-sm"
                    : "text-brand-100 hover:bg-brand-800/60 hover:text-white",
                ].join(" ")
              }
            >
              <Icon className="h-4 w-4 shrink-0" aria-hidden={true} />
              <span className="truncate">{item.label}</span>
            </NavLink>
          </li>
        );
      })}
    </ul>
  );

  return (
    <div className="flex min-h-screen bg-stone-50 text-stone-900">
      {/* Desktop / Tablet Sidebar */}
      <aside
        aria-label="Hovednavigation"
        className="hidden md:flex md:w-64 md:shrink-0 md:flex-col bg-brand-900 text-white"
      >
        <div className="flex h-16 items-center gap-3 border-b border-brand-800 px-5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-brand-700 font-bold tracking-tight text-white">
            BS
          </div>
          <div className="min-w-0">
            <p className="truncate text-base font-semibold leading-tight">
              BodyShift
            </p>
            <p className="truncate text-xs text-brand-200">
              The Body Shop · Frederiksberg
            </p>
          </div>
        </div>

        <nav className="flex-1 space-y-6 overflow-y-auto px-3 py-5">
          <div>
            <p className="mb-2 px-3 text-[11px] font-semibold uppercase tracking-wider text-brand-300">
              Daglig drift
            </p>
            {renderSidebarLinks(DAILY_NAV_ITEMS)}
          </div>

          {isManager && (
            <div>
              <p className="mb-2 px-3 text-[11px] font-semibold uppercase tracking-wider text-brand-300">
                Butiksledelse
              </p>
              {renderSidebarLinks(MANAGER_NAV_ITEMS)}
            </div>
          )}

          <div>
            <p className="mb-2 px-3 text-[11px] font-semibold uppercase tracking-wider text-brand-300">
              Konto
            </p>
            {renderSidebarLinks(ACCOUNT_NAV_ITEMS)}
          </div>
        </nav>

        <div className="border-t border-brand-800 p-4">
          <div className="mb-3 min-w-0">
            <p className="truncate text-sm font-medium text-white">
              {user?.full_name}
            </p>
            <p className="truncate text-xs text-brand-200">
              {roleLabelDa(user?.role)}
            </p>
          </div>
          <button
            type="button"
            onClick={handleSignOut}
            className="flex min-h-[44px] w-full items-center justify-center gap-2 rounded-xl border border-brand-700 bg-brand-800/70 px-3 py-2 text-xs font-medium text-brand-50 transition hover:bg-brand-800"
          >
            <LogOut className="h-4 w-4" aria-hidden={true} />
            Log ud
          </button>
        </div>
      </aside>

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top Bar (Mobile + Desktop) */}
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-stone-200 bg-white/95 px-4 backdrop-blur md:h-16 md:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <button
              ref={mobileMenuButtonRef}
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              aria-label="Åbn menu"
              aria-haspopup="dialog"
              aria-expanded={mobileMenuOpen}
              className="inline-flex h-11 w-11 items-center justify-center rounded-xl text-stone-700 hover:bg-stone-100 md:hidden"
            >
              <Menu className="h-5 w-5" aria-hidden={true} />
            </button>
            <h1 className="truncate text-base font-semibold text-stone-900 md:text-lg">
              {pageTitle}
            </h1>
          </div>

          <div ref={notifContainerRef} className="relative flex items-center gap-2">
            {/* Notification Bell */}
            <button
              ref={notifButtonRef}
              type="button"
              onClick={() => setNotifOpen((prev) => !prev)}
              aria-label={
                unreadCount > 0
                  ? `Notifikationer (${unreadCount} ulæste)`
                  : "Notifikationer"
              }
              aria-haspopup="dialog"
              aria-expanded={notifOpen}
              className="relative inline-flex h-11 w-11 items-center justify-center rounded-xl text-stone-700 transition hover:bg-stone-100"
            >
              <Bell className="h-5 w-5" aria-hidden={true} />
              {unreadCount > 0 && (
                <span className="absolute right-1.5 top-1.5 flex h-5 min-w-[20px] items-center justify-center rounded-full bg-red-600 px-1 text-[11px] font-semibold text-white">
                  {unreadCount > 99 ? "99+" : unreadCount}
                </span>
              )}
            </button>

            <span className="hidden rounded-full bg-brand-50 px-3 py-1 text-xs font-medium text-brand-800 md:inline-flex">
              {roleLabelDa(user?.role)}
            </span>

            {/* Notification Popover */}
            {notifOpen && (
              <div
                role="dialog"
                aria-label="Notifikationer"
                className="absolute right-0 top-12 z-40 w-80 max-w-[calc(100vw-2rem)] rounded-2xl border border-stone-200 bg-white shadow-xl"
              >
                <div className="flex items-center justify-between border-b border-stone-100 px-4 py-3">
                  <span className="text-sm font-semibold text-stone-900">
                    Notifikationer
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setNotifOpen(false);
                      notifButtonRef.current?.focus();
                    }}
                    aria-label="Luk notifikationer"
                    className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-stone-500 hover:bg-stone-100"
                  >
                    <X className="h-4 w-4" aria-hidden={true} />
                  </button>
                </div>
                <div className="max-h-80 overflow-y-auto divide-y divide-stone-100">
                  {notifications.length === 0 ? (
                    <p className="px-4 py-6 text-center text-sm text-stone-500">
                      Ingen notifikationer endnu.
                    </p>
                  ) : (
                    notifications.slice(0, 15).map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() =>
                          void handleNotificationClick(item.id, item.link_path)
                        }
                        className={[
                          "block w-full px-4 py-3 text-left transition hover:bg-stone-50",
                          item.is_read ? "bg-white" : "bg-brand-50/50",
                        ].join(" ")}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <p className="text-sm font-medium text-stone-900">
                            {item.title_da}
                          </p>
                          {!item.is_read && (
                            <span
                              aria-label="Ulæst"
                              className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-brand-600"
                            />
                          )}
                        </div>
                        <p className="mt-0.5 text-xs text-stone-600">
                          {item.body_da}
                        </p>
                        <p className="mt-1 text-[11px] text-stone-400">
                          {formatDanishTimestamp(item.created_at)}
                        </p>
                      </button>
                    ))
                  )}
                </div>
              </div>
            )}
          </div>
        </header>

        {/* Connection & DB Outage Banner */}
        <ConnectionBanner />

        {/* Page Content */}
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-5 pb-24 md:px-6 md:py-6 md:pb-8">
          <Outlet />
        </main>
      </div>

      {/* Mobile Bottom Navigation Bar */}
      <nav
        aria-label="Mobilnavigation"
        className="fixed inset-x-0 bottom-0 z-30 border-t border-stone-200 bg-white/95 backdrop-blur md:hidden"
      >
        <ul className="grid grid-cols-5">
          {MOBILE_BOTTOM_TABS.map((item) => {
            const Icon = item.icon;
            return (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  className={({ isActive }) =>
                    [
                      "flex min-h-[58px] flex-col items-center justify-center gap-1 px-1 py-2 text-[11px] font-medium transition",
                      isActive
                        ? "text-brand-800"
                        : "text-stone-500 hover:text-stone-900",
                    ].join(" ")
                  }
                >
                  <Icon className="h-5 w-5" aria-hidden={true} />
                  <span className="truncate">
                    {item.shortLabel ?? item.label}
                  </span>
                </NavLink>
              </li>
            );
          })}
        </ul>
      </nav>

      {/* Mobile Slide-Over Modal Drawer */}
      {mobileMenuOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Navigationsmenu"
          className="fixed inset-0 z-50 flex md:hidden"
        >
          <div
            className="fixed inset-0 bg-stone-950/50"
            onClick={closeMobileMenu}
          />
          <div
            ref={mobileDrawerRef}
            className="relative flex w-72 max-w-[85vw] flex-col bg-brand-900 text-white shadow-2xl"
          >
            <div className="flex h-14 items-center justify-between border-b border-brand-800 px-4">
              <div>
                <p className="text-base font-semibold">BodyShift</p>
                <p className="text-xs text-brand-200">
                  The Body Shop · Frederiksberg
                </p>
              </div>
              <button
                ref={mobileCloseButtonRef}
                type="button"
                onClick={closeMobileMenu}
                aria-label="Luk menu"
                className="inline-flex h-11 w-11 items-center justify-center rounded-xl text-brand-100 hover:bg-brand-800"
              >
                <X className="h-5 w-5" aria-hidden={true} />
              </button>
            </div>

            <div className="flex-1 space-y-6 overflow-y-auto px-3 py-4">
              <div>
                <p className="mb-2 px-3 text-[11px] font-semibold uppercase tracking-wider text-brand-300">
                  Daglig drift
                </p>
                {renderSidebarLinks(DAILY_NAV_ITEMS, closeMobileMenu)}
              </div>

              {isManager && (
                <div>
                  <p className="mb-2 px-3 text-[11px] font-semibold uppercase tracking-wider text-brand-300">
                    Butiksledelse
                  </p>
                  {renderSidebarLinks(MANAGER_NAV_ITEMS, closeMobileMenu)}
                </div>
              )}

              <div>
                <p className="mb-2 px-3 text-[11px] font-semibold uppercase tracking-wider text-brand-300">
                  Konto
                </p>
                {renderSidebarLinks(ACCOUNT_NAV_ITEMS, closeMobileMenu)}
              </div>
            </div>

            <div className="border-t border-brand-800 p-4">
              <p className="truncate text-sm font-medium">{user?.full_name}</p>
              <p className="mb-3 truncate text-xs text-brand-200">
                {roleLabelDa(user?.role)}
              </p>
              <button
                type="button"
                onClick={handleSignOut}
                className="flex min-h-[44px] w-full items-center justify-center gap-2 rounded-xl border border-brand-700 bg-brand-800 px-3 py-2 text-sm font-medium text-white"
              >
                <LogOut className="h-4 w-4" aria-hidden={true} />
                Log ud
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Live Toast Stack (non-colour-only cues: icon + Danish label + border) */}
      {toasts.length > 0 && (
        <div
          aria-live="polite"
          className="pointer-events-none fixed bottom-20 right-4 z-40 flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2 md:bottom-5"
        >
          {toasts.map((toast) => {
            const { labelDa, containerClass, badgeClass, Icon } =
              toastPresentation(toast.variant);
            return (
              <div
                key={toast.id}
                role={toast.variant === "error" || toast.variant === "warning" ? "alert" : "status"}
                className={`pointer-events-auto rounded-2xl border p-3.5 shadow-lg ${containerClass}`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex min-w-0 items-start gap-2.5">
                    <Icon
                      className={`mt-0.5 h-4 w-4 shrink-0 ${badgeClass}`}
                      aria-hidden={true}
                    />
                    <div className="min-w-0">
                      <span
                        className={`block text-[11px] font-semibold uppercase tracking-wide ${badgeClass}`}
                      >
                        {labelDa}
                      </span>
                      <p className="text-sm font-semibold text-stone-900">
                        {toast.titleDa}
                      </p>
                      <p className="mt-0.5 text-xs text-stone-700">
                        {toast.bodyDa}
                      </p>
                      {toast.linkPath && (
                        <button
                          type="button"
                          onClick={() => {
                            dismissToast(toast.id);
                            navigate(toast.linkPath!);
                          }}
                          className="mt-2 inline-flex min-h-[32px] items-center text-xs font-semibold text-brand-800 underline hover:text-brand-950"
                        >
                          Åbn
                        </button>
                      )}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => dismissToast(toast.id)}
                    aria-label="Luk besked"
                    className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-stone-500 hover:bg-black/5 hover:text-stone-800"
                  >
                    <X className="h-4 w-4" aria-hidden={true} />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
