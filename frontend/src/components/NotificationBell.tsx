/**
 * Danish in-app notification bell & popover centre (T103, US-16, FR-027).
 *
 * Displays live unread counter, all stored in-app notifications (including alerts
 * whose device push pop-up was suppressed by quiet mode), non-colour-only category
 * badges (icon + Danish text), Escape & click-outside dismissal with focus
 * restoration, and a shortcut to notification & quiet-mode preferences.
 */

import { useEffect, useRef, useState, type ComponentType } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeftRight,
  Bell,
  CheckCheck,
  Clock,
  Megaphone,
  MessageSquare,
  RefreshCw,
  Settings,
  User,
  Users,
  X,
} from "lucide-react";
import type { NotificationCategory } from "../api/types";
import { useNotifications } from "../context/NotificationContext";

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

function categoryMetaDa(category: NotificationCategory): {
  label: string;
  badgeClass: string;
  Icon: ComponentType<{ className?: string; "aria-hidden"?: boolean }>;
} {
  switch (category) {
    case "CRITICAL_SHIFT":
      return {
        label: "Vigtig vagt",
        badgeClass: "bg-amber-100 text-amber-900",
        Icon: AlertTriangle,
      };
    case "SWAP_AND_SICK":
      return {
        label: "Bytte & sygdom",
        badgeClass: "bg-red-100 text-red-900",
        Icon: ArrowLeftRight,
      };
    case "ANNOUNCEMENT":
      return {
        label: "Opslagstavle",
        badgeClass: "bg-brand-100 text-brand-900",
        Icon: Megaphone,
      };
    case "GROUP_CHAT":
      return {
        label: "Butikschat",
        badgeClass: "bg-stone-200 text-stone-800",
        Icon: Users,
      };
    case "DIRECT_CHAT":
      return {
        label: "Direkte besked",
        badgeClass: "bg-sky-100 text-sky-900",
        Icon: User,
      };
    case "TIME_AND_PAYROLL":
      return {
        label: "Timer & løn",
        badgeClass: "bg-emerald-100 text-emerald-900",
        Icon: Clock,
      };
    default:
      return {
        label: "Besked",
        badgeClass: "bg-stone-100 text-stone-700",
        Icon: MessageSquare,
      };
  }
}

export function NotificationBell() {
  const {
    notifications,
    unreadCount,
    isLoading,
    markAsRead,
    markAllAsRead,
    refreshNotifications,
  } = useNotifications();
  const navigate = useNavigate();

  const [open, setOpen] = useState(false);
  const [markingAllRead, setMarkingAllRead] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const buttonRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    const handleMouseDown = (event: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
        buttonRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", handleMouseDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleMouseDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  const handleToggle = () => {
    const nextOpen = !open;
    setOpen(nextOpen);
    if (nextOpen) {
      void refreshNotifications();
    }
  };

  const handleNotificationClick = async (
    id: string,
    linkPath: string | null
  ) => {
    await markAsRead(id);
    setOpen(false);
    if (linkPath) {
      navigate(linkPath);
    }
  };

  const handleMarkAllRead = async () => {
    if (unreadCount === 0 || markingAllRead) {
      return;
    }
    setMarkingAllRead(true);
    try {
      await markAllAsRead();
    } finally {
      setMarkingAllRead(false);
    }
  };

  return (
    <div ref={containerRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        onClick={handleToggle}
        aria-label={
          unreadCount > 0
            ? `Notifikationer (${unreadCount} ulæste)`
            : "Notifikationer"
        }
        aria-haspopup="dialog"
        aria-expanded={open}
        className="relative inline-flex h-11 w-11 items-center justify-center rounded-xl text-stone-700 transition hover:bg-stone-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-700"
      >
        <Bell className="h-5 w-5" aria-hidden={true} />
        {unreadCount > 0 && (
          <span className="absolute right-1.5 top-1.5 flex h-5 min-w-[20px] items-center justify-center rounded-full bg-red-600 px-1 text-[11px] font-semibold tabular-nums text-white">
            {unreadCount > 99 ? "99+" : unreadCount}
          </span>
        )}
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="Notifikationscenter"
          className="origin-popover absolute right-0 top-12 z-40 w-80 max-w-[calc(100vw-2rem)] overflow-hidden rounded-2xl border border-stone-200 bg-white shadow-xl sm:w-96"
        >
          <div className="flex items-center justify-between border-b border-stone-100 px-4 py-3">
            <div className="flex items-center gap-2">
              <span className="text-sm font-semibold text-stone-900">
                Notifikationer
              </span>
              {unreadCount > 0 && (
                <span className="rounded-full bg-brand-100 px-2 py-0.5 text-[11px] font-semibold tabular-nums text-brand-900">
                  {unreadCount} ulæste
                </span>
              )}
            </div>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => void refreshNotifications()}
                disabled={isLoading}
                aria-label="Opdatér notifikationer"
                className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-lg text-stone-600 hover:bg-stone-100 hover:text-stone-900 disabled:opacity-50"
              >
                <RefreshCw
                  className={`h-4 w-4 ${isLoading ? "animate-spin" : ""}`}
                  aria-hidden={true}
                />
              </button>
              <button
                type="button"
                onClick={() => {
                  setOpen(false);
                  buttonRef.current?.focus();
                }}
                aria-label="Luk notifikationer"
                className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-lg text-stone-600 hover:bg-stone-100 hover:text-stone-900"
              >
                <X className="h-4 w-4" aria-hidden={true} />
              </button>
            </div>
          </div>

          {unreadCount > 0 && (
            <div className="flex items-center justify-end border-b border-stone-100 bg-stone-50/80 px-3 py-1.5">
              <button
                type="button"
                onClick={() => void handleMarkAllRead()}
                disabled={markingAllRead}
                className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-semibold text-brand-800 transition hover:bg-brand-50 disabled:opacity-50"
              >
                <CheckCheck className="h-3.5 w-3.5" aria-hidden={true} />
                {markingAllRead ? "Markerer…" : "Markér alt som læst"}
              </button>
            </div>
          )}

          <div className="max-h-80 divide-y divide-stone-100 overflow-y-auto">
            {notifications.length === 0 ? (
              <p className="px-4 py-8 text-center text-sm text-stone-500">
                Ingen notifikationer endnu.
              </p>
            ) : (
              notifications.slice(0, 20).map((item) => {
                const { label, badgeClass, Icon } = categoryMetaDa(
                  item.category
                );
                return (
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
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${badgeClass}`}
                      >
                        <Icon className="h-3 w-3" aria-hidden={true} />
                        {label}
                      </span>
                      <div className="flex items-center gap-1.5">
                        <time
                          dateTime={item.created_at}
                          className="text-[11px] tabular-nums text-stone-600"
                        >
                          {formatDanishTimestamp(item.created_at)}
                        </time>
                        {!item.is_read && (
                          <span
                            aria-label="Ulæst"
                            className="h-2 w-2 shrink-0 rounded-full bg-brand-700"
                          />
                        )}
                      </div>
                    </div>
                    <p className="mt-1.5 text-sm font-semibold text-stone-900">
                      {item.title_da}
                    </p>
                    <p className="mt-0.5 line-clamp-2 text-xs text-stone-600">
                      {item.body_da}
                    </p>
                  </button>
                );
              })
            )}
          </div>

          <div className="border-t border-stone-100 bg-stone-50/80 px-3 py-2">
            <button
              type="button"
              onClick={() => {
                setOpen(false);
                navigate("/indstillinger");
              }}
              className="flex min-h-[44px] w-full items-center justify-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold text-brand-800 transition hover:bg-brand-50"
            >
              <Settings className="h-3.5 w-3.5" aria-hidden={true} />
              Notifikationsindstillinger &amp; fritidsro
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
