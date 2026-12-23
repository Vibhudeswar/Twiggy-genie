"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  LogOut,
  MapPin,
  ShieldCheck,
  ShoppingBag,
  SlidersHorizontal,
  Sparkles,
  Store,
  UtensilsCrossed,
} from "lucide-react";
import { AuthModal } from "@/components/AuthModal";
import { CartAndOrdersPanel } from "@/components/CartAndOrdersPanel";
import { GenieChatPanel } from "@/components/GenieChatPanel";
import { ProfileDrawer } from "@/components/ProfileDrawer";
import { RestaurantBrowser } from "@/components/RestaurantBrowser";
import { api } from "@/lib/api";
import type { Address, Cart, Order, OrderPreview, UserMe, UserProfile } from "@/lib/types";

const TOKEN_STORAGE_KEY = "twiggy_genie_token";

function syncDefaultAddressId(list: Address[], currentId: string | null) {
  if (currentId && list.some((a) => a.id === currentId)) return currentId;
  const def = list.find((a) => a.is_default) || list[0];
  return def ? def.id : null;
}

export default function HomePage() {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<UserMe | null>(null);
  const [cart, setCart] = useState<Cart | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [pendingPreview, setPendingPreview] = useState<OrderPreview | null>(null);
  const [activeTab, setActiveTab] = useState<"chat" | "browse">("chat");
  const [authOpen, setAuthOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [drawerSection, setDrawerSection] = useState<"guardrails" | "addresses">("guardrails");
  const [selectedAddressId, setSelectedAddressId] = useState<string | null>(null);

  const openDrawer = (section: "guardrails" | "addresses") => {
    setDrawerSection(section);
    setProfileOpen(true);
  };

  const hydrateSession = useCallback(async (jwt: string) => {
    try {
      const [me, cartData, orderList] = await Promise.all([
        api.getMe(jwt),
        api.getCart(jwt),
        api.listOrders(jwt),
      ]);
      setToken(jwt);
      setUser(me);
      setCart(cartData);
      setOrders(orderList);
      setPendingPreview(null);
      setSelectedAddressId(syncDefaultAddressId(me.addresses, null));
      setAuthOpen(false);
      localStorage.setItem(TOKEN_STORAGE_KEY, jwt);
    } catch {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
      setToken(null);
      setUser(null);
      setAuthOpen(true);
    }
  }, []);

  useEffect(() => {
    const saved = localStorage.getItem(TOKEN_STORAGE_KEY);
    if (saved) {
      hydrateSession(saved);
    } else {
      setAuthOpen(true);
    }
  }, [hydrateSession]);

  const handleLogout = () => {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
    setCart(null);
    setOrders([]);
    setPendingPreview(null);
    setAuthOpen(true);
  };

  const handleProfileSaved = async (updated: UserProfile) => {
    setUser((prev) => (prev ? { ...prev, profile: updated } : prev));
    setPendingPreview(null);
    if (token) {
      try {
        const refreshedCart = await api.getCart(token, { addressId: selectedAddressId });
        setCart(refreshedCart);
      } catch {
        // Keep current view if background refresh fails transiently
      }
    }
  };

  const handleAddressesChanged = async (addresses: Address[]) => {
    const nextAddrId = syncDefaultAddressId(addresses, selectedAddressId);
    setUser((prev) => (prev ? { ...prev, addresses } : prev));
    setSelectedAddressId(nextAddrId);
    setPendingPreview(null);
    if (token) {
      try {
        const refreshedCart = await api.getCart(token, { addressId: nextAddrId });
        setCart(refreshedCart);
      } catch {
        // Keep current view if background refresh fails transiently
      }
    }
  };

  const handleSelectAddress = async (addressId: string) => {
    setSelectedAddressId(addressId);
    setPendingPreview(null);
    if (token) {
      try {
        const refreshedCart = await api.getCart(token, { addressId });
        setCart(refreshedCart);
      } catch {
        // Leave existing cart visible if transient error occurs
      }
    }
  };

  const handleRefreshOrders = async () => {
    if (!token) return;
    try {
      const latest = await api.listOrders(token);
      setOrders(latest);
    } catch {
      // Ignore transient refresh failure
    }
  };

  const handleOrderPlaced = (order: Order) => {
    setOrders((prev) => [order, ...prev.filter((o) => o.id !== order.id)]);
  };

  const handleOrderUpdated = (order: Order) => {
    setOrders((prev) => prev.map((o) => (o.id === order.id ? order : o)));
  };

  const cartItemCount = cart?.items.reduce((sum, it) => sum + it.quantity, 0) ?? 0;

  return (
    <div className="min-h-screen flex flex-col bg-[#FAF8F5]">
      {/* Refined sticky header */}
      <header className="sticky top-0 z-30 border-b border-stone-200/80 bg-white/85 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-3">
          {/* Brand mark */}
          <div className="flex items-center gap-3 min-w-0">
            <div className="h-9 w-9 rounded-xl bg-orange-600 text-white flex items-center justify-center shadow-xs shrink-0">
              <UtensilsCrossed className="h-4.5 w-4.5" />
            </div>
            <div className="flex items-center gap-2 min-w-0">
              <span className="font-bold text-[17px] tracking-tight text-stone-900 truncate">
                Twiggy Genie
              </span>
              <span className="hidden md:inline-flex items-center gap-1 rounded-full border border-orange-200 bg-orange-50 text-orange-800 px-2 py-0.5 text-[10px] font-semibold tracking-wide uppercase shrink-0">
                <ShieldCheck className="h-3 w-3 text-orange-600" />
                MCP
              </span>
            </div>
          </div>

          {user && (
            <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
              {/* Active guardrails trigger */}
              <button
                onClick={() => openDrawer("guardrails")}
                className="inline-flex items-center gap-1.5 sm:gap-2 rounded-full border border-stone-200 bg-stone-50/80 hover:bg-white hover:border-orange-300 px-2.5 sm:px-3.5 py-1.5 text-xs font-medium text-stone-800 transition max-w-[180px] sm:max-w-none overflow-hidden shadow-2xs"
                aria-label="Edit dietary, allergen, city, budget, and delivery address settings"
              >
                <MapPin className="h-3.5 w-3.5 text-orange-600 shrink-0" />
                <span className="truncate font-medium">{user.profile.default_city}</span>
                <span className="text-stone-300 shrink-0">·</span>
                <span className="capitalize font-semibold text-emerald-700 shrink-0">
                  {user.profile.diet}
                </span>
                {user.profile.allergens.length > 0 && (
                  <>
                    <span className="hidden lg:inline text-stone-300 shrink-0">·</span>
                    <span className="hidden lg:inline text-rose-700 font-semibold truncate max-w-[160px]">
                      No {user.profile.allergens.join(", ")}
                    </span>
                  </>
                )}
                {user.profile.default_budget !== null && (
                  <>
                    <span className="hidden md:inline text-stone-300 shrink-0">·</span>
                    <span className="hidden md:inline text-stone-600 tabular-nums shrink-0">
                      ₹{user.profile.default_budget}
                    </span>
                  </>
                )}
                <SlidersHorizontal className="h-3.5 w-3.5 text-stone-400 ml-0.5 shrink-0" />
              </button>

              {/* Quick cart jump pill on mobile/tablet */}
              <a
                href="#cart-panel"
                className="lg:hidden inline-flex items-center gap-1 rounded-full border border-stone-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-stone-800"
                aria-label={`Jump to cart (${cartItemCount} items)`}
              >
                <ShoppingBag className="h-3.5 w-3.5 text-orange-600" />
                <span className="tabular-nums">{cartItemCount}</span>
              </a>

              <button
                onClick={() => setAuthOpen(true)}
                className="hidden md:inline-flex items-center gap-1.5 rounded-full border border-stone-200 bg-white hover:bg-stone-50 px-3 py-1.5 text-xs font-medium text-stone-700 transition"
              >
                Switch User
              </button>

              <button
                onClick={handleLogout}
                className="rounded-full p-2 text-stone-500 hover:text-rose-600 hover:bg-rose-50 transition shrink-0"
                title="Sign out"
                aria-label="Sign out"
              >
                <LogOut className="h-4 w-4" />
              </button>
            </div>
          )}
        </div>
      </header>

      {/* Main Content */}
      {token && user ? (
        <main className="max-w-7xl w-full mx-auto px-4 sm:px-6 py-5 sm:py-6 flex-1 space-y-5">
          {/* Segmented workspace switcher */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div
              role="tablist"
              aria-label="Workspace mode"
              className="inline-flex items-center rounded-2xl border border-stone-200/90 bg-white p-1 shadow-2xs"
            >
              <button
                role="tab"
                aria-selected={activeTab === "chat"}
                onClick={() => setActiveTab("chat")}
                className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition ${
                  activeTab === "chat"
                    ? "bg-stone-900 text-white shadow-xs"
                    : "text-stone-600 hover:text-stone-900 hover:bg-stone-50"
                }`}
              >
                <Sparkles className="h-4 w-4" />
                <span>Genie Concierge</span>
              </button>
              <button
                role="tab"
                aria-selected={activeTab === "browse"}
                onClick={() => setActiveTab("browse")}
                className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition ${
                  activeTab === "browse"
                    ? "bg-stone-900 text-white shadow-xs"
                    : "text-stone-600 hover:text-stone-900 hover:bg-stone-50"
                }`}
              >
                <Store className="h-4 w-4" />
                <span>Browse Menus</span>
              </button>
            </div>

            <div className="hidden sm:flex items-center gap-2 text-xs text-stone-500">
              <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 border border-emerald-200/80 px-2.5 py-1 text-emerald-800 font-medium">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                Policy Engine Active
              </span>
              {user.addresses.length > 0 ? (
                <button
                  onClick={() => openDrawer("addresses")}
                  className="inline-flex items-center gap-1 text-stone-600 hover:text-orange-700 font-medium transition"
                >
                  <MapPin className="h-3.5 w-3.5 text-orange-600" />
                  Deliver to{" "}
                  <strong className="text-stone-800">
                    {(user.addresses.find((a) => a.id === selectedAddressId) || user.addresses[0]).label}
                  </strong>
                  <span className="text-orange-700 ml-1 text-[11px] underline">Manage</span>
                </button>
              ) : (
                <button
                  onClick={() => openDrawer("addresses")}
                  className="text-orange-700 hover:underline font-medium inline-flex items-center gap-1"
                >
                  <MapPin className="h-3.5 w-3.5" />
                  + Add delivery address
                </button>
              )}
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
            <div className="lg:col-span-8 min-w-0">
              <div className={activeTab === "chat" ? "block" : "hidden"}>
                <GenieChatPanel
                  key={user.id}
                  userId={user.id}
                  token={token}
                  profile={user.profile}
                  cart={cart}
                  pendingPreview={pendingPreview}
                  onCartUpdated={setCart}
                  onPreviewUpdated={setPendingPreview}
                  onOrderPlaced={handleOrderPlaced}
                  onBrowseMenus={() => setActiveTab("browse")}
                />
              </div>
              {activeTab === "browse" && (
                <RestaurantBrowser
                  key={user.id}
                  token={token}
                  profile={user.profile}
                  onCartUpdated={setCart}
                />
              )}
            </div>

            <div id="cart-panel" className="lg:col-span-4 min-w-0 lg:sticky lg:top-20 scroll-mt-20">
              <CartAndOrdersPanel
                token={token}
                cart={cart}
                orders={orders}
                pendingPreview={pendingPreview}
                addresses={user.addresses}
                selectedAddressId={selectedAddressId}
                onSelectAddress={handleSelectAddress}
                onManageAddresses={() => openDrawer("addresses")}
                onCartChange={setCart}
                onPreviewChange={setPendingPreview}
                onOrderPlaced={handleOrderPlaced}
                onOrderUpdated={handleOrderUpdated}
                onRefreshOrders={handleRefreshOrders}
              />
            </div>
          </div>
        </main>
      ) : (
        <div className="flex-1 flex flex-col items-center justify-center p-8 text-center space-y-2">
          <div className="h-11 w-11 rounded-2xl bg-orange-100 text-orange-600 flex items-center justify-center">
            <UtensilsCrossed className="h-5 w-5" />
          </div>
          <p className="text-sm font-medium text-stone-700">Launch Twiggy Genie to begin</p>
          <p className="text-xs text-stone-500">
            Sign in, create an account, or start an isolated Quick Persona session.
          </p>
        </div>
      )}

      <footer className="border-t border-stone-200/70 bg-white/60 mt-auto">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 py-3 flex flex-wrap items-center justify-between gap-2 text-[11px] text-stone-500">
          <span>Twiggy Genie · AI food ordering over Streamable HTTP MCP</span>
          <span>Deterministic safety guardrails · Fail-closed allergens · Explicit confirmation</span>
        </div>
      </footer>

      <AuthModal
        open={authOpen}
        canClose={Boolean(token)}
        onClose={() => setAuthOpen(false)}
        onAuthenticated={hydrateSession}
      />

      <ProfileDrawer
        open={profileOpen}
        initialSection={drawerSection}
        token={token}
        profile={user?.profile || null}
        addresses={user?.addresses || []}
        onClose={() => setProfileOpen(false)}
        onSaved={handleProfileSaved}
        onAddressesChanged={handleAddressesChanged}
      />
    </div>
  );
}
