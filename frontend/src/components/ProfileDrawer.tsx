"use client";

import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  MapPin,
  Pencil,
  Plus,
  ShieldAlert,
  Star,
  Trash2,
  X,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { formatFullAddress } from "@/lib/formatters";
import { ALLERGEN_OPTIONS, CITIES } from "@/lib/foodVisuals";
import type { Address, DietType, UserProfile } from "@/lib/types";

interface ProfileDrawerProps {
  open: boolean;
  initialSection?: "guardrails" | "addresses";
  token: string | null;
  profile: UserProfile | null;
  addresses: Address[];
  onClose: () => void;
  onSaved: (updated: UserProfile) => void;
  onAddressesChanged: (addresses: Address[]) => void;
}

const DIET_CARDS: { id: DietType; label: string; desc: string }[] = [
  { id: "veg", label: "Vegetarian", desc: "Plant & dairy only" },
  { id: "jain", label: "Jain", desc: "Explicitly Jain-marked" },
  { id: "eggetarian", label: "Eggetarian", desc: "Veg + egg dishes" },
  { id: "nonveg", label: "Non-Veg", desc: "All protein types" },
];

const ADDRESS_LABELS = ["Home", "Work", "Other"] as const;

interface AddrFormState {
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
  is_default: boolean;
}

const emptyForm = (city: string): AddrFormState => ({
  label: "Home",
  full_name: "",
  phone: "",
  house_number: "",
  building: "",
  street: "",
  area: "",
  city,
  state: "",
  pin_code: "",
  delivery_instructions: "",
  is_default: true,
});

export function ProfileDrawer({
  open,
  initialSection = "guardrails",
  token,
  profile,
  addresses,
  onClose,
  onSaved,
  onAddressesChanged,
}: ProfileDrawerProps) {
  const [tab, setTab] = useState<"guardrails" | "addresses">(initialSection);
  const [diet, setDiet] = useState<DietType>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [city, setCity] = useState("Bengaluru");
  const [budget, setBudget] = useState("");
  const [saving, setSaving] = useState(false);
  const [savedBanner, setSavedBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Full Address Form state
  const [showAddrForm, setShowAddrForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [addrForm, setAddrForm] = useState<AddrFormState>(emptyForm("Bengaluru"));
  const [addrBusy, setAddrBusy] = useState(false);

  useEffect(() => {
    if (profile && open) {
      setTab(initialSection);
      setDiet(profile.diet);
      setAllergens(profile.allergens || []);
      setCity(profile.default_city || "Bengaluru");
      setBudget(profile.default_budget ? String(profile.default_budget) : "");
      setSavedBanner(null);
      setError(null);
      setShowAddrForm(false);
      setEditingId(null);
      setAddrForm(emptyForm(profile.default_city || "Bengaluru"));
    }
  }, [profile, open, initialSection]);

  if (!open || !profile || !token) return null;

  const toggleAllergen = (id: string) => {
    setAllergens((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setSavedBanner(null);
    setError(null);
    try {
      const updated = await api.updateProfile(token, {
        diet,
        allergens,
        default_city: city,
        default_budget: budget.trim() ? Number(budget) : null,
      });
      onSaved(updated);
      setSavedBanner("Guardrails saved and synced with your cart.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save profile.");
    } finally {
      setSaving(false);
    }
  };

  const startNewAddress = () => {
    setEditingId(null);
    setAddrForm(emptyForm(city));
    setError(null);
    setSavedBanner(null);
    setShowAddrForm(true);
  };

  const startEditAddress = (addr: Address) => {
    setEditingId(addr.id);
    setAddrForm({
      label: ADDRESS_LABELS.includes(addr.label as (typeof ADDRESS_LABELS)[number])
        ? addr.label
        : "Other",
      full_name: addr.full_name || "",
      phone: addr.phone || "",
      house_number: addr.house_number || "",
      building: addr.building || "",
      street: addr.street || "",
      area: addr.area || "",
      city: addr.city || city,
      state: addr.state || "",
      pin_code: addr.pin_code || "",
      delivery_instructions: addr.delivery_instructions || "",
      is_default: addr.is_default,
    });
    setError(null);
    setSavedBanner(null);
    setShowAddrForm(true);
  };

  const handleSaveAddress = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSavedBanner(null);

    if (
      !addrForm.full_name.trim() ||
      !addrForm.phone.trim() ||
      !addrForm.house_number.trim() ||
      !addrForm.street.trim() ||
      !addrForm.area.trim() ||
      !addrForm.city.trim() ||
      !addrForm.state.trim() ||
      !addrForm.pin_code.trim()
    ) {
      setError("Please fill all required address fields (marked with *).");
      return;
    }

    setAddrBusy(true);
    try {
      if (editingId) {
        await api.updateAddress(token, editingId, addrForm);
        setSavedBanner("Delivery address updated.");
      } else {
        await api.createAddress(token, addrForm);
        setSavedBanner("New delivery address saved.");
      }
      const updatedList = await api.listAddresses(token);
      onAddressesChanged(updatedList);
      setShowAddrForm(false);
      setEditingId(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save address.");
    } finally {
      setAddrBusy(false);
    }
  };

  const handleSetDefault = async (id: string) => {
    setAddrBusy(true);
    setError(null);
    setSavedBanner(null);
    try {
      await api.setDefaultAddress(token, id);
      const updatedList = await api.listAddresses(token);
      onAddressesChanged(updatedList);
      setSavedBanner("Default delivery address updated.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not set default address.");
    } finally {
      setAddrBusy(false);
    }
  };

  const handleDeleteAddress = async (id: string) => {
    setAddrBusy(true);
    setError(null);
    setSavedBanner(null);
    try {
      await api.deleteAddress(token, id);
      const updatedList = await api.listAddresses(token);
      onAddressesChanged(updatedList);
      setSavedBanner("Address deleted.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not delete address.");
    } finally {
      setAddrBusy(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="profile-drawer-title"
      className="fixed inset-0 z-50 flex justify-end bg-stone-950/50 backdrop-blur-xs"
    >
      <div className="w-full max-w-lg bg-white h-full shadow-2xl border-l border-stone-200 flex flex-col">
        <div className="px-6 py-4 border-b border-stone-100 bg-[#FAF8F5] flex items-center justify-between gap-2">
          <div>
            <h3 id="profile-drawer-title" className="font-bold text-base text-stone-900">
              Account, Guardrails &amp; Addresses
            </h3>
            <p className="text-xs text-stone-500 mt-0.5">
              Enforced deterministically across Genie AI, REST &amp; MCP
            </p>
          </div>
          <button
            onClick={onClose}
            className="rounded-full p-1.5 text-stone-500 hover:text-stone-900 hover:bg-stone-200/70 transition"
            aria-label="Close settings drawer"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Section Switcher */}
        <div className="px-6 pt-4">
          <div className="grid grid-cols-2 gap-1 rounded-2xl bg-stone-100 p-1 text-xs font-semibold">
            <button
              type="button"
              onClick={() => {
                setTab("guardrails");
                setError(null);
              }}
              className={`rounded-xl py-2 transition ${
                tab === "guardrails" ? "bg-white text-stone-900 shadow-xs" : "text-stone-500 hover:text-stone-800"
              }`}
            >
              Safety Guardrails
            </button>
            <button
              type="button"
              onClick={() => {
                setTab("addresses");
                setError(null);
              }}
              className={`rounded-xl py-2 transition inline-flex items-center justify-center gap-1.5 ${
                tab === "addresses" ? "bg-white text-stone-900 shadow-xs" : "text-stone-500 hover:text-stone-800"
              }`}
            >
              <MapPin className="h-3.5 w-3.5 text-orange-600" />
              Delivery Addresses ({addresses.length})
            </button>
          </div>
        </div>

        <div className="p-6 space-y-4 flex-1 overflow-y-auto">
          {savedBanner && (
            <div
              role="status"
              className="rounded-xl bg-emerald-50 border border-emerald-200 px-3.5 py-2.5 text-xs text-emerald-900 font-medium flex items-center gap-2 genie-fade-in"
            >
              <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
              {savedBanner}
            </div>
          )}

          {error && (
            <div
              role="alert"
              className="rounded-xl bg-rose-50 border border-rose-200 px-3.5 py-2.5 text-xs text-rose-800 font-medium"
            >
              {error}
            </div>
          )}

          {tab === "guardrails" ? (
            <form onSubmit={handleSaveProfile} className="space-y-5">
              <div>
                <span className="block text-[11px] font-semibold uppercase tracking-wider text-stone-500 mb-2">
                  Dietary Preference
                </span>
                <div className="grid grid-cols-2 gap-2">
                  {DIET_CARDS.map((d) => (
                    <button
                      key={d.id}
                      type="button"
                      onClick={() => setDiet(d.id)}
                      aria-pressed={diet === d.id}
                      className={`rounded-2xl border px-3.5 py-2.5 text-left transition ${
                        diet === d.id
                          ? "border-orange-600 bg-orange-50/80 text-orange-950 shadow-2xs"
                          : "border-stone-200 bg-white text-stone-700 hover:border-stone-300"
                      }`}
                    >
                      <p className="text-sm font-semibold">{d.label}</p>
                      <p className="text-[11px] text-stone-500 mt-0.5">{d.desc}</p>
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <span className="block text-[11px] font-semibold uppercase tracking-wider text-stone-500 mb-2">
                  Allergen Exclusions
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {ALLERGEN_OPTIONS.map((a) => {
                    const active = allergens.includes(a.id);
                    return (
                      <button
                        key={a.id}
                        type="button"
                        onClick={() => toggleAllergen(a.id)}
                        aria-pressed={active}
                        className={`rounded-full px-3 py-1.5 text-xs font-semibold border transition ${
                          active
                            ? "bg-rose-600 text-white border-rose-600 shadow-2xs"
                            : "bg-stone-50 text-stone-700 border-stone-200 hover:border-stone-400"
                        }`}
                      >
                        {a.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label
                    htmlFor="profile-city"
                    className="block text-[11px] font-semibold uppercase tracking-wider text-stone-500 mb-1.5"
                  >
                    Default City
                  </label>
                  <select
                    id="profile-city"
                    value={city}
                    onChange={(e) => setCity(e.target.value)}
                    className="w-full rounded-xl border border-stone-200 px-3 py-2.5 text-sm bg-white text-stone-900"
                  >
                    {CITIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label
                    htmlFor="profile-budget"
                    className="block text-[11px] font-semibold uppercase tracking-wider text-stone-500 mb-1.5"
                  >
                    Default Budget (₹)
                  </label>
                  <input
                    id="profile-budget"
                    type="number"
                    min={50}
                    value={budget}
                    onChange={(e) => setBudget(e.target.value)}
                    placeholder="No limit"
                    className="w-full rounded-xl border border-stone-200 px-3 py-2.5 text-sm bg-white text-stone-900 tabular-nums"
                  />
                </div>
              </div>

              <div className="rounded-2xl bg-amber-50/80 border border-amber-200 p-3.5 text-xs text-amber-950 flex gap-2.5 leading-relaxed">
                <ShieldAlert className="h-4 w-4 text-amber-700 shrink-0 mt-0.5" />
                <span>
                  Dishes missing verified allergen metadata fail closed when any allergen is excluded. Orders above ₹2,000 require a second explicit confirmation. Lowering budget or changing city invalidates pending previews automatically.
                </span>
              </div>

              <button
                type="submit"
                disabled={saving}
                className="w-full rounded-2xl bg-orange-600 hover:bg-orange-700 disabled:opacity-60 text-white font-semibold py-3 text-sm shadow-xs transition"
              >
                {saving ? "Saving..." : "Save Guardrails"}
              </button>
            </form>
          ) : (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <p className="text-xs text-stone-600">
                  Manage your saved delivery addresses for checkout.
                </p>
                {!showAddrForm && (
                  <button
                    type="button"
                    onClick={startNewAddress}
                    className="inline-flex items-center gap-1 rounded-xl bg-stone-900 hover:bg-stone-800 text-white px-3 py-1.5 text-xs font-semibold transition"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    Add Address
                  </button>
                )}
              </div>

              {showAddrForm && (
                <form
                  onSubmit={handleSaveAddress}
                  className="rounded-2xl border border-stone-200 bg-[#FAF8F5] p-4 space-y-3 genie-fade-in"
                >
                  <div className="flex items-center justify-between">
                    <h4 className="text-xs font-bold uppercase tracking-wider text-stone-700">
                      {editingId ? "Edit Address" : "New Delivery Address"}
                    </h4>
                    <button
                      type="button"
                      onClick={() => {
                        setShowAddrForm(false);
                        setEditingId(null);
                      }}
                      className="text-xs text-stone-500 hover:text-stone-900"
                    >
                      Cancel
                    </button>
                  </div>

                  {/* Address Label */}
                  <div className="flex gap-1.5">
                    {ADDRESS_LABELS.map((lbl) => (
                      <button
                        key={lbl}
                        type="button"
                        onClick={() => setAddrForm((f) => ({ ...f, label: lbl }))}
                        className={`rounded-full px-3.5 py-1 text-xs font-semibold border transition ${
                          addrForm.label === lbl
                            ? "bg-orange-600 text-white border-orange-600"
                            : "bg-white text-stone-700 border-stone-200 hover:border-stone-400"
                        }`}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                    <input
                      type="text"
                      required
                      value={addrForm.full_name}
                      onChange={(e) => setAddrForm((f) => ({ ...f, full_name: e.target.value }))}
                      placeholder="Full name *"
                      aria-label="Full name"
                      className="rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs"
                    />
                    <input
                      type="tel"
                      required
                      value={addrForm.phone}
                      onChange={(e) => setAddrForm((f) => ({ ...f, phone: e.target.value }))}
                      placeholder="Phone number *"
                      aria-label="Phone number"
                      className="rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs"
                    />
                    <input
                      type="text"
                      required
                      value={addrForm.house_number}
                      onChange={(e) => setAddrForm((f) => ({ ...f, house_number: e.target.value }))}
                      placeholder="House / Flat No. *"
                      aria-label="House or flat number"
                      className="rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs"
                    />
                    <input
                      type="text"
                      value={addrForm.building}
                      onChange={(e) => setAddrForm((f) => ({ ...f, building: e.target.value }))}
                      placeholder="Building / Apartment"
                      aria-label="Building or apartment"
                      className="rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs"
                    />
                  </div>

                  <input
                    type="text"
                    required
                    value={addrForm.street}
                    onChange={(e) => setAddrForm((f) => ({ ...f, street: e.target.value }))}
                    placeholder="Street / Road *"
                    aria-label="Street"
                    className="w-full rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs"
                  />

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                    <input
                      type="text"
                      required
                      value={addrForm.area}
                      onChange={(e) => setAddrForm((f) => ({ ...f, area: e.target.value }))}
                      placeholder="Area / Locality *"
                      aria-label="Area or locality"
                      className="rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs"
                    />
                    <select
                      value={addrForm.city}
                      onChange={(e) => setAddrForm((f) => ({ ...f, city: e.target.value }))}
                      aria-label="City"
                      className="rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs"
                    >
                      {CITIES.map((c) => (
                        <option key={c} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                    <input
                      type="text"
                      required
                      value={addrForm.state}
                      onChange={(e) => setAddrForm((f) => ({ ...f, state: e.target.value }))}
                      placeholder="State *"
                      aria-label="State"
                      className="rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs"
                    />
                    <input
                      type="text"
                      required
                      value={addrForm.pin_code}
                      onChange={(e) => setAddrForm((f) => ({ ...f, pin_code: e.target.value }))}
                      placeholder="PIN Code *"
                      aria-label="PIN code"
                      className="rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs tabular-nums"
                    />
                  </div>

                  <textarea
                    rows={2}
                    value={addrForm.delivery_instructions}
                    onChange={(e) =>
                      setAddrForm((f) => ({ ...f, delivery_instructions: e.target.value }))
                    }
                    placeholder="Delivery instructions (e.g., gate code, ring bell, leave at reception)"
                    aria-label="Delivery instructions"
                    className="w-full rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs resize-none"
                  />

                  <label className="flex items-center gap-2 text-xs text-stone-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={addrForm.is_default}
                      onChange={(e) => setAddrForm((f) => ({ ...f, is_default: e.target.checked }))}
                      className="accent-orange-600"
                    />
                    Set as default delivery address
                  </label>

                  <button
                    type="submit"
                    disabled={addrBusy}
                    className="w-full rounded-xl bg-orange-600 hover:bg-orange-700 disabled:opacity-60 text-white py-2.5 text-xs font-semibold transition"
                  >
                    {addrBusy ? "Saving..." : editingId ? "Update Address" : "Save Address"}
                  </button>
                </form>
              )}

              {addresses.length === 0 ? (
                <div className="rounded-2xl bg-stone-50 border border-dashed border-stone-200 p-6 text-center text-xs text-stone-500">
                  No delivery addresses saved yet. Add your Home, Work, or Other address above.
                </div>
              ) : (
                <div className="space-y-2.5">
                  {addresses.map((addr) => (
                    <div
                      key={addr.id}
                      className={`rounded-2xl border p-3.5 text-xs space-y-1.5 ${
                        addr.is_default
                          ? "border-emerald-300 bg-emerald-50/40"
                          : "border-stone-200 bg-white"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-bold text-stone-900">{addr.label}</span>
                            {addr.is_default && (
                              <span className="rounded-full bg-emerald-100 text-emerald-800 px-2 py-0.5 text-[9.5px] font-bold">
                                DEFAULT
                              </span>
                            )}
                          </div>
                          {(addr.full_name || addr.phone) && (
                            <p className="text-stone-700 font-medium mt-0.5">
                              {[addr.full_name, addr.phone].filter(Boolean).join(" · ")}
                            </p>
                          )}
                          <p className="text-stone-600 leading-snug mt-0.5">
                            {formatFullAddress(addr)}
                          </p>
                          {addr.delivery_instructions && (
                            <p className="text-[11px] text-stone-500 italic mt-0.5">
                              Note: {addr.delivery_instructions}
                            </p>
                          )}
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2 pt-1.5 border-t border-stone-100">
                        {!addr.is_default && (
                          <button
                            type="button"
                            disabled={addrBusy}
                            onClick={() => handleSetDefault(addr.id)}
                            className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700 hover:underline"
                          >
                            <Star className="h-3 w-3" />
                            Set Default
                          </button>
                        )}
                        <button
                          type="button"
                          disabled={addrBusy}
                          onClick={() => startEditAddress(addr)}
                          className="inline-flex items-center gap-1 text-[11px] font-semibold text-stone-700 hover:text-orange-700"
                        >
                          <Pencil className="h-3 w-3" />
                          Edit
                        </button>
                        <button
                          type="button"
                          disabled={addrBusy}
                          onClick={() => handleDeleteAddress(addr.id)}
                          aria-label={`Delete ${addr.label} address`}
                          className="ml-auto inline-flex items-center gap-1 text-[11px] font-semibold text-rose-600 hover:underline"
                        >
                          <Trash2 className="h-3 w-3" />
                          Delete
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
