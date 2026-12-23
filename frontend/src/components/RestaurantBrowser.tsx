"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  Clock,
  Info,
  MapPin,
  Plus,
  RotateCcw,
  Search,
  ShieldCheck,
  Star,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { formatEta } from "@/lib/formatters";
import { TrustBadgePanel } from "@/components/TrustBadgePanel";
import { getCuisineVisual, getDishEmoji } from "@/lib/foodVisuals";
import type { Cart, Dish, MenuResponse, Restaurant, UserProfile } from "@/lib/types";

interface RestaurantBrowserProps {
  token: string;
  profile: UserProfile;
  onCartUpdated: (cart: Cart) => void;
}

const CUISINES = [
  "All",
  "South Indian",
  "North Indian",
  "Biryani",
  "Healthy",
  "Street Food",
  "Chinese",
  "Seafood",
  "Desserts",
];

function SpiceMeter({ level }: { level: number }) {
  return (
    <span
      className="inline-flex items-center gap-0.5"
      title={`Spice level ${level} out of 5`}
      aria-label={`Spice level ${level} out of 5`}
    >
      {[1, 2, 3, 4, 5].map((dot) => (
        <span
          key={dot}
          className={`h-1.5 w-1.5 rounded-full ${
            dot <= level
              ? level >= 4
                ? "bg-rose-500"
                : "bg-orange-500"
              : "bg-stone-200"
          }`}
        />
      ))}
    </span>
  );
}

export function RestaurantBrowser({
  token,
  profile,
  onCartUpdated,
}: RestaurantBrowserProps) {
  const [restaurants, setRestaurants] = useState<Restaurant[]>([]);
  const [selectedMenu, setSelectedMenu] = useState<MenuResponse | null>(null);
  const [cuisine, setCuisine] = useState("All");
  const [query, setQuery] = useState("");
  const [maxEta, setMaxEta] = useState<string>("");
  const [maxBudget, setMaxBudget] = useState<string>("");
  const [minRating, setMinRating] = useState<string>("");
  const [dietFilter, setDietFilter] = useState<"all" | "veg" | "jain" | "eggetarian" | "nonveg">("all");
  const [sortBy, setSortBy] = useState<"rating" | "eta" | "delivery_fee" | "price_band">("rating");

  // Menu-level filters & sorting
  const [menuSort, setMenuSort] = useState<"price_asc" | "price_desc" | "rating" | "prep_minutes">("price_asc");
  const [menuMaxPrice, setMenuMaxPrice] = useState<string>("");
  const [menuVegOnly, setMenuVegOnly] = useState(false);
  const [menuJainOnly, setMenuJainOnly] = useState(false);

  const [loading, setLoading] = useState(false);
  const [addingId, setAddingId] = useState<string | null>(null);
  const [justAddedId, setJustAddedId] = useState<string | null>(null);
  const [toast, setToast] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const listReqSeq = useRef(0);
  const menuReqSeq = useRef(0);

  const loadRestaurants = async (overrides?: {
    cuisine?: string;
    query?: string;
    maxEta?: string;
    maxBudget?: string;
    minRating?: string;
    dietFilter?: "all" | "veg" | "jain" | "eggetarian" | "nonveg";
    sortBy?: "rating" | "eta" | "delivery_fee" | "price_band";
  }) => {
    const reqId = ++listReqSeq.current;
    const activeCuisine = overrides?.cuisine ?? cuisine;
    const activeQuery = overrides?.query ?? query;
    const activeMaxEta = overrides?.maxEta ?? maxEta;
    const activeMaxBudget = overrides?.maxBudget ?? maxBudget;
    const activeMinRating = overrides?.minRating ?? minRating;
    const activeDiet = overrides?.dietFilter ?? dietFilter;
    const activeSort = overrides?.sortBy ?? sortBy;
    setLoading(true);
    try {
      const list = await api.searchRestaurants(token, {
        city: profile.default_city,
        cuisine: activeCuisine === "All" ? undefined : activeCuisine,
        query: activeQuery.trim() || undefined,
        diet_filter: activeDiet === "all" ? undefined : activeDiet,
        min_rating: activeMinRating ? Number(activeMinRating) : undefined,
        max_eta: activeMaxEta ? Number(activeMaxEta) : undefined,
        max_budget: activeMaxBudget ? Number(activeMaxBudget) : undefined,
        sort_by: activeSort,
      });
      if (reqId === listReqSeq.current) {
        setRestaurants(list);
      }
    } catch (err) {
      if (reqId === listReqSeq.current) {
        setToast({
          type: "err",
          text: err instanceof ApiError ? err.message : "Failed to load restaurants.",
        });
      }
    } finally {
      if (reqId === listReqSeq.current) {
        setLoading(false);
      }
    }
  };

  const hasFilters = Boolean(
    cuisine !== "All" ||
      query.trim() ||
      maxEta ||
      maxBudget ||
      minRating ||
      dietFilter !== "all" ||
      sortBy !== "rating"
  );
  const resetFilters = () => {
    setCuisine("All");
    setQuery("");
    setMaxEta("");
    setMaxBudget("");
    setMinRating("");
    setDietFilter("all");
    setSortBy("rating");
    setToast(null);
    loadRestaurants({
      cuisine: "All",
      query: "",
      maxEta: "",
      maxBudget: "",
      minRating: "",
      dietFilter: "all",
      sortBy: "rating",
    });
  };

  useEffect(() => {
    setSelectedMenu(null);
    loadRestaurants();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, profile.default_city, profile.diet, JSON.stringify(profile.allergens), cuisine, dietFilter, sortBy]);

  const openMenu = async (
    restaurantId: string,
    opts?: {
      sort_by?: "price_asc" | "price_desc" | "rating" | "prep_minutes";
      max_price?: string;
      veg_only?: boolean;
      jain_only?: boolean;
    }
  ) => {
    const reqId = ++menuReqSeq.current;
    setLoading(true);
    setToast(null);
    const activeSort = opts?.sort_by ?? menuSort;
    const activeMax = opts?.max_price ?? menuMaxPrice;
    const activeVeg = opts?.veg_only ?? menuVegOnly;
    const activeJain = opts?.jain_only ?? menuJainOnly;
    try {
      const menu = await api.getMenu(token, restaurantId, true, {
        sort_by: activeSort,
        max_price: activeMax ? Number(activeMax) : undefined,
        veg_only: activeVeg || undefined,
        jain_only: activeJain || undefined,
      });
      if (reqId === menuReqSeq.current) {
        setSelectedMenu(menu);
      }
    } catch (err) {
      if (reqId === menuReqSeq.current) {
        setToast({
          type: "err",
          text: err instanceof ApiError ? err.message : "Failed to load menu.",
        });
      }
    } finally {
      if (reqId === menuReqSeq.current) {
        setLoading(false);
      }
    }
  };

  const handleAdd = async (dish: Dish) => {
    setAddingId(dish.id);
    setToast(null);
    try {
      const cart = await api.addToCart(token, { dish_id: dish.id, quantity: 1 });
      onCartUpdated(cart);
      setJustAddedId(dish.id);
      setTimeout(() => setJustAddedId((curr) => (curr === dish.id ? null : curr)), 1400);
      setToast({ type: "ok", text: `Added ${dish.name} (₹${dish.price}) to your cart.` });
    } catch (err) {
      setToast({
        type: "err",
        text: err instanceof ApiError ? err.message : "Could not add dish.",
      });
    } finally {
      setAddingId(null);
    }
  };

  return (
    <div className="space-y-4">
      {toast && (
        <div
          role={toast.type === "err" ? "alert" : "status"}
          className={`rounded-2xl px-4 py-2.5 text-xs font-medium flex items-center gap-2 border genie-fade-in ${
            toast.type === "ok"
              ? "bg-emerald-50 border-emerald-200 text-emerald-900"
              : "bg-rose-50 border-rose-200 text-rose-800"
          }`}
        >
          {toast.type === "err" ? (
            <AlertTriangle className="h-4 w-4 shrink-0 text-rose-600" />
          ) : (
            <Check className="h-4 w-4 shrink-0 text-emerald-600" />
          )}
          <span>{toast.text}</span>
        </div>
      )}

      {selectedMenu ? (
        <div className="space-y-4 genie-fade-in">
          <button
            onClick={() => setSelectedMenu(null)}
            className="inline-flex items-center gap-1.5 text-sm font-semibold text-stone-700 hover:text-orange-700 transition"
          >
            <ArrowLeft className="h-4 w-4" />
            Back to {profile.default_city} restaurants
          </button>

          <div className="rounded-3xl border border-stone-200 bg-white overflow-hidden shadow-xs">
            {/* Restaurant Banner */}
            <div
              className={`relative bg-gradient-to-r ${
                getCuisineVisual(selectedMenu.restaurant.cuisine).gradient
              } p-5 sm:p-6 text-white`}
            >
              <div className="absolute inset-0 bg-stone-950/30" aria-hidden="true" />
              <div className="relative flex flex-wrap items-start justify-between gap-4">
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2 text-[11px] uppercase tracking-wider font-semibold text-white/95">
                    <span className="rounded-full bg-black/30 px-2.5 py-0.5">
                      {selectedMenu.restaurant.cuisine}
                    </span>
                    <span className="font-mono">{selectedMenu.restaurant.id}</span>
                    <span
                      className={`rounded-full px-2 py-0.5 ${
                        selectedMenu.restaurant.is_open
                          ? "bg-emerald-500/90 text-white"
                          : "bg-rose-600/90 text-white"
                      }`}
                    >
                      {selectedMenu.restaurant.is_open ? "Open" : "Closed"}
                    </span>
                  </div>
                  <h3 className="text-2xl font-bold tracking-tight">
                    {selectedMenu.restaurant.name}
                  </h3>
                  <div className="flex flex-wrap items-center gap-2 pt-1 text-xs font-medium tabular-nums">
                    <span className="inline-flex items-center gap-1 bg-black/30 px-2.5 py-1 rounded-full">
                      <Star className="h-3.5 w-3.5 fill-amber-300 text-amber-300" />
                      {selectedMenu.restaurant.rating.toFixed(1)}
                    </span>
                    <span className="inline-flex items-center gap-1 bg-black/30 px-2.5 py-1 rounded-full">
                      <Clock className="h-3.5 w-3.5" />
                      {formatEta(selectedMenu.restaurant.estimated_eta_minutes)}
                    </span>
                    <span className="inline-flex items-center gap-1 bg-black/30 px-2.5 py-1 rounded-full">
                      <MapPin className="h-3.5 w-3.5" />
                      {selectedMenu.restaurant.distance_km} km · ₹{selectedMenu.restaurant.delivery_fee} delivery
                    </span>
                  </div>
                </div>

                {selectedMenu.filtered_unsafe_count > 0 && (
                  <div className="rounded-2xl bg-black/35 backdrop-blur-xs border border-white/15 px-3.5 py-2.5 text-xs flex items-center gap-2 max-w-xs">
                    <ShieldCheck className="h-4 w-4 text-emerald-300 shrink-0" />
                    <span>
                      <strong>{selectedMenu.filtered_unsafe_count}</strong> unsafe dish(es) hidden by your{" "}
                      <span className="capitalize">{profile.diet}</span> &amp; allergen rules
                    </span>
                  </div>
                )}
              </div>
            </div>

            {/* Menu sort & filter bar */}
            <div className="px-4 sm:px-5 py-3 border-b border-stone-100 bg-[#FAF8F5] flex flex-wrap items-center gap-2">
              <select
                value={menuSort}
                onChange={(e) => {
                  const val = e.target.value as typeof menuSort;
                  setMenuSort(val);
                  openMenu(selectedMenu.restaurant.id, { sort_by: val });
                }}
                aria-label="Sort dishes"
                className="rounded-xl border border-stone-200 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-800"
              >
                <option value="price_asc">Price: Low to High</option>
                <option value="price_desc">Price: High to Low</option>
                <option value="rating">Top Rated</option>
                <option value="prep_minutes">Fastest Prep</option>
              </select>

              <input
                type="number"
                value={menuMaxPrice}
                onChange={(e) => setMenuMaxPrice(e.target.value)}
                onKeyDown={(e) =>
                  e.key === "Enter" && openMenu(selectedMenu.restaurant.id, { max_price: menuMaxPrice })
                }
                placeholder="Max price ₹"
                aria-label="Maximum dish price"
                className="w-28 rounded-xl border border-stone-200 bg-white px-2.5 py-1.5 text-xs tabular-nums"
              />

              <button
                type="button"
                onClick={() => {
                  const next = !menuVegOnly;
                  setMenuVegOnly(next);
                  openMenu(selectedMenu.restaurant.id, { veg_only: next });
                }}
                aria-pressed={menuVegOnly}
                className={`rounded-full px-3 py-1 text-xs font-semibold border transition ${
                  menuVegOnly
                    ? "bg-emerald-600 text-white border-emerald-600"
                    : "bg-white text-stone-700 border-stone-200 hover:border-stone-400"
                }`}
              >
                Veg only
              </button>

              <button
                type="button"
                onClick={() => {
                  const next = !menuJainOnly;
                  setMenuJainOnly(next);
                  openMenu(selectedMenu.restaurant.id, { jain_only: next });
                }}
                aria-pressed={menuJainOnly}
                className={`rounded-full px-3 py-1 text-xs font-semibold border transition ${
                  menuJainOnly
                    ? "bg-emerald-700 text-white border-emerald-700"
                    : "bg-white text-stone-700 border-stone-200 hover:border-stone-400"
                }`}
              >
                Jain only
              </button>

              <button
                type="button"
                onClick={() => openMenu(selectedMenu.restaurant.id)}
                className="rounded-xl bg-stone-900 hover:bg-stone-800 text-white text-xs font-semibold px-3 py-1.5 transition"
              >
                Apply
              </button>

              <span className="ml-auto hidden sm:inline-flex items-center gap-1 text-[10.5px] text-stone-500">
                <Info className="h-3 w-3" />
                Catalog uses tiered pricing from the official dataset
              </span>
            </div>

            {/* Dish List */}
            <div className="divide-y divide-stone-100">
              {selectedMenu.dishes.length === 0 ? (
                <div className="p-10 text-center space-y-2">
                  <p className="text-sm font-semibold text-stone-800">No safe matching dishes</p>
                  <p className="text-xs text-stone-500">
                    Nothing on this menu meets your active {profile.diet} and allergen rules or menu filters.
                  </p>
                </div>
              ) : (
                selectedMenu.dishes.map((dish) => {
                  const isAdding = addingId === dish.id;
                  const isAdded = justAddedId === dish.id;
                  return (
                    <div
                      key={dish.id}
                      className="p-4 sm:p-5 hover:bg-[#FAF8F5]/70 transition space-y-2"
                    >
                      <div className="flex items-start justify-between gap-3 sm:gap-4">
                        <div className="flex items-start gap-3 min-w-0 flex-1">
                          <div className="h-12 w-12 sm:h-14 sm:w-14 rounded-2xl bg-[#FAF8F5] border border-stone-200/80 flex items-center justify-center text-2xl shrink-0">
                            {getDishEmoji(dish.name, selectedMenu.restaurant.cuisine)}
                          </div>
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span
                                className={`h-2.5 w-2.5 rounded-sm border shrink-0 flex items-center justify-center ${
                                  dish.veg_type === "veg"
                                    ? "border-emerald-600"
                                    : dish.veg_type === "egg"
                                    ? "border-amber-600"
                                    : "border-rose-600"
                                }`}
                                title={dish.veg_type}
                              >
                                <span
                                  className={`h-1.5 w-1.5 rounded-full ${
                                    dish.veg_type === "veg"
                                      ? "bg-emerald-600"
                                      : dish.veg_type === "egg"
                                      ? "bg-amber-500"
                                      : "bg-rose-600"
                                  }`}
                                />
                              </span>
                              <h4 className="font-bold text-sm text-stone-900 truncate">
                                {dish.name}
                              </h4>
                              <span className="text-[10.5px] font-mono text-stone-400">
                                {dish.id}
                              </span>
                              <span className="rounded-full bg-stone-100 text-stone-600 px-2 py-0.5 text-[10px] font-medium capitalize">
                                {dish.veg_type}
                              </span>
                              {dish.jain_friendly && (
                                <span className="rounded-full bg-emerald-50 border border-emerald-200 text-emerald-800 px-2 py-0.5 text-[10px] font-semibold">
                                  Jain
                                </span>
                              )}
                            </div>

                            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mt-1.5 text-xs text-stone-500 tabular-nums">
                              <span className="font-bold text-stone-900 text-[13px]">
                                ₹{dish.price}
                              </span>
                              {typeof dish.total_with_delivery === "number" && (
                                <span className="text-[11px] text-stone-500">
                                  (₹{dish.total_with_delivery} w/ delivery)
                                </span>
                              )}
                              <span
                                className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                                  dish.is_available !== false && selectedMenu.restaurant.is_open
                                    ? "bg-emerald-50 text-emerald-700"
                                    : "bg-rose-50 text-rose-700"
                                }`}
                              >
                                {dish.is_available !== false && selectedMenu.restaurant.is_open
                                  ? "Available"
                                  : "Unavailable"}
                              </span>
                              <span className="inline-flex items-center gap-1 text-stone-600">
                                <Star className="h-3 w-3 fill-amber-400 text-amber-400" />
                                {dish.rating.toFixed(1)}
                              </span>
                              <span className="inline-flex items-center gap-1.5">
                                Spice <SpiceMeter level={dish.spice_level} />
                              </span>
                              <span>
                                {typeof dish.estimated_eta_minutes === "number"
                                  ? `${formatEta(dish.estimated_eta_minutes)} (${dish.prep_minutes}m prep${
                                      typeof dish.travel_minutes === "number"
                                        ? ` + ${dish.travel_minutes}m travel`
                                        : ""
                                    })`
                                  : `Prep ${dish.prep_minutes} min`}
                              </span>
                              <span className="inline-flex items-center gap-1">
                                Allergens:{" "}
                                <strong
                                  className={
                                    dish.allergens && dish.allergens.length > 0
                                      ? "text-stone-700 font-medium"
                                      : dish.allergen_info_verified
                                      ? "text-emerald-700 font-medium"
                                      : "text-amber-700 font-semibold"
                                  }
                                >
                                  {dish.allergens && dish.allergens.length > 0
                                    ? dish.allergens.join(", ")
                                    : dish.allergen_info_verified
                                    ? "None listed"
                                    : "Unverified"}
                                </strong>
                              </span>
                            </div>
                            <p className="text-[11px] text-stone-500 mt-1">
                              {selectedMenu.restaurant.cuisine} · {dish.veg_type}
                              {dish.jain_friendly ? " (Jain-friendly)" : ""} · Spice {dish.spice_level}/5 ·{" "}
                              {dish.allergen_info_verified ? "Verified allergen record" : "Allergen info unverified"}
                            </p>
                          </div>
                        </div>

                        <button
                          onClick={() => handleAdd(dish)}
                          disabled={isAdding || !selectedMenu.restaurant.is_open}
                          aria-label={`Add ${dish.name} to cart`}
                          className={`shrink-0 inline-flex items-center gap-1 rounded-xl text-xs font-semibold px-3.5 py-2 transition shadow-2xs ${
                            isAdded
                              ? "bg-emerald-600 text-white"
                              : "bg-orange-600 hover:bg-orange-700 disabled:opacity-50 text-white"
                          }`}
                        >
                          {isAdded ? (
                            <>
                              <Check className="h-3.5 w-3.5" />
                              Added
                            </>
                          ) : (
                            <>
                              <Plus className="h-3.5 w-3.5" />
                              {isAdding ? "Adding..." : "Add"}
                            </>
                          )}
                        </button>
                      </div>

                      <TrustBadgePanel trust={dish.trust} />
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      ) : (
        <>
          {/* Filter Panel */}
          <div className="rounded-3xl border border-stone-200/90 bg-white p-4 space-y-3 shadow-2xs">
            <div className="flex flex-wrap gap-2">
              <div className="relative flex-1 min-w-[180px]">
                <Search className="h-4 w-4 text-stone-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && loadRestaurants()}
                  placeholder={`Search restaurants, cuisines, or dishes in ${profile.default_city}...`}
                  aria-label="Search restaurants or dishes"
                  className="w-full rounded-xl border border-stone-200 bg-[#FAF8F5] focus:bg-white pl-9 pr-3 py-2 text-sm text-stone-900 placeholder:text-stone-400 focus:border-orange-500 focus:outline-none transition"
                />
              </div>
              <input
                type="number"
                value={maxBudget}
                onChange={(e) => setMaxBudget(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && loadRestaurants()}
                placeholder="Max ₹"
                aria-label="Maximum budget in rupees"
                className="w-24 rounded-xl border border-stone-200 bg-[#FAF8F5] focus:bg-white px-3 py-2 text-sm tabular-nums focus:border-orange-500 focus:outline-none"
              />
              <input
                type="number"
                value={maxEta}
                onChange={(e) => setMaxEta(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && loadRestaurants()}
                placeholder="Max min"
                aria-label="Maximum ETA in minutes"
                className="w-24 rounded-xl border border-stone-200 bg-[#FAF8F5] focus:bg-white px-3 py-2 text-sm tabular-nums focus:border-orange-500 focus:outline-none"
              />
              <select
                value={dietFilter}
                onChange={(e) => setDietFilter(e.target.value as typeof dietFilter)}
                aria-label="Filter by dietary category"
                className="rounded-xl border border-stone-200 bg-[#FAF8F5] px-3 py-2 text-xs font-medium text-stone-800"
              >
                <option value="all">Diet: Profile ({profile.diet})</option>
                <option value="veg">Veg only</option>
                <option value="jain">Jain only</option>
                <option value="eggetarian">Eggetarian</option>
                <option value="nonveg">Non-Veg</option>
              </select>
              <select
                value={minRating}
                onChange={(e) => {
                  const val = e.target.value;
                  setMinRating(val);
                  loadRestaurants({ minRating: val });
                }}
                aria-label="Filter by minimum rating"
                className="rounded-xl border border-stone-200 bg-[#FAF8F5] px-3 py-2 text-xs font-medium text-stone-800"
              >
                <option value="">Rating: Any</option>
                <option value="4">4.0+ stars</option>
                <option value="4.3">4.3+ stars</option>
                <option value="4.5">4.5+ stars</option>
              </select>
              <select
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value as typeof sortBy)}
                aria-label="Sort restaurants"
                className="rounded-xl border border-stone-200 bg-[#FAF8F5] px-3 py-2 text-xs font-medium text-stone-800"
              >
                <option value="rating">Sort: Rating</option>
                <option value="eta">Sort: Fastest Delivery</option>
                <option value="delivery_fee">Sort: Lowest Fee</option>
                <option value="price_band">Sort: Price Band</option>
              </select>
              <button
                onClick={() => loadRestaurants()}
                className="rounded-xl bg-stone-900 hover:bg-stone-800 text-white text-xs font-semibold px-4 py-2 transition"
              >
                Apply
              </button>
              {hasFilters && (
                <button
                  onClick={resetFilters}
                  className="rounded-xl border border-stone-200 hover:bg-stone-100 text-stone-700 text-xs font-semibold px-3 py-2 inline-flex items-center gap-1 transition"
                >
                  <RotateCcw className="h-3 w-3" />
                  Reset
                </button>
              )}
            </div>

            <div className="flex gap-1.5 overflow-x-auto pb-0.5">
              {CUISINES.map((c) => (
                <button
                  key={c}
                  onClick={() => setCuisine(c)}
                  className={`shrink-0 rounded-full px-3 py-1 text-xs font-semibold transition ${
                    cuisine === c
                      ? "bg-orange-600 text-white shadow-2xs"
                      : "bg-stone-100 text-stone-600 hover:bg-stone-200/80 hover:text-stone-900"
                  }`}
                >
                  {c}
                </button>
              ))}
            </div>
          </div>

          {/* Restaurant Grid */}
          {loading ? (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {[1, 2, 3, 4].map((n) => (
                <div
                  key={n}
                  className="rounded-3xl border border-stone-200 bg-white overflow-hidden"
                >
                  <div className="h-24 bg-stone-200/70 animate-pulse" />
                  <div className="p-4 space-y-3">
                    <div className="h-4 w-2/3 bg-stone-200/70 rounded animate-pulse" />
                    <div className="h-3 w-1/3 bg-stone-100 rounded animate-pulse" />
                    <div className="h-3 w-full bg-stone-100 rounded animate-pulse" />
                  </div>
                </div>
              ))}
            </div>
          ) : restaurants.length === 0 ? (
            <div className="rounded-3xl border border-dashed border-stone-300 bg-white p-10 text-center space-y-3">
              <div className="h-11 w-11 rounded-2xl bg-stone-100 text-stone-400 flex items-center justify-center mx-auto">
                <Search className="h-5 w-5" />
              </div>
              <div className="space-y-1">
                <p className="text-sm font-bold text-stone-900">No matching restaurants found</p>
                <p className="text-xs text-stone-500 max-w-sm mx-auto">
                  No open restaurants in {profile.default_city} matched your filters and{" "}
                  <span className="capitalize">{profile.diet}</span> / allergen rules. Try broadening your cuisine, budget, or ETA.
                </p>
              </div>
              {hasFilters && (
                <button
                  onClick={resetFilters}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-stone-900 hover:bg-stone-800 text-white text-xs font-semibold px-4 py-2 transition"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  Clear All Filters
                </button>
              )}
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {restaurants.map((r) => {
                const vis = getCuisineVisual(r.cuisine);
                return (
                  <button
                    key={r.id}
                    onClick={() => {
                      setMenuSort("price_asc");
                      setMenuMaxPrice("");
                      setMenuVegOnly(false);
                      setMenuJainOnly(false);
                      openMenu(r.id, { sort_by: "price_asc", max_price: "", veg_only: false, jain_only: false });
                    }}
                    className="flex flex-col h-full text-left rounded-3xl border border-stone-200/90 bg-white overflow-hidden hover:border-orange-300 hover:shadow-md transition group"
                  >
                    <div
                      className={`relative h-24 bg-gradient-to-r ${vis.gradient} p-4 flex items-end justify-between text-white`}
                    >
                      <div className="absolute inset-0 bg-stone-950/15" aria-hidden="true" />
                      <div className="relative flex items-center gap-1.5">
                        <span className="rounded-full bg-black/30 backdrop-blur-xs px-2.5 py-0.5 text-[11px] font-semibold">
                          {r.cuisine}
                        </span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                            r.is_open ? "bg-emerald-500/90" : "bg-rose-600/90"
                          }`}
                        >
                          {r.is_open ? "Open" : "Closed"}
                        </span>
                      </div>
                      <span className="relative text-3xl group-hover:scale-110 transition">
                        {vis.emoji}
                      </span>
                    </div>

                    <div className="p-4 flex flex-col flex-1 justify-between gap-3">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <h4 className="font-bold text-stone-900 text-[15px] leading-snug truncate">
                            {r.name}
                          </h4>
                          <p className="text-[11px] text-stone-500 mt-0.5 font-mono">
                            {r.id} · {r.open_hours} · {r.distance_km} km
                          </p>
                        </div>
                        <span className="inline-flex items-center gap-1 rounded-xl bg-emerald-50 border border-emerald-200/70 text-emerald-800 px-2 py-1 text-xs font-bold tabular-nums shrink-0">
                          <Star className="h-3 w-3 fill-emerald-600 text-emerald-600" />
                          {r.rating.toFixed(1)}
                        </span>
                      </div>

                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-3 border-t border-stone-100 text-xs text-stone-600 tabular-nums">
                        <span className="inline-flex items-center gap-1 font-semibold text-stone-900">
                          <Clock className="h-3.5 w-3.5 text-orange-600" />
                          {formatEta(r.estimated_eta_minutes)}
                        </span>
                        {r.prep_minutes ? (
                          <span className="text-[11px] text-stone-500">
                            Prep {r.prep_minutes}m
                          </span>
                        ) : null}
                        <span>₹{r.delivery_fee} fee</span>
                        {r.matching_dish_count !== undefined && r.matching_dish_count !== null && (
                          <span className="ml-auto inline-flex items-center gap-1 text-emerald-700 font-semibold text-[11px]">
                            <ShieldCheck className="h-3 w-3" />
                            {r.matching_dish_count} safe
                          </span>
                        )}
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
}
