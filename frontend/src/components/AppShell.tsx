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
import { NotificationBell } from "./NotificationBell";

interface NavItem {
  to: string;
  label: string;
  shortLabel?: string;
  icon: ComponentType<{ className?: string; "aria-hidden"?: boolean }>;
  managerOnly?: boolean;
}

const DAILY_NAV_ITEMS: NavItem[] = [
  { to: "/min-vagtplan", label: "Min vagtplan", shortLabel: "Vagter", icon: Calendar },
  { to: "/teamoversigt", label: "Vagtoversigt", icon: Users },
  { to: "/vagtbytte", label: "Ledige vagter & bytte", shortLabel: "Bytte", icon: ArrowLeftRight },
  { to: "/chat", label: "Chat", shortLabel: "Chat", icon: MessageSquare },
  { to: "/opslagstavle", label: "Opslagstavle", shortLabel: "Opslag", icon: Megaphone },
  { to: "/timer", label: "Stempel & timer", shortLabel: "Timer", icon: Clock },
  { to: "/utilgaengelighed", label: "Fraværsanmodning", icon: CalendarClock },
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
  if (targetPath === "/teamoversigt" && (pathname === "/vagtoversigt" || pathname.startsWith("/vagtoversigt/"))) {
    return true;
  }
  if (
    targetPath === "/utilgaengelighed" &&
    (pathname === "/fravaersanmodning" || pathname.startsWith("/fravaersanmodning/"))
  ) {
    return true;
  }
  return pathname === targetPath || pathname.startsWith(`${targetPath}/`);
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
  const { toasts, dismissToast, navBadges, refreshNavBadges } = useNotifications();
  const location = useLocation();
  const navigate = useNavigate();

  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const mobileMenuButtonRef = useRef<HTMLButtonElement | null>(null);
  const mobileDrawerRef = useRef<HTMLDivElement | null>(null);
  const mobileCloseButtonRef = useRef<HTMLButtonElement | null>(null);

  const currentNav = ALL_NAV_ITEMS.find((item) =>
    matchesNavRoute(location.pathname, item.to)
  );
  const pageTitle = currentNav?.label ?? "BodyShift";

  // Keep SPA document title synced per route (WCAG 2.4.2 Page Titled)
  useEffect(() => {
    document.title = `${pageTitle} | BodyShift – The Body Shop`;
  }, [pageTitle]);

  // Refresh pending-action nav badges on route navigation so completed actions clear immediately (T156)
  useEffect(() => {
    void refreshNavBadges();
  }, [location.pathname, refreshNavBadges]);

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
    await signOut();
    navigate("/login", { replace: true });
  };

  const renderSidebarLinks = (items: NavItem[], onNavigate?: () => void) => (
    <ul className="space-y-1">
      {items.map((item) => {
        const Icon = item.icon;
        const badgeCount = navBadges[item.to] ?? 0;
        const badgeAriaNoun =
          item.to === "/chat"
            ? "ulæste beskeder"
            : item.to === "/opslagstavle"
              ? "ulæste opslag"
              : "afventende handlinger";
        return (
          <li key={item.to}>
            <NavLink
              to={item.to}
              onClick={onNavigate}
              aria-label={
                badgeCount > 0
                  ? `${item.label} (${badgeCount} ${badgeAriaNoun})`
                  : undefined
              }
              className={({ isActive }) =>
                [
                  "flex min-h-[44px] items-center gap-3 rounded-xl px-3 py-2 text-sm transition",
                  badgeCount > 0 ? "font-bold text-white" : "font-medium",
                  isActive
                    ? "bg-brand-800 text-white shadow-sm"
                    : badgeCount > 0
                      ? "bg-brand-800/40 text-white hover:bg-brand-800/70"
                      : "text-brand-100 hover:bg-brand-800/60 hover:text-white",
                ].join(" ")
              }
            >
              <Icon className="h-4 w-4 shrink-0" aria-hidden={true} />
              <span className="truncate">{item.label}</span>
              {badgeCount > 0 && (
                <span
                  aria-hidden={true}
                  className="ml-auto inline-flex min-h-[20px] min-w-[20px] shrink-0 items-center justify-center rounded-full bg-red-600 px-1.5 text-[11px] font-bold leading-none text-white tabular-nums shadow-sm"
                >
                  {badgeCount > 99 ? "99+" : badgeCount}
                </span>
              )}
            </NavLink>
          </li>
        );
      })}
    </ul>
  );

  return (
    <div className="flex min-h-screen bg-stone-50 text-stone-900">
      {/* WCAG 2.4.1 Bypass Blocks — Danish skip link */}
      <a
        href="#hovedindhold"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[70] focus:inline-flex focus:min-h-[44px] focus:items-center focus:rounded-xl focus:bg-brand-900 focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-white focus:shadow-lg"
      >
        Spring til hovedindhold
      </a>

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
        <header className="safe-top sticky top-0 z-30 flex min-h-14 items-center justify-between border-b border-stone-200 bg-white/95 px-4 backdrop-blur md:min-h-16 md:px-6">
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

          <div className="flex items-center gap-2">
            {/* Notification Bell (T103) */}
            <NotificationBell />

            <span className="hidden rounded-full bg-brand-50 px-3 py-1 text-xs font-medium text-brand-800 md:inline-flex">
              {roleLabelDa(user?.role)}
            </span>
          </div>
        </header>

        {/* Connection & DB Outage Banner */}
        <ConnectionBanner />

        {/* Page Content */}
        <main
          id="hovedindhold"
          tabIndex={-1}
          className="pb-safe-nav mx-auto w-full max-w-6xl flex-1 px-4 py-5 focus:outline-none md:px-6 md:py-6 md:pb-8"
        >
          <Outlet />
        </main>
      </div>

      {/* Mobile Bottom Navigation Bar (#4 Touch Target, #8 Safe Area, #17 Jakob's Law) */}
      <nav
        aria-label="Mobilnavigation"
        className="safe-bottom safe-x fixed inset-x-0 bottom-0 z-30 border-t border-stone-200 bg-white/95 backdrop-blur md:hidden"
      >
        <ul className="grid grid-cols-5">
          {MOBILE_BOTTOM_TABS.map((item) => {
            const Icon = item.icon;
            const badgeCount = navBadges[item.to] ?? 0;
            const badgeAriaNoun =
              item.to === "/chat"
                ? "ulæste beskeder"
                : item.to === "/opslagstavle"
                  ? "ulæste opslag"
                  : "afventende handlinger";
            return (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  aria-label={
                    badgeCount > 0
                      ? `${item.label} (${badgeCount} ${badgeAriaNoun})`
                      : undefined
                  }
                  className={({ isActive }) =>
                    [
                      "flex min-h-[58px] flex-col items-center justify-center gap-1 px-1 py-2 text-[11px] transition",
                      badgeCount > 0 ? "font-bold" : "font-medium",
                      isActive
                        ? "font-semibold text-brand-800"
                        : badgeCount > 0
                          ? "text-stone-900"
                          : "text-stone-600 hover:text-stone-900",
                    ].join(" ")
                  }
                >
                  <span className="relative inline-flex">
                    <Icon className="h-5 w-5" aria-hidden={true} />
                    {badgeCount > 0 && (
                      <span
                        aria-hidden={true}
                        className="absolute -right-2.5 -top-1.5 inline-flex min-h-[16px] min-w-[16px] items-center justify-center rounded-full bg-red-600 px-1 text-[10px] font-bold leading-none text-white tabular-nums"
                      >
                        {badgeCount > 99 ? "99+" : badgeCount}
                      </span>
                    )}
                  </span>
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
            className="origin-drawer-left safe-top safe-bottom relative flex w-72 max-w-[85vw] flex-col bg-brand-900 text-white shadow-2xl"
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

      {/* Live Toast Stack (non-colour-only cues + #14 milestone flourish on success) */}
      {toasts.length > 0 && (
        <div
          aria-live="polite"
          className="bottom-safe-toast pointer-events-none fixed right-4 z-40 flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2 md:bottom-5"
        >
          {toasts.map((toast) => {
            const { labelDa, containerClass, badgeClass, Icon } =
              toastPresentation(toast.variant);
            return (
              <div
                key={toast.id}
                role={toast.variant === "error" || toast.variant === "warning" ? "alert" : "status"}
                className={`pointer-events-auto rounded-2xl border p-3.5 shadow-lg ${containerClass} ${
                  toast.variant === "success" ? "milestone-toast" : ""
                }`}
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
                          className="hit-area-expand mt-2 inline-flex min-h-[36px] items-center text-xs font-semibold text-brand-800 underline hover:text-brand-950"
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
                    className="hit-area-expand inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-stone-600 hover:bg-black/5 hover:text-stone-900"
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
