"use client";

import React, { useState } from "react";
import {
  CheckCircle2,
  Clock,
  Loader2,
  MapPin,
  Minus,
  Package,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShoppingBag,
  Trash2,
  Truck,
  XCircle,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { TrustBadgePanel } from "@/components/TrustBadgePanel";
import {
  formatClockTime,
  formatEta,
  formatFullAddress,
  formatOrderDateTime,
} from "@/lib/formatters";
import type { Address, Cart, Order, OrderPreview } from "@/lib/types";

interface CartAndOrdersPanelProps {
  token: string;
  cart: Cart | null;
  orders: Order[];
  pendingPreview: OrderPreview | null;
  addresses: Address[];
  selectedAddressId: string | null;
  onSelectAddress: (addressId: string) => void;
  onManageAddresses: () => void;
  onCartChange: (cart: Cart) => void;
  onPreviewChange: (preview: OrderPreview | null) => void;
  onOrderPlaced: (order: Order) => void;
  onOrderUpdated: (order: Order) => void;
  onRefreshOrders?: () => void;
}

const ORDER_STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const STAGE_LABELS = ["Placed", "Accepted", "Preparing", "Out for Delivery", "Delivered"];

export function CartAndOrdersPanel({
  token,
  cart,
  orders,
  pendingPreview,
  addresses,
  selectedAddressId,
  onSelectAddress,
  onManageAddresses,
  onCartChange,
  onPreviewChange,
  onOrderPlaced,
  onOrderUpdated,
  onRefreshOrders,
}: CartAndOrdersPanelProps) {
  const [highValueChecked, setHighValueChecked] = useState(false);
  const [overBudgetChecked, setOverBudgetChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [busyOrderId, setBusyOrderId] = useState<string | null>(null);
  const [orderTab, setOrderTab] = useState<"active" | "history">("active");
  const [error, setError] = useState<string | null>(null);

  const activeOrders = orders.filter((o) => o.status !== "DELIVERED" && o.status !== "CANCELLED");
  const historyOrders = orders.filter((o) => o.status === "DELIVERED" || o.status === "CANCELLED");
  const displayedOrders = orderTab === "active" ? activeOrders : historyOrders;

  const selectedAddress =
    addresses.find((a) => a.id === selectedAddressId) ||
    addresses.find((a) => a.is_default) ||
    addresses[0] ||
    null;

  const handleQty = async (dishId: string, newQty: number) => {
    setError(null);
    setBusy(true);
    try {
      const updated = await api.updateCartItem(token, dishId, newQty);
      onCartChange(updated);
      onPreviewChange(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update cart.");
    } finally {
      setBusy(false);
    }
  };

  const handleClear = async () => {
    setError(null);
    setBusy(true);
    try {
      const cleared = await api.clearCart(token);
      onCartChange(cleared);
      onPreviewChange(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to clear cart.");
    } finally {
      setBusy(false);
    }
  };

  const handlePreview = async () => {
    setError(null);
    setBusy(true);
    try {
      const overrideOverBudget = Boolean(cart?.exceeds_default_budget && overBudgetChecked);
      const prev = await api.previewOrder(
        token,
        overrideOverBudget,
        selectedAddress?.id || null,
        overrideOverBudget && cart ? { maxBudget: cart.total_amount } : undefined
      );
      setHighValueChecked(false);
      setOverBudgetChecked(false);
      onPreviewChange(prev);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not preview order.");
    } finally {
      setBusy(false);
    }
  };

  const handlePlaceOrder = async () => {
    if (!pendingPreview) return;
    setError(null);
    setBusy(true);
    try {
      const placed = await api.placeOrder(
        token,
        pendingPreview.confirmation_id,
        pendingPreview.requires_high_value_confirm ? highValueChecked : false
      );
      onOrderPlaced(placed);
      onPreviewChange(null);
      setHighValueChecked(false);
      setOrderTab("active");
      const emptyCart = await api.getCart(token, { addressId: selectedAddress?.id || null });
      onCartChange(emptyCart);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Order placement failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleAdvance = async (orderId: string) => {
    setError(null);
    setBusyOrderId(orderId);
    try {
      const updated = await api.advanceOrder(token, orderId);
      onOrderUpdated(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not advance status.");
    } finally {
      setBusyOrderId(null);
    }
  };

  const handleCancel = async (orderId: string) => {
    setError(null);
    setBusyOrderId(orderId);
    try {
      const updated = await api.cancelOrder(token, orderId);
      onOrderUpdated(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not cancel order.");
    } finally {
      setBusyOrderId(null);
    }
  };

  const itemCount = cart?.items.reduce((s, it) => s + it.quantity, 0) ?? 0;
  const budgetPct =
    cart && cart.default_budget && cart.default_budget > 0
      ? Math.min(100, Math.round((cart.total_amount / cart.default_budget) * 100))
      : null;

  return (
    <div className="space-y-4">
      {/* LIVE CART & CHECKOUT */}
      <div className="rounded-3xl border border-stone-200/90 bg-white p-5 shadow-xs space-y-4">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="h-9 w-9 rounded-xl bg-orange-50 border border-orange-200/70 text-orange-600 flex items-center justify-center shrink-0">
              <ShoppingBag className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <h3 className="font-bold text-sm text-stone-900 flex items-center gap-1.5">
                <span>Live Cart</span>
                {itemCount > 0 && (
                  <span className="rounded-full bg-stone-900 text-white px-2 py-0.5 text-[10px] font-bold tabular-nums">
                    {itemCount}
                  </span>
                )}
              </h3>
              <p className="text-[11px] text-stone-500 truncate">
                {cart?.restaurant_name || "No restaurant selected"}
              </p>
            </div>
          </div>
          {cart && cart.items.length > 0 && (
            <button
              onClick={handleClear}
              disabled={busy}
              aria-label="Clear cart"
              className="text-xs text-stone-400 hover:text-rose-600 inline-flex items-center gap-1 px-2 py-1 rounded-lg hover:bg-rose-50 transition shrink-0"
            >
              <Trash2 className="h-3.5 w-3.5" />
              Clear
            </button>
          )}
        </div>

        {error && (
          <div role="alert" className="rounded-xl bg-rose-50 border border-rose-200 px-3 py-2 text-xs text-rose-800 font-medium">
            {error}
          </div>
        )}

        {!cart || cart.items.length === 0 ? (
          <div className="rounded-2xl bg-[#FAF8F5] border border-dashed border-stone-200 p-7 text-center space-y-1">
            <p className="text-xs font-semibold text-stone-700">Your cart is empty</p>
            <p className="text-[11px] text-stone-500">
              Ask Genie or browse menus to add verified safe dishes.
            </p>
          </div>
        ) : (
          <div className="space-y-4">
            {/* Items */}
            <div className="divide-y divide-stone-100">
              {cart.items.map((item) => (
                <div key={item.id} className="py-2.5 flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <p className="text-xs font-semibold text-stone-900 truncate">
                      {item.dish_name}
                    </p>
                    <p className="text-[11px] text-stone-500 tabular-nums mt-0.5">
                      {item.dish_id} · ₹{item.unit_price} × {item.quantity} ={" "}
                      <strong className="text-stone-700">₹{item.line_total}</strong>
                    </p>
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      onClick={() => handleQty(item.dish_id, item.quantity - 1)}
                      disabled={busy}
                      aria-label={`Decrease quantity of ${item.dish_name}`}
                      className="h-7 w-7 rounded-lg border border-stone-200 bg-white flex items-center justify-center hover:bg-stone-100 disabled:opacity-50 transition"
                    >
                      <Minus className="h-3 w-3" />
                    </button>
                    <span className="w-5 text-center text-xs font-bold tabular-nums">
                      {item.quantity}
                    </span>
                    <button
                      onClick={() => handleQty(item.dish_id, item.quantity + 1)}
                      disabled={busy}
                      aria-label={`Increase quantity of ${item.dish_name}`}
                      className="h-7 w-7 rounded-lg border border-stone-200 bg-white flex items-center justify-center hover:bg-stone-100 disabled:opacity-50 transition"
                    >
                      <Plus className="h-3 w-3" />
                    </button>
                    <button
                      onClick={() => handleQty(item.dish_id, 0)}
                      disabled={busy}
                      aria-label={`Remove ${item.dish_name} from cart`}
                      className="h-7 w-7 rounded-lg text-stone-400 hover:text-rose-600 hover:bg-rose-50 flex items-center justify-center transition ml-0.5"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </div>
                </div>
              ))}
            </div>

            {/* Delivery Address Selector */}
            <div className="rounded-2xl border border-stone-200 bg-[#FAF8F5] p-3 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-stone-500 flex items-center gap-1">
                  <MapPin className="h-3 w-3 text-orange-600" />
                  Delivery Address
                </span>
                <button
                  type="button"
                  onClick={onManageAddresses}
                  className="text-[11px] font-semibold text-orange-700 hover:underline"
                >
                  {addresses.length === 0 ? "+ Add Address" : "Manage"}
                </button>
              </div>
              {addresses.length > 0 ? (
                <>
                  <select
                    value={selectedAddress?.id || ""}
                    onChange={(e) => onSelectAddress(e.target.value)}
                    aria-label="Select delivery address"
                    className="w-full rounded-xl border border-stone-200 bg-white px-2.5 py-2 text-xs text-stone-800"
                  >
                    {addresses.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.label} — {a.street}, {a.city}
                        {a.is_default ? " (Default)" : ""}
                      </option>
                    ))}
                  </select>
                  {selectedAddress && (
                    <p className="text-[11px] text-stone-600 leading-snug">
                      {formatFullAddress(selectedAddress)}
                    </p>
                  )}
                </>
              ) : (
                <p className="text-[11px] text-stone-500">
                  No saved address yet. Add one before checkout for accurate delivery details.
                </p>
              )}
            </div>

            {/* Pricing Breakdown + Prominent Total */}
            <div className="rounded-2xl bg-[#FAF8F5] border border-stone-200/70 p-3.5 space-y-2 text-xs tabular-nums">
              <div className="flex justify-between text-stone-600">
                <span>Subtotal</span>
                <span>₹{cart.subtotal}</span>
              </div>
              <div className="flex justify-between text-stone-600">
                <span>Delivery fee</span>
                <span>₹{cart.delivery_fee}</span>
              </div>
              <div className="flex justify-between text-stone-600">
                <span>Taxes &amp; charges</span>
                <span>₹{(cart.taxes ?? 0) + (cart.other_charges ?? 0)}</span>
              </div>
              {cart.eta_minutes !== null && (
                <div className="flex justify-between text-stone-600 gap-2">
                  <span>Estimated delivery</span>
                  <span className="inline-flex items-center gap-1 font-medium text-stone-800 text-right">
                    <Clock className="h-3 w-3 text-orange-600 shrink-0" />
                    <span>
                      {formatEta(cart.eta_minutes)}
                      {typeof cart.prep_minutes === "number" &&
                      typeof cart.travel_minutes === "number"
                        ? ` (${cart.prep_minutes}m + ${cart.travel_minutes}m)`
                        : ""}
                    </span>
                  </span>
                </div>
              )}

              {(cart.effective_budget ?? cart.default_budget) !== null && budgetPct !== null && (
                <div className="pt-1.5 space-y-1">
                  <div className="flex justify-between text-[10.5px]">
                    <span className="text-stone-500">
                      {cart.request_budget ? "Request" : "Default"} budget (
                      {cart.budget_strict ? "< " : ""}₹{cart.effective_budget ?? cart.default_budget})
                    </span>
                    <span
                      className={
                        cart.exceeds_default_budget && !cart.request_budget
                          ? "font-semibold text-amber-700"
                          : "font-semibold text-emerald-700"
                      }
                    >
                      {cart.exceeds_default_budget && !cart.request_budget
                        ? `₹${cart.total_amount - (cart.default_budget ?? 0)} over`
                        : `₹${(cart.effective_budget ?? cart.default_budget ?? 0) - cart.total_amount} left`}
                    </span>
                  </div>
                  <div className="h-1.5 w-full rounded-full bg-stone-200 overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-all ${
                        cart.exceeds_default_budget && !cart.request_budget
                          ? "bg-amber-500"
                          : "bg-emerald-500"
                      }`}
                      style={{ width: `${budgetPct}%` }}
                    />
                  </div>
                </div>
              )}

              <div className="flex items-baseline justify-between pt-2.5 border-t border-stone-200">
                <span className="text-xs font-semibold text-stone-700">Final Payable</span>
                <span className="text-lg font-extrabold tracking-tight text-stone-950">
                  ₹{cart.total_amount}
                </span>
              </div>
            </div>

            {/* Order Preview / Confirmation Gate */}
            {pendingPreview && pendingPreview.cart_version === cart.version ? (
              (() => {
                const trustOk =
                  Boolean(pendingPreview.can_confirm) &&
                  (!pendingPreview.trust || pendingPreview.trust.overall_status === "PASS");
                return (
                  <div className="rounded-2xl border-2 border-orange-400 bg-orange-50/70 p-4 space-y-2.5 genie-fade-in">
                    <div className="flex items-center justify-between text-xs font-bold text-orange-950">
                      <span>Order Preview Ready</span>
                      <span className="font-mono text-[10px] rounded bg-white/80 px-1.5 py-0.5 text-orange-800 border border-orange-200">
                        v{pendingPreview.cart_version}
                      </span>
                    </div>
                    {pendingPreview.delivery_address && (
                      <div className="rounded-xl bg-white/80 border border-orange-200/80 p-2.5 text-[11px] text-stone-700 space-y-0.5">
                        <p className="font-semibold text-stone-900">
                          Delivering to {pendingPreview.delivery_address.label}
                          {pendingPreview.delivery_address.full_name
                            ? ` (${pendingPreview.delivery_address.full_name})`
                            : ""}
                        </p>
                        <p>{formatFullAddress(pendingPreview.delivery_address)}</p>
                        {pendingPreview.delivery_address.phone && (
                          <p className="text-stone-500">Phone: {pendingPreview.delivery_address.phone}</p>
                        )}
                        {pendingPreview.delivery_address.delivery_instructions && (
                          <p className="italic text-stone-500">
                            Instructions: {pendingPreview.delivery_address.delivery_instructions}
                          </p>
                        )}
                      </div>
                    )}
                    <p className="text-[11px] text-stone-600 tabular-nums">
                      {formatEta(pendingPreview.eta_minutes)}
                      {typeof pendingPreview.prep_minutes === "number" &&
                      typeof pendingPreview.travel_minutes === "number"
                        ? ` (${pendingPreview.prep_minutes}m prep + ${pendingPreview.travel_minutes}m travel)`
                        : ""}
                      {" · "}Expires at <strong>{formatClockTime(pendingPreview.expires_at) || "soon"}</strong>
                    </p>
                    {pendingPreview.trust && <TrustBadgePanel trust={pendingPreview.trust} compact />}
                    {!trustOk && (
                      <div role="alert" className="rounded-xl bg-rose-100/90 border border-rose-300 p-2.5 text-[11px] text-rose-900 font-medium">
                        Checkout blocked: all 6 mandatory Trust Layer checks must pass (no FAIL or UNKNOWN).
                      </div>
                    )}
                    {pendingPreview.requires_high_value_confirm && (
                      <label className="flex items-start gap-2 rounded-xl bg-amber-100/90 border border-amber-300 p-2.5 text-[11px] text-amber-950 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={highValueChecked}
                          onChange={(e) => setHighValueChecked(e.target.checked)}
                          className="mt-0.5 accent-orange-600"
                        />
                        <span>
                          <strong>High-value check (&gt; ₹2,000):</strong> I explicitly confirm placing this ₹
                          {pendingPreview.total_amount} order.
                        </span>
                      </label>
                    )}
                    <button
                      onClick={handlePlaceOrder}
                      disabled={
                        busy ||
                        !trustOk ||
                        (pendingPreview.requires_high_value_confirm && !highValueChecked)
                      }
                      className="w-full rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white font-semibold py-2.5 text-xs transition inline-flex items-center justify-center gap-1.5 shadow-xs"
                    >
                      {busy ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <CheckCircle2 className="h-3.5 w-3.5" />
                      )}
                      {busy
                        ? "Placing..."
                        : !trustOk
                        ? "Blocked by Safety Checks"
                        : `Confirm & Pay ₹${pendingPreview.total_amount}`}
                    </button>
                  </div>
                );
              })()
            ) : (
              <div className="space-y-2">
                {cart.trust && cart.trust.overall_status !== "PASS" && (
                  <TrustBadgePanel trust={cart.trust} compact />
                )}
                {cart.exceeds_default_budget && cart.default_budget !== null && (
                  <label className="flex items-start gap-2 rounded-xl bg-amber-50 border border-amber-200 p-2.5 text-[11px] text-amber-950 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={overBudgetChecked}
                      onChange={(e) => setOverBudgetChecked(e.target.checked)}
                      className="mt-0.5 accent-orange-600"
                    />
                    <span>
                      <strong>Exceeds default budget (₹{cart.default_budget}):</strong>{" "}
                      Allow previewing this ₹{cart.total_amount} order as a one-time override.
                    </span>
                  </label>
                )}
                <button
                  onClick={handlePreview}
                  disabled={busy || Boolean(cart.exceeds_default_budget && !overBudgetChecked)}
                  className="w-full rounded-2xl bg-orange-600 hover:bg-orange-700 disabled:opacity-60 text-white font-semibold py-3 text-xs shadow-xs transition"
                >
                  {busy ? "Validating safety rules..." : "Preview & Confirm Order"}
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* ORDER TRACKING — ACTIVE VS HISTORY */}
      <div className="rounded-3xl border border-stone-200/90 bg-white p-5 shadow-xs space-y-4">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-xl bg-emerald-50 border border-emerald-200/70 text-emerald-700 flex items-center justify-center">
              <Truck className="h-4 w-4" />
            </div>
            <div>
              <h3 className="font-bold text-sm text-stone-900">Orders &amp; Tracking</h3>
              <p className="text-[11px] text-stone-500 tabular-nums">
                {activeOrders.length} active · {historyOrders.length} completed
              </p>
            </div>
          </div>
          {onRefreshOrders && (
            <button
              type="button"
              onClick={onRefreshOrders}
              aria-label="Refresh orders"
              className="rounded-lg p-1.5 text-stone-400 hover:text-stone-900 hover:bg-stone-100 transition"
              title="Refresh live order status"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
          )}
        </div>

        <div className="grid grid-cols-2 gap-1 rounded-xl bg-stone-100 p-1 text-xs font-semibold">
          <button
            type="button"
            onClick={() => setOrderTab("active")}
            className={`rounded-lg py-1.5 transition tabular-nums ${
              orderTab === "active"
                ? "bg-white text-stone-900 shadow-2xs"
                : "text-stone-500 hover:text-stone-800"
            }`}
          >
            Active ({activeOrders.length})
          </button>
          <button
            type="button"
            onClick={() => setOrderTab("history")}
            className={`rounded-lg py-1.5 transition tabular-nums ${
              orderTab === "history"
                ? "bg-white text-stone-900 shadow-2xs"
                : "text-stone-500 hover:text-stone-800"
            }`}
          >
            History ({historyOrders.length})
          </button>
        </div>

        {displayedOrders.length === 0 ? (
          <p className="text-xs text-stone-500 rounded-2xl bg-[#FAF8F5] border border-dashed border-stone-200 p-5 text-center">
            {orderTab === "active"
              ? "No active orders right now."
              : "No delivered or cancelled orders yet."}
          </p>
        ) : (
          <div className="space-y-3">
            {displayedOrders.map((ord) => {
              const stageIdx = ORDER_STAGES.indexOf(ord.status);
              const isCancelled = ord.status === "CANCELLED";
              const isDelivered = ord.status === "DELIVERED";
              const canCancel = ord.status === "PLACED" || ord.status === "ACCEPTED";
              const eventTimeByStage = new Map<string, string>();
              ord.events.forEach((ev) => {
                const t = formatClockTime(ev.created_at);
                if (t) eventTimeByStage.set(ev.status, t);
              });

              return (
                <div
                  key={ord.id}
                  className="rounded-2xl border border-stone-200 bg-[#FAF8F5]/60 p-3.5 space-y-3"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-xs font-bold text-stone-900 truncate">
                        {ord.restaurant_name}
                      </p>
                      <p className="text-[10.5px] text-stone-500 font-mono truncate mt-0.5" title={ord.id}>
                        ID: {ord.id}
                      </p>
                      <p className="text-[11px] text-stone-600 tabular-nums mt-0.5">
                        {formatOrderDateTime(ord.created_at) || ""} ·{" "}
                        <strong>₹{ord.total_amount}</strong> · {formatEta(ord.eta_minutes)}
                      </p>
                    </div>
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold shrink-0 ${
                        isCancelled
                          ? "bg-rose-100 text-rose-800"
                          : isDelivered
                          ? "bg-emerald-100 text-emerald-800"
                          : "bg-orange-100 text-orange-800"
                      }`}
                    >
                      {ord.status.replaceAll("_", " ")}
                    </span>
                  </div>

                  {/* Selected Delivery Address Snapshot */}
                  {ord.delivery_address && (
                    <div className="rounded-xl bg-white border border-stone-200/80 px-2.5 py-2 text-[11px] text-stone-600">
                      <p className="font-semibold text-stone-800 flex items-center gap-1">
                        <MapPin className="h-3 w-3 text-orange-600" />
                        {ord.delivery_address.label || "Delivery Address"}
                        {ord.delivery_address.full_name
                          ? ` · ${ord.delivery_address.full_name}`
                          : ""}
                      </p>
                      <p className="mt-0.5 leading-snug">
                        {formatFullAddress(ord.delivery_address)}
                      </p>
                      {ord.delivery_address.phone && (
                        <p className="text-[10.5px] text-stone-500 mt-0.5">
                          Phone: {ord.delivery_address.phone}
                        </p>
                      )}
                      {ord.delivery_address.delivery_instructions && (
                        <p className="text-[10.5px] italic text-stone-500 mt-0.5">
                          Note: {ord.delivery_address.delivery_instructions}
                        </p>
                      )}
                    </div>
                  )}

                  {/* Vertical 5-Stage Timeline */}
                  {!isCancelled ? (
                    <ol className="space-y-1.5 pl-0.5">
                      {ORDER_STAGES.map((st, idx) => {
                        const completed = idx < stageIdx || (isDelivered && idx === stageIdx);
                        const current = idx === stageIdx && !isDelivered;
                        const ts = eventTimeByStage.get(st);
                        return (
                          <li key={st} className="flex items-center justify-between gap-2 text-[11px]">
                            <span className="inline-flex items-center gap-2">
                              <span
                                className={`h-2.5 w-2.5 rounded-full shrink-0 ${
                                  completed
                                    ? "bg-emerald-600"
                                    : current
                                    ? "bg-orange-500 ring-4 ring-orange-100"
                                    : "bg-stone-200"
                                }`}
                              />
                              <span
                                className={
                                  completed
                                    ? "text-stone-700 font-medium"
                                    : current
                                    ? "text-stone-950 font-bold"
                                    : "text-stone-400"
                                }
                              >
                                {STAGE_LABELS[idx]}
                              </span>
                            </span>
                            {ts && (
                              <span className="text-[10px] text-stone-400 tabular-nums">{ts}</span>
                            )}
                          </li>
                        );
                      })}
                    </ol>
                  ) : (
                    <div className="rounded-xl bg-rose-50 border border-rose-200/80 px-2.5 py-1.5 text-[11px] text-rose-800">
                      Order cancelled
                      {eventTimeByStage.get("CANCELLED")
                        ? ` at ${eventTimeByStage.get("CANCELLED")}`
                        : ""}
                      .
                    </div>
                  )}

                  <div className="text-[11px] text-stone-500 border-t border-stone-200/70 pt-2 space-y-0.5">
                    {ord.items.map((it) => (
                      <div key={it.dish_id} className="flex justify-between gap-2">
                        <span className="truncate">
                          {it.quantity}× {it.dish_name}
                        </span>
                        <span className="tabular-nums shrink-0">₹{it.line_total}</span>
                      </div>
                    ))}
                    <div className="flex justify-between gap-2 text-[10.5px] text-stone-400 pt-1">
                      <span>Subtotal ₹{ord.subtotal} + Delivery ₹{ord.delivery_fee}</span>
                      <span className="font-semibold text-stone-700 tabular-nums">Total ₹{ord.total_amount}</span>
                    </div>
                  </div>

                  <div className="flex gap-2">
                    {!isCancelled && !isDelivered && (
                      <button
                        onClick={() => handleAdvance(ord.id)}
                        disabled={busyOrderId === ord.id}
                        className="flex-1 rounded-xl bg-stone-900 hover:bg-stone-800 disabled:opacity-50 text-white text-[11px] font-semibold py-2 inline-flex items-center justify-center gap-1 transition"
                      >
                        {busyOrderId === ord.id ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : stageIdx === 3 ? (
                          <CheckCircle2 className="h-3 w-3" />
                        ) : (
                          <Package className="h-3 w-3" />
                        )}
                        {busyOrderId === ord.id ? "Updating..." : "Simulate Next Stage"}
                      </button>
                    )}
                    {canCancel && (
                      <button
                        onClick={() => handleCancel(ord.id)}
                        disabled={busyOrderId === ord.id}
                        className="rounded-xl border border-rose-200 bg-white text-rose-700 hover:bg-rose-50 disabled:opacity-50 text-[11px] font-semibold px-3 py-2 inline-flex items-center gap-1 transition"
                      >
                        <XCircle className="h-3 w-3" />
                        Cancel
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {orders.length > 0 && orders[0].events.length > 0 && (
          <div className="rounded-2xl bg-[#FAF8F5] border border-stone-200/70 p-3 text-[11px] text-stone-600 space-y-1">
            <div className="font-semibold text-stone-700 flex items-center gap-1.5">
              <ShieldAlert className="h-3.5 w-3.5 text-orange-600" />
              Latest Order Audit Log
            </div>
            {orders[0].events.slice(-4).map((ev, i) => (
              <div key={i} className="flex items-start justify-between gap-2 text-[10.5px]">
                <span className="font-semibold text-stone-700 shrink-0">{ev.status}</span>
                <span className="truncate text-stone-500 flex-1">{ev.note}</span>
                <span className="text-[10px] text-stone-400 tabular-nums shrink-0">
                  {formatClockTime(ev.created_at) || ""}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
