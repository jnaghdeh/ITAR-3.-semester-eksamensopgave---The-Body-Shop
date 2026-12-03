/**
 * Contextual shift chat & messaging page (T091, US-14, FR-024; extended for US-16 in T103).
 *
 * Implements FR-024:
 * - Pinned shift header displaying date, time window (`Europe/Copenhagen`), colour-coded +
 *   Danish-labelled shift type badge, and open status (*Ledig vagt* / *Ledig grundet Sygdom*).
 * - Real-time WebSocket message feed (`chat.message`) without page reload and live sync on
 *   `shift.updated`, `swap.updated`, and `schedule.published`.
 * - Read-only archive indicator and locked composer once `NOW() >= shift.ends_at`.
 * - Direct *"Overtag"* CTA on open-shift threads: enabled for pre-validated eligible colleagues
 *   (submitting an `AFVENTER_CHEF` claim and linked `SHIFT_TAKEOVER_REQUEST` chat event without
 *   altering the schedule prematurely) and **disabled with the exact Danish labour-law or
 *   competency reason** for ineligible colleagues.
 * - Responsive mobile-first layout (`>= 375px`, `>= 44x44px` touch targets, zero horizontal scroll).
 */

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
} from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  Archive,
  ArrowLeft,
  Calendar,
  Check,
  CheckCheck,
  CheckCircle2,
  Clock,
  Hand,
  Megaphone,
  MessageSquare,
  MessageSquarePlus,
  Radio,
  RefreshCw,
  Search,
  Send,
  ShieldCheck,
  User,
  Users,
  X,
} from "lucide-react";
import {
  ApiError,
  fetchChatMessages,
  fetchChatThreads,
  fetchColleagues,
  fetchOpenShifts,
  fetchSwapRequests,
  openOrCreateChatThread,
  sendChatMessage,
  takeoverShiftFromChat,
} from "../api/client";
import type {
  ChatMessageRead,
  ChatReadReceipt,
  ChatThreadRead,
  Competency,
  EmployeeColleagueSummary,
  OpenShiftRead,
  SwapRequestRead,
} from "../api/types";
import { formatShiftTimeDa } from "../components/ShiftCard";
import { useAuth } from "../context/AuthContext";
import { useNotifications } from "../context/NotificationContext";

type ThreadFilter = "ALL" | "GROUP" | "DIRECT" | "SHIFT";

function roleLabelDa(role: string): string {
  return role === "BUTIKSCHEF" ? "Butikschef" : "Butiksmedarbejder";
}

function competencyLabelDa(comp: Competency): string {
  switch (comp) {
    case "AABNE_LUKKEANSVARLIG":
      return "Åbne-/lukkeansvarlig";
    case "ERFAREN":
      return "Erfaren";
    case "NYANSAT":
      return "Nyansat";
    default:
      return comp;
  }
}

function formatLongDateDa(localDate: string): string {
  try {
    const [y, m, d] = localDate.split("-").map(Number);
    const formatted = new Intl.DateTimeFormat("da-DK", {
      weekday: "long",
      day: "numeric",
      month: "short",
      year: "numeric",
    }).format(new Date(y, m - 1, d));
    return formatted.charAt(0).toUpperCase() + formatted.slice(1);
  } catch {
    return localDate;
  }
}

function formatShortDateDa(localDate: string): string {
  try {
    const [y, m, d] = localDate.split("-").map(Number);
    return new Intl.DateTimeFormat("da-DK", {
      day: "2-digit",
      month: "short",
    }).format(new Date(y, m - 1, d));
  } catch {
    return localDate;
  }
}

function formatMessageTimeDa(iso: string): string {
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

function isChatReadWsData(
  data: unknown
): data is {
  thread_id: string;
  employee_id: string;
  employee_name: string;
  last_read_at: string;
} {
  if (typeof data !== "object" || data === null) {
    return false;
  }
  const obj = data as Record<string, unknown>;
  return (
    typeof obj.thread_id === "string" &&
    typeof obj.employee_id === "string" &&
    typeof obj.employee_name === "string" &&
    typeof obj.last_read_at === "string"
  );
}

export function formatLastMessagePreview(
  msg: ChatMessageRead,
  currentUserId?: string
): string {
  const firstName =
    currentUserId && msg.sender_id === currentUserId
      ? "Dig"
      : msg.sender_name.trim().split(/\s+/)[0] || msg.sender_name;
  const compactBody = msg.body.replace(/\s+/g, " ").trim();
  return `${firstName}: ${compactBody}`;
}

function isChatMessageWsData(data: unknown): data is ChatMessageRead {
  if (typeof data !== "object" || data === null) {
    return false;
  }
  const obj = data as Record<string, unknown>;
  return (
    typeof obj.id === "string" &&
    typeof obj.thread_id === "string" &&
    typeof obj.sender_id === "string" &&
    typeof obj.sender_name === "string" &&
    typeof obj.body === "string" &&
    typeof obj.message_kind === "string" &&
    typeof obj.created_at === "string"
  );
}

export function VagtOgTeamChatPage() {
  const { user } = useAuth();
  const {
    notifications,
    markChatThreadReadLocally,
    pushToast,
    refreshNotifications,
    subscribeWsEvent,
    wsStatus,
  } = useNotifications();
  const [searchParams, setSearchParams] = useSearchParams();

  const shiftIdParam = searchParams.get("shiftId");
  const threadIdParam = searchParams.get("threadId");

  const [threads, setThreads] = useState<ChatThreadRead[]>([]);
  const [colleagues, setColleagues] = useState<EmployeeColleagueSummary[]>([]);
  const [openShifts, setOpenShifts] = useState<OpenShiftRead[]>([]);
  const [swapRequests, setSwapRequests] = useState<SwapRequestRead[]>([]);
  const [selectedThreadId, setSelectedThreadId] = useState<string | null>(
    threadIdParam
  );
  const [threadFilter, setThreadFilter] = useState<ThreadFilter>("ALL");
  const [dmPickerOpen, setDmPickerOpen] = useState(false);
  const [colleagueSearch, setColleagueSearch] = useState("");
  const [isOpeningDirect, setIsOpeningDirect] = useState<string | null>(null);

  const [messages, setMessages] = useState<ChatMessageRead[]>([]);
  const [draftBody, setDraftBody] = useState("");
  const [isLoadingThreads, setIsLoadingThreads] = useState(true);
  const [isLoadingMessages, setIsLoadingMessages] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [isTakingOver, setIsTakingOver] = useState(false);

  const [pageErrorDa, setPageErrorDa] = useState<string | null>(null);
  const [threadErrorDa, setThreadErrorDa] = useState<string | null>(null);
  const [takeoverErrorDa, setTakeoverErrorDa] = useState<string | null>(null);

  // Mobile master/detail toggle (false = show thread list on < lg, true = show active chat)
  const [mobileShowDetail, setMobileShowDetail] = useState<boolean>(
    Boolean(shiftIdParam || threadIdParam)
  );

  const messagesContainerRef = useRef<HTMLDivElement | null>(null);
  const messageLoadSeqRef = useRef(0);
  const activeThreadIdRef = useRef<string | null>(selectedThreadId);
  useEffect(() => {
    activeThreadIdRef.current = selectedThreadId;
  }, [selectedThreadId]);

  const loadThreadsAndContext = useCallback(
    async (opts?: { silent?: boolean }) => {
      if (opts?.silent) {
        setIsRefreshing(true);
      } else {
        setIsLoadingThreads(true);
      }
      setPageErrorDa(null);

      try {
        const [threadList, openList, swapList, colleagueList] =
          await Promise.all([
            fetchChatThreads(),
            fetchOpenShifts(),
            fetchSwapRequests(),
            fetchColleagues(),
          ]);
        setThreads(threadList);
        setOpenShifts(openList);
        setSwapRequests(swapList);
        setColleagues(colleagueList);

        setSelectedThreadId((prev) => {
          if (prev && threadList.some((t) => t.id === prev)) {
            return prev;
          }
          const storeGroupThread = threadList.find(
            (t) => t.thread_type === "STORE_GROUP"
          );
          const firstShiftThread = threadList.find(
            (t) => t.thread_type === "SHIFT"
          );
          return (storeGroupThread ?? firstShiftThread ?? threadList[0])?.id ?? null;
        });
      } catch (err) {
        setPageErrorDa(
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke indlæse chattråde. Prøv igen om et øjeblik."
        );
      } finally {
        setIsLoadingThreads(false);
        setIsRefreshing(false);
      }
    },
    []
  );

  const loadMessages = useCallback(
    async (threadId: string, opts?: { silent?: boolean }) => {
      const seq = ++messageLoadSeqRef.current;
      if (!opts?.silent) {
        setIsLoadingMessages(true);
      }
      setThreadErrorDa(null);
      try {
        const list = await fetchChatMessages(threadId);
        if (
          activeThreadIdRef.current === threadId &&
          messageLoadSeqRef.current === seq
        ) {
          setMessages(list);
          const newest = list.length > 0 ? list[list.length - 1] : null;
          if (newest) {
            setThreads((prev) =>
              prev.map((t) =>
                t.id === threadId ? { ...t, last_message: newest } : t
              )
            );
          }
        }
        markChatThreadReadLocally(threadId);
        void refreshNotifications();
      } catch (err) {
        if (
          activeThreadIdRef.current === threadId &&
          messageLoadSeqRef.current === seq
        ) {
          setThreadErrorDa(
            err instanceof ApiError
              ? err.detail
              : "Kunne ikke hente beskederne i denne chattråd."
          );
        }
      } finally {
        if (
          activeThreadIdRef.current === threadId &&
          messageLoadSeqRef.current === seq
        ) {
          setIsLoadingMessages(false);
        }
      }
    },
    [markChatThreadReadLocally, refreshNotifications]
  );

  useEffect(() => {
    void loadThreadsAndContext();
  }, [loadThreadsAndContext]);

  // Deep-link `/chat?shiftId=<uuid>`: open or create the contextual SHIFT thread automatically
  useEffect(() => {
    if (!shiftIdParam) {
      return;
    }
    let cancelled = false;
    setPageErrorDa(null);
    setTakeoverErrorDa(null);

    openOrCreateChatThread({
      thread_type: "SHIFT",
      shift_id: shiftIdParam,
    })
      .then((opened) => {
        if (cancelled) {
          return;
        }
        setThreads((prev) => {
          const without = prev.filter((t) => t.id !== opened.id);
          return [opened, ...without];
        });
        setSelectedThreadId(opened.id);
        setMobileShowDetail(true);
        setSearchParams({ threadId: opened.id }, { replace: true });
      })
      .catch((err) => {
        if (cancelled) {
          return;
        }
        setPageErrorDa(
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke åbne vagtchatten for den valgte vagt."
        );
      });

    return () => {
      cancelled = true;
    };
  }, [shiftIdParam, setSearchParams]);

  // Sync URL `threadId` query parameter when navigated externally
  useEffect(() => {
    if (threadIdParam && threadIdParam !== activeThreadIdRef.current) {
      setSelectedThreadId(threadIdParam);
      setMobileShowDetail(true);
    }
  }, [threadIdParam]);

  // Fetch messages whenever active thread changes
  useEffect(() => {
    if (!selectedThreadId) {
      setMessages([]);
      setIsLoadingMessages(false);
      return;
    }
    setTakeoverErrorDa(null);
    void loadMessages(selectedThreadId);
  }, [selectedThreadId, loadMessages]);

  // Scroll only the internal messages pane (never the outer browser page)
  useEffect(() => {
    const container = messagesContainerRef.current;
    if (!container || isLoadingMessages) {
      return;
    }
    container.scrollTop = container.scrollHeight;
  }, [messages.length, selectedThreadId, isLoadingMessages]);

  // Real-time WebSocket subscription for live chat messages & shift/swap updates
  useEffect(() => {
    return subscribeWsEvent((envelope) => {
      if (envelope.event === "chat.message" && isChatMessageWsData(envelope.data)) {
        const incoming: ChatMessageRead = {
          id: envelope.data.id,
          thread_id: envelope.data.thread_id,
          sender_id: envelope.data.sender_id,
          sender_name: envelope.data.sender_name,
          body: envelope.data.body,
          message_kind: envelope.data.message_kind,
          created_at: envelope.data.created_at,
        };

        if (activeThreadIdRef.current === incoming.thread_id) {
          setMessages((prev) =>
            prev.some((m) => m.id === incoming.id) ? prev : [...prev, incoming]
          );
          if (incoming.sender_id !== user?.id) {
            void fetchChatMessages(incoming.thread_id)
              .then(() => {
                markChatThreadReadLocally(incoming.thread_id);
                void refreshNotifications();
              })
              .catch(() => {
                // Best-effort sync while actively reading thread
              });
          }
        }

        // Bump thread to top with updated last_message preview, or load newly created thread
        setThreads((prev) => {
          const idx = prev.findIndex((t) => t.id === incoming.thread_id);
          if (idx === -1) {
            void loadThreadsAndContext({ silent: true });
            return prev;
          }
          const updatedThread: ChatThreadRead = {
            ...prev[idx],
            last_message: incoming,
          };
          return [updatedThread, ...prev.slice(0, idx), ...prev.slice(idx + 1)];
        });
      } else if (envelope.event === "chat.read" && isChatReadWsData(envelope.data)) {
        const { thread_id, employee_id, employee_name, last_read_at } =
          envelope.data;
        setThreads((prev) =>
          prev.map((thread) => {
            if (thread.id !== thread_id) {
              return thread;
            }
            const existing = thread.read_receipts ?? [];
            const filtered = existing.filter(
              (r) => r.employee_id !== employee_id
            );
            const nextReceipt: ChatReadReceipt = {
              employee_id,
              employee_name,
              last_read_at,
            };
            return {
              ...thread,
              read_receipts: [nextReceipt, ...filtered],
            };
          })
        );
      } else if (
        envelope.event === "shift.updated" ||
        envelope.event === "swap.updated" ||
        envelope.event === "schedule.published"
      ) {
        void loadThreadsAndContext({ silent: true });
      }
    });
  }, [
    subscribeWsEvent,
    loadThreadsAndContext,
    markChatThreadReadLocally,
    refreshNotifications,
    user?.id,
  ]);

  const unreadByThreadId = useMemo(() => {
    const counts = new Map<string, number>();
    for (const notif of notifications) {
      if (
        notif.is_read ||
        (notif.category !== "DIRECT_CHAT" && notif.category !== "GROUP_CHAT")
      ) {
        continue;
      }
      const match = notif.link_path?.match(/[?&]threadId=([^&]+)/);
      if (match && match[1]) {
        counts.set(match[1], (counts.get(match[1]) ?? 0) + 1);
      }
    }
    return counts;
  }, [notifications]);

  const activeThread = useMemo(
    () => threads.find((t) => t.id === selectedThreadId) ?? null,
    [threads, selectedThreadId]
  );

  const openShiftByShiftId = useMemo(
    () => new Map(openShifts.map((item) => [item.shift.id, item])),
    [openShifts]
  );

  const filteredThreads = useMemo(() => {
    if (threadFilter === "SHIFT") {
      return threads.filter((t) => t.thread_type === "SHIFT");
    }
    if (threadFilter === "GROUP") {
      return threads.filter((t) => t.thread_type === "STORE_GROUP");
    }
    if (threadFilter === "DIRECT") {
      return threads.filter((t) => t.thread_type === "DIRECT_1_TO_1");
    }
    return threads;
  }, [threads, threadFilter]);

  const shiftThreadCount = useMemo(
    () => threads.filter((t) => t.thread_type === "SHIFT").length,
    [threads]
  );

  const directThreadCount = useMemo(
    () => threads.filter((t) => t.thread_type === "DIRECT_1_TO_1").length,
    [threads]
  );

  const activeColleaguesForDm = useMemo(() => {
    const query = colleagueSearch.trim().toLowerCase();
    return colleagues
      .filter((col) => col.is_active && (!user || col.id !== user.id))
      .filter((col) =>
        query
          ? col.full_name.toLowerCase().includes(query) ||
            roleLabelDa(col.role).toLowerCase().includes(query)
          : true
      )
      .sort((a, b) => a.full_name.localeCompare(b.full_name, "da"));
  }, [colleagues, colleagueSearch, user]);

  const activeDirectPartner = useMemo(() => {
    if (!activeThread || activeThread.thread_type !== "DIRECT_1_TO_1" || !user) {
      return null;
    }
    return activeThread.members.find((m) => m.id !== user.id) ?? null;
  }, [activeThread, user]);

  const handleOpenDirectThread = async (colleagueId: string) => {
    setIsOpeningDirect(colleagueId);
    setPageErrorDa(null);
    try {
      const opened = await openOrCreateChatThread({
        thread_type: "DIRECT_1_TO_1",
        other_employee_id: colleagueId,
      });
      setThreads((prev) => {
        const without = prev.filter((t) => t.id !== opened.id);
        return [opened, ...without];
      });
      setSelectedThreadId(opened.id);
      setThreadFilter("ALL");
      setDmPickerOpen(false);
      setColleagueSearch("");
      setMobileShowDetail(true);
      setSearchParams({ threadId: opened.id }, { replace: true });
    } catch (err) {
      setPageErrorDa(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke starte direkte samtale med kollegaen."
      );
    } finally {
      setIsOpeningDirect(null);
    }
  };

  const nowMs = Date.now();

  const activeShiftCtx = activeThread?.shift_context ?? null;
  const isShiftArchived = Boolean(
    activeShiftCtx && new Date(activeShiftCtx.ends_at).getTime() <= nowMs
  );
  const isShiftStarted = Boolean(
    activeShiftCtx && new Date(activeShiftCtx.starts_at).getTime() <= nowMs
  );
  const isShiftOpen = Boolean(
    activeShiftCtx && activeShiftCtx.open_status !== "NONE"
  );

  const activeOpenShiftInfo = activeShiftCtx
    ? openShiftByShiftId.get(activeShiftCtx.shift_id) ?? null
    : null;

  const hasOwnPendingClaim = useMemo(() => {
    if (!activeShiftCtx || !user) {
      return false;
    }
    return swapRequests.some(
      (req) =>
        req.source_shift_id === activeShiftCtx.shift_id &&
        req.requester_id === user.id &&
        (req.status === "AFVENTER_CHEF" || req.status === "AFVENTER_KOLLEGA")
    );
  }, [activeShiftCtx, swapRequests, user]);

  const handleSelectThread = (threadId: string) => {
    setSelectedThreadId(threadId);
    setMobileShowDetail(true);
    setTakeoverErrorDa(null);
    setSearchParams({ threadId }, { replace: true });
  };

  const handleSendMessage = async (event: FormEvent) => {
    event.preventDefault();
    if (!activeThread || isShiftArchived) {
      return;
    }
    const trimmed = draftBody.trim();
    if (!trimmed) {
      return;
    }
    setIsSending(true);
    setThreadErrorDa(null);
    try {
      const created = await sendChatMessage(activeThread.id, { body: trimmed });
      setDraftBody("");
      setMessages((prev) =>
        prev.some((m) => m.id === created.id) ? prev : [...prev, created]
      );
      setThreads((prev) => {
        const idx = prev.findIndex((t) => t.id === activeThread.id);
        if (idx === -1) {
          return prev;
        }
        const updatedThread: ChatThreadRead = {
          ...prev[idx],
          last_message: created,
        };
        return [updatedThread, ...prev.slice(0, idx), ...prev.slice(idx + 1)];
      });
    } catch (err) {
      // Preserve unsaved draft on 503/network/409 errors per Constitution Principle V
      setThreadErrorDa(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke sende beskeden. Din tekst er bevaret – prøv igen."
      );
    } finally {
      setIsSending(false);
    }
  };

  const handleTakeover = async () => {
    if (!activeThread || !activeShiftCtx) {
      return;
    }
    setIsTakingOver(true);
    setTakeoverErrorDa(null);
    try {
      await takeoverShiftFromChat(activeThread.id);
      pushToast({
        titleDa: "Anmodning om overtagelse sendt",
        bodyDa:
          "Vagtbyttet er forhåndsvalideret og afventer nu butikschefens godkendelse. Vagtplanen ændres først ved godkendelse.",
        linkPath: "/vagtbytte",
        variant: "success",
      });
      await Promise.all([
        loadMessages(activeThread.id, { silent: true }),
        loadThreadsAndContext({ silent: true }),
      ]);
    } catch (err) {
      if (err instanceof ApiError) {
        const msg =
          err.warnings.length > 0
            ? err.warnings.map((w) => w.message_da).join(" ")
            : err.detail;
        setTakeoverErrorDa(msg);
      } else {
        setTakeoverErrorDa(
          "Kunne ikke sende anmodning om overtagelse. Prøv igen om et øjeblik."
        );
      }
    } finally {
      setIsTakingOver(false);
    }
  };

  const getThreadDisplayTitle = (thread: ChatThreadRead): string => {
    if (thread.thread_type === "SHIFT" && thread.shift_context) {
      return `${thread.shift_context.shift_type_name_da} · ${formatShortDateDa(thread.shift_context.local_date)}`;
    }
    if (thread.thread_type === "DIRECT_1_TO_1" && user) {
      const other = thread.members.find((m) => m.id !== user.id);
      if (other) {
        return other.full_name;
      }
    }
    return thread.title || "Chattråd";
  };

  return (
    <div className="space-y-4">
      {/* Top Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <div
            role="tablist"
            aria-label="Filtrér chattråde"
            className="inline-flex rounded-xl border border-stone-200 bg-white p-1 shadow-sm"
          >
            <button
              type="button"
              role="tab"
              aria-selected={threadFilter === "ALL"}
              onClick={() => setThreadFilter("ALL")}
              className={[
                "min-h-[40px] rounded-lg px-2.5 py-1.5 text-xs font-semibold transition sm:px-3 sm:text-sm",
                threadFilter === "ALL"
                  ? "bg-brand-800 text-white shadow-sm"
                  : "text-stone-600 hover:bg-stone-100 hover:text-stone-900",
              ].join(" ")}
            >
              Alle ({threads.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={threadFilter === "GROUP"}
              onClick={() => setThreadFilter("GROUP")}
              className={[
                "min-h-[40px] rounded-lg px-2.5 py-1.5 text-xs font-semibold transition sm:px-3 sm:text-sm",
                threadFilter === "GROUP"
                  ? "bg-brand-800 text-white shadow-sm"
                  : "text-stone-600 hover:bg-stone-100 hover:text-stone-900",
              ].join(" ")}
            >
              Butikschat
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={threadFilter === "DIRECT"}
              onClick={() => setThreadFilter("DIRECT")}
              className={[
                "min-h-[40px] rounded-lg px-2.5 py-1.5 text-xs font-semibold transition sm:px-3 sm:text-sm",
                threadFilter === "DIRECT"
                  ? "bg-brand-800 text-white shadow-sm"
                  : "text-stone-600 hover:bg-stone-100 hover:text-stone-900",
              ].join(" ")}
            >
              Direkte ({directThreadCount})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={threadFilter === "SHIFT"}
              onClick={() => setThreadFilter("SHIFT")}
              className={[
                "min-h-[40px] rounded-lg px-2.5 py-1.5 text-xs font-semibold transition sm:px-3 sm:text-sm",
                threadFilter === "SHIFT"
                  ? "bg-brand-800 text-white shadow-sm"
                  : "text-stone-600 hover:bg-stone-100 hover:text-stone-900",
              ].join(" ")}
            >
              Vagtchat ({shiftThreadCount})
            </button>
          </div>

          <button
            type="button"
            onClick={() => setDmPickerOpen((prev) => !prev)}
            aria-expanded={dmPickerOpen}
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl bg-brand-800 px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-brand-900 sm:text-sm"
          >
            <MessageSquarePlus className="h-4 w-4" aria-hidden={true} />
            Ny direkte besked
          </button>
        </div>

        <div className="flex items-center gap-2">
          <span
            className={[
              "inline-flex min-h-[36px] items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold",
              wsStatus === "connected"
                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                : "border-stone-200 bg-white text-stone-600",
            ].join(" ")}
          >
            <Radio
              className={`h-3.5 w-3.5 ${wsStatus === "connected" ? "text-emerald-600" : "text-stone-400"}`}
              aria-hidden={true}
            />
            {wsStatus === "connected" ? "Live chat" : "Forbinder…"}
          </span>

          <button
            type="button"
            onClick={() => {
              void loadThreadsAndContext({ silent: true });
              if (selectedThreadId) {
                void loadMessages(selectedThreadId, { silent: true });
              }
            }}
            disabled={isRefreshing}
            aria-label="Opdatér chattråde"
            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-1.5 rounded-xl border border-stone-200 bg-white px-3 py-2 text-sm font-medium text-stone-700 shadow-sm transition hover:bg-stone-50 disabled:opacity-60"
          >
            <RefreshCw
              className={`h-4 w-4 ${isRefreshing ? "animate-spin" : ""}`}
              aria-hidden={true}
            />
            <span className="hidden sm:inline">Opdatér</span>
          </button>
        </div>
      </div>

      {/* 1-to-1 Colleague Picker (GDPR-safe: names & roles only, zero phone numbers, US-16) */}
      {dmPickerOpen && (
        <section
          aria-label="Start ny direkte besked"
          className="rounded-2xl border border-brand-200 bg-white p-4 shadow-sm"
        >
          <div className="flex items-start justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-stone-900">
                Vælg kollega eller butikschef
              </h2>
              <p className="mt-0.5 text-xs text-stone-600">
                Start en lukket 1-til-1-samtale internt i BodyShift – uden
                deling af private telefonnumre.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setDmPickerOpen(false)}
              aria-label="Luk kollegavælger"
              className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100 hover:text-stone-800"
            >
              <X className="h-4 w-4" aria-hidden={true} />
            </button>
          </div>

          <div className="relative mt-3">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-stone-400"
              aria-hidden={true}
            />
            <input
              type="search"
              value={colleagueSearch}
              onChange={(e) => setColleagueSearch(e.target.value)}
              placeholder="Søg efter kollega eller rolle…"
              aria-label="Søg efter kollega"
              className="min-h-[44px] w-full rounded-xl border border-stone-300 bg-stone-50 pl-9 pr-3 text-sm text-stone-900 placeholder:text-stone-400 focus:border-brand-700 focus:bg-white focus:outline-none"
            />
          </div>

          {activeColleaguesForDm.length === 0 ? (
            <p className="mt-3 rounded-xl border border-dashed border-stone-200 p-4 text-center text-xs text-stone-500">
              Ingen aktive kolleger matchede din søgning.
            </p>
          ) : (
            <ul className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {activeColleaguesForDm.map((col) => (
                <li key={col.id}>
                  <button
                    type="button"
                    disabled={isOpeningDirect === col.id}
                    onClick={() => void handleOpenDirectThread(col.id)}
                    className="flex min-h-[56px] w-full items-center justify-between gap-2 rounded-xl border border-stone-200 bg-stone-50/60 px-3 py-2.5 text-left transition hover:border-brand-400 hover:bg-brand-50/50 disabled:opacity-60"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-stone-900">
                        {col.full_name}
                      </p>
                      <p className="truncate text-xs text-stone-600">
                        {roleLabelDa(col.role)}
                      </p>
                    </div>
                    <span className="shrink-0 rounded-lg bg-brand-100 px-2.5 py-1 text-xs font-semibold text-brand-900">
                      {isOpeningDirect === col.id ? "Åbner…" : "Skriv"}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {/* Global Page Error Banner */}
      {pageErrorDa && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-900"
        >
          <AlertTriangle
            className="mt-0.5 h-4 w-4 shrink-0 text-red-700"
            aria-hidden={true}
          />
          <p className="text-xs sm:text-sm">{pageErrorDa}</p>
        </div>
      )}

      {/* Split Master-Detail Chat Workspace */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Thread List Sidebar */}
        <aside
          aria-label="Chattråde"
          className={[
            "rounded-2xl border border-stone-200 bg-white p-3 shadow-sm lg:col-span-4",
            mobileShowDetail ? "hidden lg:block" : "block",
          ].join(" ")}
        >
          <div className="mb-2 flex items-center justify-between px-1">
            <h2 className="text-xs font-semibold uppercase tracking-wide text-stone-500">
              Samtaler &amp; vagttråde
            </h2>
            <Link
              to="/vagtbytte"
              className="text-xs font-semibold text-brand-800 hover:underline"
            >
              Ledige vagter
            </Link>
          </div>

          {isLoadingThreads ? (
            <div className="space-y-2" aria-busy="true">
              {[1, 2, 3].map((idx) => (
                <div
                  key={idx}
                  className="h-16 animate-pulse rounded-xl bg-stone-100"
                />
              ))}
            </div>
          ) : filteredThreads.length === 0 ? (
            <div className="rounded-xl border border-dashed border-stone-300 p-5 text-center">
              <MessageSquare
                className="mx-auto h-7 w-7 text-stone-400"
                aria-hidden={true}
              />
              <p className="mt-2 text-sm font-semibold text-stone-800">
                Ingen vagtchat-tråde endnu
              </p>
              <p className="mt-1 text-xs text-stone-600">
                Åbn en vagtchat direkte fra{" "}
                <Link
                  to="/min-vagtplan"
                  className="font-semibold text-brand-800 underline"
                >
                  Min vagtplan
                </Link>{" "}
                eller{" "}
                <Link
                  to="/vagtbytte"
                  className="font-semibold text-brand-800 underline"
                >
                  Ledige vagter
                </Link>
                .
              </p>
            </div>
          ) : (
            <ul className="space-y-1.5">
              {filteredThreads.map((thread) => {
                const isSelected = thread.id === selectedThreadId;
                const ctx = thread.shift_context;
                const isArchived = Boolean(
                  ctx && new Date(ctx.ends_at).getTime() <= nowMs
                );
                const threadUnreadCount = isSelected
                  ? 0
                  : (unreadByThreadId.get(thread.id) ?? 0);

                return (
                  <li key={thread.id}>
                    <button
                      type="button"
                      onClick={() => handleSelectThread(thread.id)}
                      className={[
                        "flex min-h-[56px] w-full flex-col gap-1 rounded-xl border p-3 text-left transition",
                        isSelected
                          ? "border-brand-700 bg-brand-50/70 ring-1 ring-brand-700/30"
                          : threadUnreadCount > 0
                            ? "border-red-200 bg-red-50/30 hover:bg-red-50/60"
                            : "border-stone-200 bg-white hover:bg-stone-50",
                      ].join(" ")}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span
                          className={[
                            "inline-flex min-w-0 items-center gap-1.5 text-sm text-stone-900",
                            threadUnreadCount > 0 ? "font-bold" : "font-semibold",
                          ].join(" ")}
                        >
                          {thread.thread_type === "SHIFT" ? (
                            <Calendar
                              className="h-4 w-4 shrink-0 text-brand-700"
                              aria-hidden={true}
                            />
                          ) : thread.thread_type === "STORE_GROUP" ? (
                            <Users
                              className="h-4 w-4 shrink-0 text-brand-700"
                              aria-hidden={true}
                            />
                          ) : (
                            <User
                              className="h-4 w-4 shrink-0 text-stone-600"
                              aria-hidden={true}
                            />
                          )}
                          <span className="truncate">
                            {getThreadDisplayTitle(thread)}
                          </span>
                        </span>

                        <div className="flex shrink-0 items-center gap-1.5">
                          {threadUnreadCount > 0 && (
                            <span
                              aria-label={`${threadUnreadCount} ulæste beskeder`}
                              className="inline-flex min-h-[20px] min-w-[20px] items-center justify-center rounded-full bg-red-600 px-1.5 text-[11px] font-bold leading-none text-white tabular-nums"
                            >
                              {threadUnreadCount > 99 ? "99+" : threadUnreadCount}
                            </span>
                          )}
                          {thread.thread_type === "SHIFT" && isArchived && (
                            <span className="inline-flex shrink-0 items-center gap-0.5 rounded-full bg-stone-200 px-2 py-0.5 text-[10px] font-semibold text-stone-700">
                              <Archive className="h-2.5 w-2.5" aria-hidden={true} />
                              Arkiv
                            </span>
                          )}
                        </div>
                      </div>

                      {ctx ? (
                        <div className="space-y-1">
                          <div className="flex flex-wrap items-center gap-1.5 text-xs text-stone-600">
                            <span
                              style={
                                {
                                  backgroundColor: `${ctx.color_hex}1A`,
                                  color: ctx.color_hex,
                                  "--shift-color": ctx.color_hex,
                                } as CSSProperties
                              }
                              className="shift-type-badge rounded-full px-2 py-0.5 text-[10px] font-semibold"
                            >
                              {ctx.shift_type_name_da}
                            </span>
                            <span>
                              {formatShiftTimeDa(ctx.starts_at)}–
                              {formatShiftTimeDa(ctx.ends_at)}
                            </span>
                            {ctx.open_status === "LEDIG_GRUNDET_SYGDOM" ? (
                              <span className="rounded-full bg-red-100 px-2 py-0.5 text-[10px] font-semibold text-red-900">
                                Ledig grundet Sygdom
                              </span>
                            ) : ctx.open_status === "LEDIG_VAGT" ? (
                              <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-900">
                                Ledig vagt
                              </span>
                            ) : null}
                          </div>
                          {thread.last_message && (
                            <p
                              className={[
                                "truncate text-xs",
                                threadUnreadCount > 0
                                  ? "font-medium text-stone-800"
                                  : "text-stone-500",
                              ].join(" ")}
                            >
                              {formatLastMessagePreview(
                                thread.last_message,
                                user?.id
                              )}
                            </p>
                          )}
                        </div>
                      ) : (
                        <p
                          className={[
                            "truncate text-xs",
                            thread.last_message && threadUnreadCount > 0
                              ? "font-medium text-stone-800"
                              : "text-stone-500",
                          ].join(" ")}
                        >
                          {thread.last_message
                            ? formatLastMessagePreview(
                                thread.last_message,
                                user?.id
                              )
                            : thread.thread_type === "STORE_GROUP"
                              ? "Fælles butikschat"
                              : "Direkte besked"}
                        </p>
                      )}
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </aside>

        {/* Active Conversation Panel */}
        <section
          aria-label="Aktiv chattråd"
          className={[
            "flex h-[min(680px,calc(100vh-14rem))] min-h-[460px] flex-col overflow-hidden rounded-2xl border border-stone-200 bg-white shadow-sm lg:col-span-8",
            mobileShowDetail ? "flex" : "hidden lg:flex",
          ].join(" ")}
        >
          {!activeThread ? (
            <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
              <MessageSquare
                className="h-10 w-10 text-stone-300"
                aria-hidden={true}
              />
              <h2 className="mt-3 text-base font-semibold text-stone-900">
                Vælg en chattråd
              </h2>
              <p className="mt-1 max-w-sm text-sm text-stone-600">
                Vælg en vagtchat til venstre, eller klik på{" "}
                <strong>Vagtchat</strong> direkte på en vagt i{" "}
                <Link
                  to="/min-vagtplan"
                  className="font-semibold text-brand-800 underline"
                >
                  Min vagtplan
                </Link>{" "}
                eller{" "}
                <Link
                  to="/vagtbytte"
                  className="font-semibold text-brand-800 underline"
                >
                  Ledige vagter
                </Link>
                .
              </p>
            </div>
          ) : (
            <>
              {/* Pinned Thread Header */}
              <header className="border-b border-stone-200 bg-stone-50/90 p-4">
                <div className="flex items-start gap-2.5">
                  <button
                    type="button"
                    onClick={() => setMobileShowDetail(false)}
                    aria-label="Tilbage til chattråde"
                    className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-stone-200 bg-white text-stone-700 hover:bg-stone-100 lg:hidden"
                  >
                    <ArrowLeft className="h-4 w-4" aria-hidden={true} />
                  </button>

                  <div className="min-w-0 flex-1">
                    {activeShiftCtx ? (
                      <>
                        {/* Contextual Shift Header (Date, Time, Shift Type, Open Status) */}
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            style={
                              {
                                backgroundColor: `${activeShiftCtx.color_hex}1A`,
                                color: activeShiftCtx.color_hex,
                                "--shift-color": activeShiftCtx.color_hex,
                              } as CSSProperties
                            }
                            className="shift-type-badge inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold"
                          >
                            <Calendar className="h-3.5 w-3.5" aria-hidden={true} />
                            {activeShiftCtx.shift_type_name_da}
                          </span>

                          {activeShiftCtx.open_status ===
                          "LEDIG_GRUNDET_SYGDOM" ? (
                            <span className="inline-flex items-center gap-1 rounded-full border border-red-300 bg-red-100 px-2.5 py-0.5 text-xs font-semibold text-red-900">
                              <AlertTriangle
                                className="h-3.5 w-3.5"
                                aria-hidden={true}
                              />
                              Ledig grundet Sygdom
                            </span>
                          ) : activeShiftCtx.open_status === "LEDIG_VAGT" ? (
                            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-300 bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-900">
                              <Megaphone
                                className="h-3.5 w-3.5"
                                aria-hidden={true}
                              />
                              Ledig vagt
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 rounded-full border border-stone-200 bg-white px-2.5 py-0.5 text-xs font-medium text-stone-700">
                              Tildelt vagt
                            </span>
                          )}

                          {isShiftArchived && (
                            <span className="inline-flex items-center gap-1 rounded-full border border-stone-300 bg-stone-200 px-2.5 py-0.5 text-xs font-semibold text-stone-800">
                              <Archive className="h-3.5 w-3.5" aria-hidden={true} />
                              Skrivebeskyttet arkiv
                            </span>
                          )}
                        </div>

                        <h2 className="mt-1.5 text-sm font-bold text-stone-950 sm:text-base">
                          {formatLongDateDa(activeShiftCtx.local_date)}
                        </h2>
                        <p className="mt-0.5 inline-flex items-center gap-1.5 text-xs font-semibold text-stone-700">
                          <Clock
                            className="h-3.5 w-3.5 text-brand-700"
                            aria-hidden={true}
                          />
                          {formatShiftTimeDa(activeShiftCtx.starts_at)}–
                          {formatShiftTimeDa(activeShiftCtx.ends_at)} (dansk tid)
                        </p>
                      </>
                    ) : (
                      <>
                        <div className="flex flex-wrap items-center gap-2">
                          <h2 className="text-base font-bold text-stone-950">
                            {getThreadDisplayTitle(activeThread)}
                          </h2>
                          {activeThread.thread_type === "STORE_GROUP" ? (
                            <span className="inline-flex items-center gap-1 rounded-full bg-brand-100 px-2.5 py-0.5 text-xs font-semibold text-brand-900">
                              <Users className="h-3.5 w-3.5" aria-hidden={true} />
                              Fælles gruppechat
                            </span>
                          ) : activeDirectPartner ? (
                            <span className="inline-flex items-center gap-1 rounded-full bg-stone-200 px-2.5 py-0.5 text-xs font-semibold text-stone-800">
                              <User className="h-3.5 w-3.5" aria-hidden={true} />
                              {roleLabelDa(activeDirectPartner.role)}
                            </span>
                          ) : null}
                        </div>
                        <p className="mt-0.5 text-xs text-stone-600">
                          {activeThread.thread_type === "STORE_GROUP"
                            ? "Intern butiksgruppechat – ingen private telefonnumre"
                            : "Direkte 1-til-1-samtale internt i BodyShift – kun synlig for jer to"}
                        </p>
                        {activeDirectPartner &&
                          activeDirectPartner.competencies.length > 0 && (
                            <div className="mt-1.5 flex flex-wrap gap-1">
                              {activeDirectPartner.competencies.map((comp) => (
                                <span
                                  key={comp}
                                  className="rounded-full bg-white px-2 py-0.5 text-[11px] font-medium text-stone-700 ring-1 ring-stone-200"
                                >
                                  {competencyLabelDa(comp)}
                                </span>
                              ))}
                            </div>
                          )}
                      </>
                    )}
                  </div>
                </div>

                {/* Direct "Overtag" CTA Banner inside Open-Shift Contextual Chat (FR-024) */}
                {activeShiftCtx && isShiftOpen && !isShiftArchived && (
                  <div className="mt-3 rounded-xl border border-brand-200 bg-white p-3 shadow-sm">
                    {hasOwnPendingClaim ? (
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="inline-flex items-center gap-1.5 text-xs font-semibold text-sky-900">
                          <Clock className="h-4 w-4 shrink-0" aria-hidden={true} />
                          Din anmodning om overtagelse afventer butikschefens
                          godkendelse.
                        </p>
                        <Link
                          to="/vagtbytte"
                          className="inline-flex min-h-[40px] items-center justify-center rounded-lg border border-sky-300 bg-sky-50 px-3 py-1.5 text-xs font-semibold text-sky-950 hover:bg-sky-100"
                        >
                          Se status
                        </Link>
                      </div>
                    ) : isShiftStarted ? (
                      <p className="text-xs font-medium text-stone-600">
                        Vagten er allerede startet og kan ikke længere overtages
                        direkte fra chatten.
                      </p>
                    ) : activeOpenShiftInfo === null ? (
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-xs text-stone-600">
                          Tjekker arbejdstids- og kompetenceregler for vagten…
                        </p>
                        <button
                          type="button"
                          disabled
                          className="inline-flex min-h-[44px] cursor-not-allowed items-center justify-center gap-1.5 rounded-xl bg-stone-200 px-4 py-2 text-sm font-semibold text-stone-500"
                        >
                          <Hand className="h-4 w-4" aria-hidden={true} />
                          Overtag
                        </button>
                      </div>
                    ) : activeOpenShiftInfo.is_eligible ? (
                      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                        <div className="min-w-0">
                          <p className="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-800">
                            <ShieldCheck
                              className="h-4 w-4 shrink-0"
                              aria-hidden={true}
                            />
                            Forhåndsvalideret: Du opfylder alle regler for denne
                            vagt
                          </p>
                          <p className="mt-0.5 text-[11px] text-stone-600">
                            Klik <strong>Overtag</strong> for at sende
                            overtagelsen til butikschefens godkendelse.
                          </p>
                        </div>
                        <button
                          type="button"
                          disabled={isTakingOver}
                          onClick={() => void handleTakeover()}
                          className="inline-flex min-h-[44px] shrink-0 items-center justify-center gap-1.5 rounded-xl bg-brand-800 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-900 disabled:opacity-60"
                        >
                          <Hand className="h-4 w-4" aria-hidden={true} />
                          {isTakingOver ? "Sender overtagelse…" : "Overtag"}
                        </button>
                      </div>
                    ) : (
                      <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                        <div className="min-w-0 space-y-1 text-xs">
                          <p className="inline-flex items-center gap-1.5 font-semibold text-amber-900">
                            <AlertCircle
                              className="h-4 w-4 shrink-0"
                              aria-hidden={true}
                            />
                            Du kan ikke overtage denne vagt:
                          </p>
                          <ul className="list-disc space-y-0.5 pl-5 text-stone-700">
                            {activeOpenShiftInfo.ineligible_reasons_da.map(
                              (reason, idx) => (
                                <li key={idx}>{reason}</li>
                              )
                            )}
                          </ul>
                        </div>
                        <button
                          type="button"
                          disabled
                          aria-disabled="true"
                          title={activeOpenShiftInfo.ineligible_reasons_da.join(
                            " "
                          )}
                          className="inline-flex min-h-[44px] shrink-0 cursor-not-allowed items-center justify-center gap-1.5 rounded-xl border border-stone-200 bg-stone-100 px-4 py-2 text-sm font-semibold text-stone-400"
                        >
                          <Hand className="h-4 w-4" aria-hidden={true} />
                          Overtag
                        </button>
                      </div>
                    )}

                    {takeoverErrorDa && (
                      <div
                        role="alert"
                        className="mt-2 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-900"
                      >
                        <AlertTriangle
                          className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-700"
                          aria-hidden={true}
                        />
                        <span>{takeoverErrorDa}</span>
                      </div>
                    )}
                  </div>
                )}
              </header>

              {/* Thread Error Banner */}
              {threadErrorDa && (
                <div
                  role="alert"
                  className="mx-4 mt-3 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2.5 text-xs text-red-900"
                >
                  <AlertTriangle
                    className="mt-0.5 h-4 w-4 shrink-0 text-red-700"
                    aria-hidden={true}
                  />
                  <span>{threadErrorDa}</span>
                </div>
              )}

              {/* Live Messages Feed */}
              <div
                ref={messagesContainerRef}
                aria-live="polite"
                className="flex-1 space-y-3 overflow-y-auto bg-stone-50/40 p-4"
              >
                {isLoadingMessages ? (
                  <div className="space-y-2.5" aria-busy="true">
                    {[1, 2, 3].map((idx) => (
                      <div
                        key={idx}
                        className="h-14 w-3/4 animate-pulse rounded-2xl bg-stone-200/70"
                      />
                    ))}
                  </div>
                ) : messages.length === 0 ? (
                  <div className="py-10 text-center">
                    <MessageSquare
                      className="mx-auto h-8 w-8 text-stone-300"
                      aria-hidden={true}
                    />
                    <p className="mt-2 text-sm font-medium text-stone-700">
                      Ingen beskeder i denne tråd endnu
                    </p>
                    <p className="mt-0.5 text-xs text-stone-500">
                      {isShiftArchived
                        ? "Vagten er afsluttet og arkiveret uden beskeder."
                        : "Skriv en besked nedenfor – vagtens dato, tid og vagttype vises automatisk øverst."}
                    </p>
                  </div>
                ) : (
                  messages.map((msg) => {
                    const isMine = user ? msg.sender_id === user.id : false;

                    if (msg.message_kind === "SYSTEM_EVENT") {
                      return (
                        <div key={msg.id} className="flex justify-center">
                          <div className="rounded-full border border-stone-200 bg-stone-100 px-3 py-1 text-xs text-stone-700">
                            {msg.body}
                          </div>
                        </div>
                      );
                    }

                    if (msg.message_kind === "SHIFT_TAKEOVER_REQUEST") {
                      return (
                        <div
                          key={msg.id}
                          className="rounded-2xl border border-brand-200 bg-brand-50/80 p-3.5 shadow-sm"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="inline-flex items-center gap-1.5 text-xs font-bold text-brand-900">
                              <CheckCircle2
                                className="h-4 w-4 text-brand-700"
                                aria-hidden={true}
                              />
                              Anmodning om vagtovertagelse · {msg.sender_name}
                            </span>
                            <span className="text-[11px] text-stone-500">
                              {formatMessageTimeDa(msg.created_at)}
                            </span>
                          </div>
                          <p className="mt-1.5 text-sm text-stone-800">
                            {msg.body}
                          </p>
                        </div>
                      );
                    }

                    const msgTimeMs = new Date(msg.created_at).getTime();
                    const readersForMsg =
                      isMine && activeThread
                        ? (activeThread.read_receipts ?? []).filter(
                            (r) =>
                              r.employee_id !== user?.id &&
                              new Date(r.last_read_at).getTime() >= msgTimeMs
                          )
                        : [];

                    return (
                      <div
                        key={msg.id}
                        className={[
                          "flex flex-col",
                          isMine ? "items-end" : "items-start",
                        ].join(" ")}
                      >
                        <div className="mb-1 flex items-center gap-2 px-1 text-[11px] text-stone-500">
                          <span className="font-semibold text-stone-700">
                            {isMine ? "Dig" : msg.sender_name}
                          </span>
                          <span>{formatMessageTimeDa(msg.created_at)}</span>
                        </div>
                        <div
                          className={[
                            "max-w-[85%] whitespace-pre-wrap break-words rounded-2xl px-3.5 py-2.5 text-sm shadow-sm sm:max-w-[75%]",
                            isMine
                              ? "rounded-tr-sm bg-brand-800 text-white"
                              : "rounded-tl-sm border border-stone-200 bg-white text-stone-900",
                          ].join(" ")}
                        >
                          {msg.body}
                        </div>
                        {isMine && (
                          <div
                            title={
                              readersForMsg.length > 0
                                ? `Læst af ${readersForMsg
                                    .map((r) => r.employee_name)
                                    .join(", ")}`
                                : "Leveret til chatten"
                            }
                            className="mt-1 inline-flex items-center gap-1 px-1 text-[11px] font-medium text-stone-500"
                          >
                            {readersForMsg.length > 0 ? (
                              <>
                                <CheckCheck
                                  className="h-3.5 w-3.5 text-brand-700"
                                  aria-hidden={true}
                                />
                                <span className="text-brand-800">
                                  {activeThread?.thread_type === "DIRECT_1_TO_1"
                                    ? "Læst"
                                    : readersForMsg.length === 1
                                      ? `Læst af ${readersForMsg[0].employee_name.split(/\s+/)[0]}`
                                      : `Læst af ${readersForMsg.length}`}
                                </span>
                              </>
                            ) : (
                              <>
                                <Check
                                  className="h-3.5 w-3.5 text-stone-400"
                                  aria-hidden={true}
                                />
                                <span>Leveret</span>
                              </>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
              </div>

              {/* Composer or Read-Only Archive Lock */}
              {isShiftArchived ? (
                <div className="border-t border-stone-200 bg-stone-100 px-4 py-3 text-center text-xs font-medium text-stone-700">
                  <span className="inline-flex items-center gap-1.5">
                    <Archive className="h-4 w-4 shrink-0" aria-hidden={true} />
                    Vagten er afsluttet. Denne vagtchat er nu et skrivebeskyttet
                    arkiv.
                  </span>
                </div>
              ) : (
                <form
                  onSubmit={(e) => void handleSendMessage(e)}
                  className="border-t border-stone-200 bg-white p-3"
                >
                  <div className="flex items-end gap-2">
                    <label className="min-w-0 flex-1">
                      <span className="sr-only">Skriv en besked i chattråden</span>
                      <textarea
                        rows={1}
                        maxLength={2000}
                        enterKeyHint="send"
                        value={draftBody}
                        onChange={(e) => setDraftBody(e.target.value)}
                        onKeyDown={(e) => {
                          if (
                            e.key === "Enter" &&
                            !e.shiftKey &&
                            !e.nativeEvent.isComposing
                          ) {
                            e.preventDefault();
                            if (draftBody.trim() && !isSending) {
                              void handleSendMessage(e);
                            }
                          }
                        }}
                        disabled={isSending}
                        placeholder="Skriv en besked…"
                        className="min-h-[44px] max-h-32 w-full resize-none rounded-xl border border-stone-300 bg-stone-50 px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-500 focus:border-brand-700 focus:bg-white focus:outline-none"
                      />
                    </label>
                    <button
                      type="submit"
                      disabled={isSending || !draftBody.trim()}
                      aria-label="Send besked"
                      className="btn-tactile inline-flex min-h-[44px] shrink-0 items-center justify-center gap-1.5 rounded-xl bg-brand-800 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-900 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <Send className="h-4 w-4" aria-hidden={true} />
                      <span className="hidden sm:inline">
                        {isSending ? "Sender…" : "Send"}
                      </span>
                    </button>
                  </div>
                  <p className="mt-1 hidden text-[11px] text-stone-500 sm:block">
                    Tryk Enter for at sende · Shift+Enter for linjeskift
                  </p>
                </form>
              )}
            </>
          )}
        </section>
      </div>
    </div>
  );
}
