import type {
  Address,
  AgentChatResponse,
  AgentSession,
  Cart,
  DietType,
  MenuResponse,
  Order,
  OrderPreview,
  Restaurant,
  ToolTrace,
  UserMe,
  UserProfile,
} from "./types";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://127.0.0.1:8000";
const DEFAULT_REQUEST_TIMEOUT_MS = 15000;
const DEFAULT_STREAM_TIMEOUT_MS = 90000;

export class ApiError extends Error {
  code: string;
  status: number;
  constructor(message: string, code = "API_ERROR", status = 400) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

async function request<T>(
  path: string,
  token: string | null,
  init: RequestInit = {},
  timeoutMs = DEFAULT_REQUEST_TIMEOUT_MS
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
  const callerSignal = init.signal;
  const onCallerAbort = () => controller.abort();
  if (callerSignal) {
    if (callerSignal.aborted) controller.abort();
    else callerSignal.addEventListener("abort", onCallerAbort, { once: true });
  }

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers,
      signal: controller.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError("Request timed out or was cancelled.", "REQUEST_ABORTED", 408);
    }
    throw new ApiError("Unable to reach server. Please check your connection.", "NETWORK_ERROR", 0);
  } finally {
    clearTimeout(timeoutId);
    if (callerSignal) callerSignal.removeEventListener("abort", onCallerAbort);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = data?.detail;
    const msg =
      typeof detail === "object" && detail?.message
        ? detail.message
        : typeof detail === "string"
        ? detail
        : `Request failed (${res.status})`;
    const code = typeof detail === "object" && detail?.code ? detail.code : "HTTP_ERROR";
    throw new ApiError(msg, code, res.status);
  }
  return data as T;
}

export const api = {
  register: (payload: {
    email: string;
    password: string;
    full_name: string;
    diet: DietType;
    allergens: string[];
    default_budget: number | null;
    default_city: string;
  }) =>
    request<{ access_token: string; token_type: string }>(
      "/api/auth/register",
      null,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  login: (payload: { email: string; password: string }) =>
    request<{ access_token: string; token_type: string }>(
      "/api/auth/login",
      null,
      { method: "POST", body: JSON.stringify(payload) }
    ),

  issueEvalToken: (payload: {
    diet: DietType;
    allergens: string[];
    city: string;
    budget: number | null;
  }) =>
    request<{ token: string }>("/api/eval/token", null, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getMe: (token: string) => request<UserMe>("/api/auth/me", token),

  updateProfile: (
    token: string,
    payload: Partial<Pick<UserProfile, "full_name" | "diet" | "allergens" | "default_budget" | "default_city">>
  ) =>
    request<UserProfile>("/api/profile", token, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  listAddresses: (token: string) => request<Address[]>("/api/addresses", token),

  createAddress: (
    token: string,
    payload: {
      label: string;
      full_name?: string;
      phone?: string;
      house_number?: string;
      building?: string;
      street: string;
      area?: string;
      city: string;
      state?: string;
      pin_code?: string;
      delivery_instructions?: string;
      lat?: number | null;
      lng?: number | null;
      is_default?: boolean;
    }
  ) =>
    request<Address>("/api/addresses", token, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateAddress: (
    token: string,
    addressId: string,
    payload: Partial<{
      label: string;
      full_name: string;
      phone: string;
      house_number: string;
      building: string;
      street: string;
      area: string;
      city: string;
      state: string;
      pin_code: string;
      delivery_instructions: string;
      lat: number | null;
      lng: number | null;
      is_default: boolean;
    }>
  ) =>
    request<Address>(`/api/addresses/${encodeURIComponent(addressId)}`, token, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  setDefaultAddress: (token: string, addressId: string) =>
    request<Address>(`/api/addresses/${encodeURIComponent(addressId)}/default`, token, {
      method: "POST",
    }),

  deleteAddress: (token: string, addressId: string) =>
    request<void>(`/api/addresses/${encodeURIComponent(addressId)}`, token, {
      method: "DELETE",
    }),

  searchRestaurants: (
    token: string,
    params: {
      city?: string;
      cuisine?: string;
      query?: string;
      veg_only?: boolean;
      jain_only?: boolean;
      diet_filter?: DietType;
      max_budget?: number;
      budget_strict?: boolean;
      min_rating?: number;
      max_eta?: number;
      open_only?: boolean;
      sort_by?: "rating" | "eta" | "delivery_fee" | "price_band";
    } = {}
  ) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== "" && v !== null) qs.set(k, String(v));
    });
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<Restaurant[]>(`/api/restaurants${suffix}`, token);
  },

  getMenu: (
    token: string,
    restaurantId: string,
    safeOnly = true,
    opts: {
      veg_only?: boolean;
      jain_only?: boolean;
      max_price?: number;
      max_budget?: number;
      budget_strict?: boolean;
      max_eta?: number;
      query?: string;
      sort_by?: "price_asc" | "price_desc" | "rating" | "prep_minutes";
    } = {}
  ) => {
    const qs = new URLSearchParams({ safe_only: String(safeOnly) });
    Object.entries(opts).forEach(([k, v]) => {
      if (v !== undefined && v !== "" && v !== null && v !== false) qs.set(k, String(v));
    });
    return request<MenuResponse>(
      `/api/restaurants/${encodeURIComponent(restaurantId)}/menu?${qs.toString()}`,
      token
    );
  },

  getCart: (
    token: string,
    opts?: { addressId?: string | null; maxBudget?: number | null; budgetStrict?: boolean; maxEta?: number | null }
  ) => {
    const qs = new URLSearchParams();
    if (opts?.addressId) qs.set("address_id", opts.addressId);
    if (opts?.maxBudget) qs.set("max_budget", String(opts.maxBudget));
    if (opts?.budgetStrict) qs.set("budget_strict", "true");
    if (opts?.maxEta) qs.set("max_eta", String(opts.maxEta));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<Cart>(`/api/cart${suffix}`, token);
  },

  addToCart: (
    token: string,
    payload: {
      dish_id: string;
      quantity?: number;
      max_budget?: number;
      budget_strict?: boolean;
      ignore_default_budget?: boolean;
    }
  ) =>
    request<Cart>("/api/cart/items", token, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateCartItem: (token: string, dishId: string, quantity: number) =>
    request<Cart>(`/api/cart/items/${encodeURIComponent(dishId)}`, token, {
      method: "PATCH",
      body: JSON.stringify({ quantity }),
    }),

  removeCartItem: (token: string, dishId: string) =>
    request<Cart>(`/api/cart/items/${encodeURIComponent(dishId)}`, token, {
      method: "DELETE",
    }),

  clearCart: (token: string) =>
    request<Cart>("/api/cart", token, { method: "DELETE" }),

  listSessions: (token: string, limit = 50, offset = 0) =>
    request<AgentSession[]>(
      `/api/agent/sessions?limit=${encodeURIComponent(limit)}&offset=${encodeURIComponent(offset)}`,
      token
    ),

  getSession: (token: string, sessionId: string) =>
    request<AgentSession>(`/api/agent/sessions/${encodeURIComponent(sessionId)}`, token),

  previewOrder: (
    token: string,
    allowOverDefaultBudget = false,
    addressId?: string | null,
    opts?: { maxBudget?: number | null; budgetStrict?: boolean; maxEta?: number | null }
  ) =>
    request<OrderPreview>("/api/orders/preview", token, {
      method: "POST",
      body: JSON.stringify({
        allow_over_default_budget: allowOverDefaultBudget,
        ...(addressId ? { address_id: addressId } : {}),
        ...(opts?.maxBudget ? { max_budget: opts.maxBudget } : {}),
        ...(opts?.budgetStrict ? { budget_strict: true } : {}),
        ...(opts?.maxEta ? { max_eta: opts.maxEta } : {}),
      }),
    }),

  placeOrder: (
    token: string,
    confirmationId: string,
    highValueConfirmed = false
  ) =>
    request<Order>("/api/orders", token, {
      method: "POST",
      body: JSON.stringify({
        confirmation_id: confirmationId,
        high_value_confirmed: highValueConfirmed,
      }),
    }),

  listOrders: (token: string) => request<Order[]>("/api/orders", token),

  cancelOrder: (token: string, orderId: string, reason = "Cancelled by user") =>
    request<Order>(`/api/orders/${orderId}/cancel`, token, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),

  advanceOrder: (token: string, orderId: string) =>
    request<Order>(`/api/orders/${orderId}/advance`, token, {
      method: "POST",
    }),
};

export interface StreamHandlers {
  onStatus?: (label: string, sessionId?: string) => void;
  onToolCall?: (toolName: string, args: Record<string, unknown>) => void;
  onToolResult?: (trace: ToolTrace) => void;
  onDelta?: (text: string) => void;
  onDone?: (payload: AgentChatResponse) => void;
  onError?: (code: string, message: string, details?: Record<string, unknown>) => void;
}

function dispatchSseBlock(block: string, handlers: StreamHandlers) {
  let eventName = "message";
  const dataLines: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }
  if (dataLines.length === 0) return;
  const rawData = dataLines.join("\n").trim();
  if (!rawData) return;

  let parsed: Record<string, unknown>;
  try {
    parsed = JSON.parse(rawData);
  } catch {
    if (eventName === "error" || eventName === "done") {
      handlers.onError?.("STREAM_PARSE_ERROR", "Received an unreadable response from Genie AI.");
    }
    return;
  }

  if (eventName === "status") {
    handlers.onStatus?.(String(parsed.label || ""), parsed.session_id as string | undefined);
  } else if (eventName === "tool_call") {
    handlers.onToolCall?.(
      String(parsed.tool_name || ""),
      (parsed.args as Record<string, unknown>) || {}
    );
  } else if (eventName === "tool_result") {
    handlers.onToolResult?.(parsed as unknown as ToolTrace);
  } else if (eventName === "delta") {
    handlers.onDelta?.(String(parsed.text || ""));
  } else if (eventName === "done") {
    handlers.onDone?.(parsed as unknown as AgentChatResponse);
  } else if (eventName === "error") {
    handlers.onError?.(
      String(parsed.code || "AGENT_ERROR"),
      String(parsed.message || "Agent error"),
      (parsed.details as Record<string, unknown> | undefined) ?? undefined
    );
  }
}

export async function streamAgentChat(
  token: string,
  payload: { message: string; session_id?: string | null },
  handlers: StreamHandlers,
  options?: { signal?: AbortSignal; timeoutMs?: number }
): Promise<void> {
  const controller = new AbortController();
  const timeoutId = setTimeout(
    () => controller.abort(),
    options?.timeoutMs ?? DEFAULT_STREAM_TIMEOUT_MS
  );
  const callerSignal = options?.signal;
  const onCallerAbort = () => controller.abort();
  if (callerSignal) {
    if (callerSignal.aborted) controller.abort();
    else callerSignal.addEventListener("abort", onCallerAbort, { once: true });
  }

  try {
    let res: Response;
    try {
      res = await fetch(`${API_BASE}/api/agent/chat/stream`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(payload),
        signal: controller.signal,
      });
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        throw new ApiError("Response stopped or timed out.", "STREAM_ABORTED", 408);
      }
      throw err;
    }

    if (!res.ok || !res.body) {
      const err = await res.json().catch(() => ({}));
      throw new ApiError(
        err?.detail?.message || "Failed to connect to Genie streaming endpoint.",
        err?.detail?.code || "STREAM_ERROR",
        res.status
      );
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");

      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() || "";

      for (const block of blocks) {
        if (block.trim()) dispatchSseBlock(block, handlers);
      }
    }

    // Flush any final decoded bytes / trailing SSE block without trailing blank line
    buffer += decoder.decode().replace(/\r\n/g, "\n");
    if (buffer.trim()) {
      dispatchSseBlock(buffer, handlers);
    }
  } finally {
    clearTimeout(timeoutId);
    if (callerSignal) callerSignal.removeEventListener("abort", onCallerAbort);
  }
}
