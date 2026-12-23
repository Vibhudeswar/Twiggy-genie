"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Flame,
  RotateCcw,
  Send,
  ShieldCheck,
  Sparkles,
  Square,
  Store,
  Utensils,
  Wrench,
} from "lucide-react";
import { api, ApiError, streamAgentChat } from "@/lib/api";
import { formatEta, formatRetryAfter } from "@/lib/formatters";
import { TrustBadgePanel } from "@/components/TrustBadgePanel";
import type { Cart, ChatTurn, Order, OrderPreview, ToolTrace, UserProfile } from "@/lib/types";

interface GenieChatPanelProps {
  userId?: string;
  token: string;
  profile: UserProfile;
  cart: Cart | null;
  pendingPreview: OrderPreview | null;
  onCartUpdated: (cart: Cart) => void;
  onPreviewUpdated: (preview: OrderPreview | null) => void;
  onOrderPlaced: (order: Order) => void;
  onBrowseMenus?: () => void;
}

function makeTurnId(prefix: string): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `${prefix}-${crypto.randomUUID()}`;
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

const SESSION_KEY_PREFIX = "twiggy_genie_session_";

const NON_RETRYABLE_ERROR_CODES = new Set([
  "QUOTA_EXHAUSTED",
  "QUOTA_CONFIG_ERROR",
  "LLM_AUTH_ERROR",
  "GEMINI_API_KEY_MISSING",
]);

const STARTER_CARDS = [
  {
    icon: Flame,
    title: "Spicy under ₹300",
    prompt: "Order something spicy under ₹300 that arrives in 30 minutes",
  },
  {
    icon: Utensils,
    title: "Top-rated nearby",
    prompt: "Show me safe high-rated restaurants nearby",
  },
  {
    icon: ShieldCheck,
    title: "Switch to Jain",
    prompt: "Actually, make it Jain",
  },
  {
    icon: Clock,
    title: "Modify cart quantity",
    prompt: "Make it two",
  },
];

/** XSS-safe inline formatter rendering **bold** and `code` with React nodes (no dangerouslySetInnerHTML). */
function renderSafeFormattedText(text: string): React.ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={idx} className="font-semibold text-stone-950">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code
          key={idx}
          className="rounded-md bg-stone-200/70 px-1.5 py-0.5 font-mono text-[11.5px] text-stone-800"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

function TypingDots() {
  return (
    <span className="inline-flex items-center gap-1" aria-hidden="true">
      <span className="h-1.5 w-1.5 rounded-full bg-orange-600 genie-typing-dot" />
      <span className="h-1.5 w-1.5 rounded-full bg-orange-600 genie-typing-dot" />
      <span className="h-1.5 w-1.5 rounded-full bg-orange-600 genie-typing-dot" />
    </span>
  );
}

export function GenieChatPanel({
  userId,
  token,
  profile,
  cart,
  pendingPreview,
  onCartUpdated,
  onPreviewUpdated,
  onOrderPlaced,
  onBrowseMenus,
}: GenieChatPanelProps) {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [liveStatus, setLiveStatus] = useState<string | null>(null);
  const [liveTraces, setLiveTraces] = useState<ToolTrace[]>([]);
  const [expandedTraces, setExpandedTraces] = useState<Record<string, boolean>>({});
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [hvChatChecked, setHvChatChecked] = useState<Record<string, boolean>>({});
  const [errorTurns, setErrorTurns] = useState<
    Record<
      string,
      { code: string; retryMessage: string; retryable: boolean; retryAfterText?: string | null }
    >
  >({});
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const streamAbortRef = useRef<AbortController | null>(null);
  const storageKey = userId ? `${SESSION_KEY_PREFIX}${userId}` : null;

  // Restore last conversation session for this user on mount
  useEffect(() => {
    if (!storageKey) return;
    let cancelled = false;
    const savedSid = sessionStorage.getItem(storageKey);
    if (!savedSid) return;
    api
      .getSession(token, savedSid)
      .then((sess) => {
        if (cancelled || !sess) return;
        setSessionId(sess.id);
        setTurns(
          (sess.messages || []).map((m) => ({
            id: m.id,
            role: m.role,
            content: m.content,
            tool_traces: m.tool_traces || [],
            token_usage:
              m.token_usage && typeof m.token_usage.total_tokens === "number"
                ? {
                    input_tokens: m.token_usage.input_tokens ?? 0,
                    output_tokens: m.token_usage.output_tokens ?? 0,
                    total_tokens: m.token_usage.total_tokens ?? 0,
                    estimated_cost_usd: m.token_usage.estimated_cost_usd ?? 0,
                  }
                : undefined,
          }))
        );
      })
      .catch(() => {
        sessionStorage.removeItem(storageKey);
      });
    return () => {
      cancelled = true;
    };
  }, [storageKey, token]);

  useEffect(() => {
    if (storageKey && sessionId) {
      sessionStorage.setItem(storageKey, sessionId);
    }
  }, [storageKey, sessionId]);

  useEffect(() => {
    return () => {
      streamAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns.length, streaming]);

  const startNewChat = () => {
    streamAbortRef.current?.abort();
    setSessionId(null);
    setTurns([]);
    setErrorTurns({});
    setLiveTraces([]);
    if (storageKey) sessionStorage.removeItem(storageKey);
  };

  const stopStreaming = () => {
    streamAbortRef.current?.abort();
  };

  const sendMessage = async (textToSend?: string) => {
    const msg = (textToSend ?? input).trim();
    if (!msg || streaming) return;
    if (!textToSend) setInput("");

    const userTurn: ChatTurn = {
      id: makeTurnId("u"),
      role: "user",
      content: msg,
    };
    const assistantId = makeTurnId("a");

    setTurns((prev) => [
      ...prev,
      userTurn,
      { id: assistantId, role: "assistant", content: "", tool_traces: [] },
    ]);
    setStreaming(true);
    setLiveStatus("Understanding your request");
    setLiveTraces([]);
    const abortCtrl = new AbortController();
    streamAbortRef.current = abortCtrl;

    try {
      await streamAgentChat(
        token,
        { message: msg, session_id: sessionId },
        {
          onStatus: (label, sid) => {
            setLiveStatus(label);
            if (sid) setSessionId(sid);
          },
          onToolResult: (trace) => {
            setLiveTraces((prev) => [...prev, trace]);
            setTurns((prev) =>
              prev.map((t) =>
                t.id === assistantId
                  ? { ...t, tool_traces: [...(t.tool_traces || []), trace] }
                  : t
              )
            );
          },
          onDelta: (chunk) => {
            setTurns((prev) =>
              prev.map((t) =>
                t.id === assistantId ? { ...t, content: t.content + chunk } : t
              )
            );
          },
          onDone: (payload) => {
            setSessionId(payload.session_id);
            setTurns((prev) =>
              prev.map((t) =>
                t.id === assistantId
                  ? {
                      ...t,
                      content: payload.reply,
                      tool_traces: payload.tool_traces,
                      pending_confirmation: payload.pending_confirmation,
                      placed_order: payload.placed_order,
                      recommended_dishes: payload.recommended_dishes || [],
                      active_constraints: payload.active_constraints,
                      token_usage: payload.token_usage,
                      timing: payload.timing,
                      latency_ms: payload.latency_ms,
                    }
                  : t
              )
            );
            onCartUpdated(payload.cart);
            onPreviewUpdated(payload.pending_confirmation);
            if (payload.placed_order) {
              onOrderPlaced(payload.placed_order);
            }
          },
          onError: (code, message, details) => {
            setErrorTurns((prev) => ({
              ...prev,
              [assistantId]: {
                code,
                retryMessage: msg,
                retryable: !NON_RETRYABLE_ERROR_CODES.has(code),
                retryAfterText: formatRetryAfter(details?.retry_after_seconds),
              },
            }));
            setTurns((prev) =>
              prev.map((t) =>
                t.id === assistantId ? { ...t, content: message } : t
              )
            );
          },
        },
        { signal: abortCtrl.signal }
      );
    } catch (err) {
      const msgText =
        err instanceof ApiError
          ? err.message
          : "Genie AI is temporarily unavailable. Your cart and orders are safe—please retry.";
      const errCode = err instanceof ApiError ? err.code : "NETWORK_ERROR";
      setErrorTurns((prev) => ({
        ...prev,
        [assistantId]: {
          code: errCode,
          retryMessage: msg,
          retryable: !NON_RETRYABLE_ERROR_CODES.has(errCode),
        },
      }));
      setTurns((prev) =>
        prev.map((t) => (t.id === assistantId ? { ...t, content: msgText } : t))
      );
    } finally {
      streamAbortRef.current = null;
      setStreaming(false);
      setLiveStatus(null);
      setTimeout(() => bottomRef.current?.scrollIntoView({ behavior: "smooth" }), 60);
    }
  };

  const quickConfirmOrder = async (preview: OrderPreview) => {
    setConfirmBusy(true);
    try {
      const order = await api.placeOrder(
        token,
        preview.confirmation_id,
        preview.requires_high_value_confirm
          ? Boolean(hvChatChecked[preview.confirmation_id])
          : false
      );
      onOrderPlaced(order);
      onPreviewUpdated(null);
      const updatedCart = await api.getCart(token);
      onCartUpdated(updatedCart);
      setTurns((prev) => [
        ...prev,
        {
          id: makeTurnId("conf"),
          role: "assistant",
          content: `Order **#${order.id.slice(0, 8)}** confirmed with **${order.restaurant_name}** for **₹${order.total_amount}** (${formatEta(order.eta_minutes)}).`,
          placed_order: order,
        },
      ]);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Confirmation failed.";
      setTurns((prev) => [
        ...prev,
        { id: makeTurnId("err"), role: "assistant", content: `⚠️ ${msg}` },
      ]);
    } finally {
      setConfirmBusy(false);
    }
  };

  return (
    <div className="rounded-3xl border border-stone-200/90 bg-white shadow-xs flex flex-col h-[76vh] min-h-[560px] max-h-[820px] overflow-hidden">
      {/* Header */}
      <div className="px-5 py-3.5 border-b border-stone-100 bg-white flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div className="h-9 w-9 rounded-xl bg-stone-900 text-white flex items-center justify-center shrink-0">
            <Sparkles className="h-4 w-4 text-amber-400" />
          </div>
          <div className="min-w-0">
            <h2 className="font-bold text-sm text-stone-900 truncate">Genie AI Concierge</h2>
            <p className="text-[11px] text-stone-500 truncate">
              Tool-calling assistant with deterministic safety gates
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {turns.length > 0 && (
            <button
              type="button"
              onClick={startNewChat}
              className="inline-flex items-center gap-1 rounded-full border border-stone-200 bg-white hover:bg-stone-50 px-2.5 py-1 text-[10.5px] font-semibold text-stone-600 transition"
              title="Start a new chat"
              aria-label="Start a new chat"
            >
              <RotateCcw className="h-3 w-3" />
              <span className="hidden sm:inline">New Chat</span>
            </button>
          )}
          <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 border border-emerald-200/90 px-2.5 py-1 text-[10.5px] font-semibold text-emerald-800 shrink-0">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
            <span className="hidden sm:inline">Injection-Safe</span>
            <span className="sm:hidden">Safe</span>
          </span>
        </div>
      </div>

      {/* Conversation Feed */}
      <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-5 space-y-5 bg-[#FAF8F5]/50">
        {turns.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center max-w-lg mx-auto py-6 space-y-6 genie-fade-in">
            <div className="space-y-2.5">
              <div className="h-12 w-12 rounded-2xl bg-orange-600 text-white flex items-center justify-center shadow-sm mx-auto">
                <Sparkles className="h-6 w-6" />
              </div>
              <h3 className="text-xl font-bold tracking-tight text-stone-900">
                What are you craving in {profile.default_city}?
              </h3>
              <p className="text-sm text-stone-600 leading-relaxed">
                Active guardrails:{" "}
                <strong className="text-emerald-700 capitalize">{profile.diet}</strong>
                {profile.allergens.length > 0 && (
                  <>
                    {" · "}avoiding{" "}
                    <strong className="text-rose-700">{profile.allergens.join(", ")}</strong>
                  </>
                )}
                {profile.default_budget !== null && (
                  <>
                    {" · "}default budget{" "}
                    <strong className="text-stone-900 tabular-nums">₹{profile.default_budget}</strong>
                  </>
                )}
                . Every dish is checked before it enters your cart.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 w-full text-left">
              {STARTER_CARDS.map((card) => {
                const Icon = card.icon;
                return (
                  <button
                    key={card.title}
                    type="button"
                    onClick={() => sendMessage(card.prompt)}
                    disabled={streaming}
                    className="rounded-2xl border border-stone-200 bg-white hover:border-orange-300 hover:shadow-xs p-3.5 transition group text-left"
                  >
                    <div className="flex items-center gap-2 text-xs font-semibold text-stone-900 group-hover:text-orange-700">
                      <Icon className="h-3.5 w-3.5 text-orange-600 shrink-0" />
                      {card.title}
                    </div>
                    <p className="text-[11px] text-stone-500 mt-1 line-clamp-2">
                      &ldquo;{card.prompt}&rdquo;
                    </p>
                  </button>
                );
              })}
            </div>
          </div>
        ) : (
          turns.map((turn) => {
            const isUser = turn.role === "user";
            const traces = turn.tool_traces || [];
            const expanded = Boolean(expandedTraces[turn.id]);
            const errInfo = errorTurns[turn.id];

            return (
              <div
                key={turn.id}
                className={`flex gap-2.5 genie-fade-in ${isUser ? "justify-end" : "justify-start"}`}
              >
                {!isUser && (
                  <div className="h-7 w-7 rounded-lg bg-stone-900 text-amber-400 flex items-center justify-center shrink-0 mt-0.5">
                    <Bot className="h-3.5 w-3.5" />
                  </div>
                )}

                <div className={`max-w-[88%] sm:max-w-[82%] space-y-2 ${isUser ? "items-end" : "items-start"}`}>
                  {/* Tool execution accordion */}
                  {!isUser && traces.length > 0 && (
                    <div className="rounded-2xl border border-stone-200/90 bg-white px-3 py-2 text-xs shadow-2xs">
                      <button
                        type="button"
                        onClick={() =>
                          setExpandedTraces((p) => ({ ...p, [turn.id]: !expanded }))
                        }
                        aria-expanded={expanded}
                        className="flex items-center gap-1.5 font-semibold text-stone-700 w-full text-left"
                      >
                        {expanded ? (
                          <ChevronDown className="h-3.5 w-3.5 text-stone-400" />
                        ) : (
                          <ChevronRight className="h-3.5 w-3.5 text-stone-400" />
                        )}
                        <Wrench className="h-3.5 w-3.5 text-orange-600" />
                        <span>
                          {traces.length} tool call{traces.length > 1 ? "s" : ""}
                        </span>
                        {turn.latency_ms ? (
                          <span className="ml-auto text-[10.5px] font-normal text-stone-400 tabular-nums">
                            {turn.latency_ms}ms
                            {turn.timing
                              ? ` (AI ${turn.timing.llm_latency_ms}ms · tools ${turn.timing.tool_latency_ms}ms${
                                  turn.timing.cache_hits ? ` · ${turn.timing.cache_hits} cached` : ""
                                })`
                              : ""}
                            {turn.token_usage?.total_tokens
                              ? ` · ${turn.token_usage.total_tokens.toLocaleString()} tok`
                              : ""}
                          </span>
                        ) : null}
                      </button>

                      {expanded && (
                        <div className="mt-2 space-y-1.5 border-t border-stone-100 pt-2">
                          {traces.map((tr, idx) => (
                            <div
                              key={idx}
                              className="rounded-xl bg-[#FAF8F5] border border-stone-200/70 px-2.5 py-2 text-[11px]"
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-mono font-semibold text-stone-900 truncate">
                                  {tr.tool_name}
                                </span>
                                <span
                                  className={`rounded-full px-2 py-0.5 text-[9.5px] font-bold uppercase shrink-0 tabular-nums ${
                                    tr.status === "ok"
                                      ? "bg-emerald-100 text-emerald-800"
                                      : tr.status === "blocked"
                                      ? "bg-amber-100 text-amber-900"
                                      : "bg-rose-100 text-rose-800"
                                  }`}
                                >
                                  {tr.status} · {tr.duration_ms}ms
                                </span>
                              </div>
                              <p className="text-stone-600 mt-1 leading-snug">{tr.summary}</p>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Message bubble */}
                  <div
                    className={`rounded-2xl px-4 py-3 text-[13.5px] leading-relaxed whitespace-pre-wrap ${
                      isUser
                        ? "bg-orange-600 text-white rounded-br-sm shadow-2xs font-medium"
                        : errInfo
                        ? "bg-rose-50/90 text-rose-950 border border-rose-200 rounded-bl-sm"
                        : "bg-white text-stone-800 border border-stone-200/90 rounded-bl-sm shadow-2xs"
                    }`}
                  >
                    {turn.content ? (
                      isUser ? turn.content : renderSafeFormattedText(turn.content)
                    ) : (
                      <span className="inline-flex items-center gap-2.5 text-stone-500 text-xs font-medium">
                        <TypingDots />
                        <span>{liveStatus || "Thinking..."}</span>
                      </span>
                    )}
                    {!isUser && errInfo && (
                      <div className="mt-2.5 pt-2.5 border-t border-rose-200/70 space-y-2">
                        {errInfo.retryAfterText && (
                          <p className="text-[11px] font-medium text-rose-800">
                            {errInfo.code === "QUOTA_EXHAUSTED"
                              ? `Quota resets in about ${errInfo.retryAfterText}.`
                              : `Suggested wait before retrying: about ${errInfo.retryAfterText}.`}
                          </p>
                        )}
                        <div className="flex flex-wrap gap-2">
                          {errInfo.retryable && (
                            <button
                              type="button"
                              disabled={streaming}
                              onClick={() => sendMessage(errInfo.retryMessage)}
                              className="inline-flex items-center gap-1.5 rounded-xl bg-white border border-rose-300 hover:bg-rose-50 disabled:opacity-50 px-3 py-1.5 text-xs font-semibold text-rose-800 transition"
                            >
                              <RotateCcw className="h-3.5 w-3.5" />
                              Retry Request
                            </button>
                          )}
                          {onBrowseMenus && (
                            <button
                              type="button"
                              onClick={onBrowseMenus}
                              className="inline-flex items-center gap-1.5 rounded-xl bg-stone-900 hover:bg-stone-800 px-3 py-1.5 text-xs font-semibold text-white transition"
                            >
                              <Store className="h-3.5 w-3.5" />
                              Browse Menus Instead
                            </button>
                          )}
                        </div>
                      </div>
                    )}
                  </div>

                  {/* Active Extracted Constraints Strip */}
                  {!isUser &&
                    turn.active_constraints &&
                    Object.keys(turn.active_constraints).length > 0 && (
                      <div className="flex flex-wrap gap-1.5 pt-0.5 px-0.5">
                        <span className="text-[10px] font-semibold uppercase tracking-wider text-stone-400 self-center mr-0.5">
                          Enforced:
                        </span>
                        {typeof turn.active_constraints.max_budget === "number" && (
                          <span className="rounded-full bg-orange-50 border border-orange-200 text-orange-800 px-2 py-0.5 text-[10.5px] font-semibold tabular-nums">
                            {turn.active_constraints.budget_strict ? "<" : "≤"} ₹
                            {turn.active_constraints.max_budget} incl. delivery
                          </span>
                        )}
                        {typeof turn.active_constraints.max_eta === "number" && (
                          <span className="rounded-full bg-sky-50 border border-sky-200 text-sky-800 px-2 py-0.5 text-[10.5px] font-semibold tabular-nums">
                            ETA ≤ {turn.active_constraints.max_eta} min
                          </span>
                        )}
                        {typeof turn.active_constraints.min_spice === "number" && (
                          <span className="rounded-full bg-rose-50 border border-rose-200 text-rose-800 px-2 py-0.5 text-[10.5px] font-semibold tabular-nums">
                            Spice ≥ {turn.active_constraints.min_spice}/5
                          </span>
                        )}
                        {typeof turn.active_constraints.max_spice === "number" && (
                          <span className="rounded-full bg-amber-50 border border-amber-200 text-amber-800 px-2 py-0.5 text-[10.5px] font-semibold tabular-nums">
                            Spice ≤ {turn.active_constraints.max_spice}/5
                          </span>
                        )}
                        {turn.active_constraints.jain_only ? (
                          <span className="rounded-full bg-emerald-50 border border-emerald-200 text-emerald-800 px-2 py-0.5 text-[10.5px] font-semibold">
                            Jain
                          </span>
                        ) : turn.active_constraints.veg_only ? (
                          <span className="rounded-full bg-emerald-50 border border-emerald-200 text-emerald-800 px-2 py-0.5 text-[10.5px] font-semibold">
                            Veg only
                          </span>
                        ) : null}
                      </div>
                    )}

                  {/* Genie Trust Layer — Verified Dishes */}
                  {turn.recommended_dishes && turn.recommended_dishes.length > 0 && (
                    <div className="space-y-2 pt-1 w-full">
                      <p className="text-[10.5px] font-semibold uppercase tracking-wider text-stone-500 px-1 flex items-center gap-1.5">
                        <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
                        {cart &&
                        cart.items.length > 0 &&
                        turn.recommended_dishes.every((rd) =>
                          cart.items.some((ci) => ci.dish_id === rd.id)
                        )
                          ? "Genie Trust Layer — Verified Cart Items"
                          : "Genie Trust Layer — Backend-Verified Matches"}
                      </p>
                      <div className="grid grid-cols-1 gap-2.5">
                        {turn.recommended_dishes.slice(0, 4).map((d) => (
                          <div
                            key={d.id}
                            className="rounded-2xl border border-stone-200 bg-white p-3.5 text-xs shadow-2xs"
                          >
                            <div className="flex items-start justify-between gap-2">
                              <div className="min-w-0">
                                <p className="font-bold text-stone-900 truncate">{d.name}</p>
                                <p className="text-[11px] text-stone-500 mt-0.5 tabular-nums">
                                  {d.id} · ₹{d.price}
                                  {typeof d.delivery_fee === "number"
                                    ? ` + ₹${d.delivery_fee} = ₹${d.total_with_delivery ?? d.price + d.delivery_fee}`
                                    : ""}
                                  {" · "}Spice {d.spice_level}/5
                                  {typeof d.estimated_eta_minutes === "number"
                                    ? ` · ${formatEta(d.estimated_eta_minutes)}`
                                    : ""}
                                </p>
                              </div>
                            </div>
                            <TrustBadgePanel trust={d.trust} compact />
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Order Confirmation Gate Card */}
                  {turn.pending_confirmation &&
                    (() => {
                      const prev = turn.pending_confirmation!;
                      const isActive =
                        prev.confirmation_id === pendingPreview?.confirmation_id &&
                        (!cart || prev.cart_version === cart.version);
                      const trustOk =
                        Boolean(prev.can_confirm) &&
                        (!prev.trust || prev.trust.overall_status === "PASS");
                      if (!isActive) {
                        return (
                          <div className="rounded-xl border border-stone-200 bg-white px-3 py-1.5 text-[11px] text-stone-500">
                            Preview from {prev.restaurant_name} (₹{prev.total_amount}) — superseded or completed.
                          </div>
                        );
                      }
                      return (
                        <div className="rounded-2xl border-2 border-orange-400 bg-orange-50/70 p-4 text-xs space-y-2.5 w-full shadow-xs">
                          <div className="font-bold text-orange-950 flex items-center justify-between gap-2 text-sm">
                            <span className="truncate">
                              Confirm Order · {prev.restaurant_name}
                            </span>
                            <span className="shrink-0 tabular-nums">
                              ₹{prev.total_amount}
                            </span>
                          </div>
                          <p className="text-stone-700 tabular-nums">
                            {formatEta(prev.eta_minutes)}
                            {typeof prev.prep_minutes === "number" &&
                            typeof prev.travel_minutes === "number"
                              ? ` (${prev.prep_minutes}m prep + ${prev.travel_minutes}m travel${
                                  typeof prev.dispatch_buffer_minutes === "number"
                                    ? ` + ${prev.dispatch_buffer_minutes}m buf`
                                    : ""
                                })`
                              : ""}{" "}
                            · ₹{prev.subtotal} subtotal + ₹{prev.delivery_fee} delivery
                          </p>
                          {prev.trust && <TrustBadgePanel trust={prev.trust} compact />}
                          {!trustOk && (
                            <p role="alert" className="rounded-xl bg-rose-100/90 border border-rose-300 px-2.5 py-2 text-[11px] text-rose-900 font-medium">
                              Order confirmation is blocked because not all 6 mandatory Trust Layer checks are PASS.
                            </p>
                          )}
                          {prev.requires_high_value_confirm && (
                            <label className="flex items-start gap-2 rounded-xl bg-amber-100/90 border border-amber-300 p-2.5 text-[11px] text-amber-950 cursor-pointer">
                              <input
                                type="checkbox"
                                checked={Boolean(hvChatChecked[prev.confirmation_id])}
                                onChange={(e) =>
                                  setHvChatChecked((p) => ({
                                    ...p,
                                    [prev.confirmation_id]: e.target.checked,
                                  }))
                                }
                                className="mt-0.5 accent-orange-600"
                              />
                              <span>
                                <strong>High-value check (&gt; ₹2,000):</strong> I explicitly confirm placing this ₹
                                {prev.total_amount} order.
                              </span>
                            </label>
                          )}
                          <button
                            onClick={() => quickConfirmOrder(prev)}
                            disabled={
                              confirmBusy ||
                              !trustOk ||
                              (prev.requires_high_value_confirm &&
                                !hvChatChecked[prev.confirmation_id])
                            }
                            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white font-semibold px-4 py-2 text-xs transition"
                          >
                            <CheckCircle2 className="h-3.5 w-3.5" />
                            {confirmBusy
                              ? "Placing..."
                              : !trustOk
                              ? "Blocked by Safety Checks"
                              : prev.requires_high_value_confirm
                              ? "Confirm High-Value Order (> ₹2,000)"
                              : "Confirm & Place Order"}
                          </button>
                        </div>
                      );
                    })()}
                </div>
              </div>
            );
          })
        )}

        {streaming && liveStatus && Boolean(turns[turns.length - 1]?.content) && (
          <div className="flex items-center gap-2.5 text-xs text-orange-700 font-medium px-2">
            <TypingDots />
            <span>{liveStatus}</span>
            {liveTraces.length > 0 && (
              <span className="text-stone-400 tabular-nums">({liveTraces.length} step)</span>
            )}
          </div>
        )}

        <div ref={bottomRef} />
      </div>

      {/* Composer */}
      <div className="border-t border-stone-200/80 p-3.5 sm:p-4 space-y-2.5 bg-white">
        {turns.length > 0 && (
          <div className="flex gap-1.5 overflow-x-auto pb-0.5">
            {STARTER_CARDS.map((card) => (
              <button
                key={card.title}
                type="button"
                onClick={() => sendMessage(card.prompt)}
                disabled={streaming}
                className="shrink-0 rounded-full border border-stone-200 bg-[#FAF8F5] hover:border-orange-300 hover:bg-orange-50 text-stone-700 px-3 py-1 text-[11px] font-medium transition disabled:opacity-50"
              >
                {card.title}
              </button>
            ))}
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendMessage();
          }}
          className="flex items-center gap-2"
        >
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask Genie to find food, update your cart, or track an order..."
            aria-label="Message Twiggy Genie"
            disabled={streaming}
            className="flex-1 rounded-2xl border border-stone-200 bg-[#FAF8F5] focus:bg-white px-4 py-3 text-sm text-stone-900 placeholder:text-stone-400 focus:border-orange-500 focus:outline-none transition"
          />
          {streaming ? (
            <button
              type="button"
              onClick={stopStreaming}
              aria-label="Stop response"
              className="rounded-2xl bg-stone-900 hover:bg-stone-800 text-white px-4 py-3 inline-flex items-center gap-1.5 text-sm font-semibold shadow-2xs transition shrink-0"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              <span className="hidden sm:inline">Stop</span>
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim()}
              aria-label="Send message"
              className="rounded-2xl bg-orange-600 hover:bg-orange-700 disabled:opacity-45 text-white px-4 py-3 inline-flex items-center gap-1.5 text-sm font-semibold shadow-2xs transition shrink-0"
            >
              <Send className="h-4 w-4" />
              <span className="hidden sm:inline">Send</span>
            </button>
          )}
        </form>
      </div>
    </div>
  );
}
