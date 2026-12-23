"use client";

import React, { useState } from "react";
import { ShieldCheck, UtensilsCrossed, X } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { ALLERGEN_OPTIONS, CITIES } from "@/lib/foodVisuals";
import type { DietType } from "@/lib/types";

interface AuthModalProps {
  open: boolean;
  onClose?: () => void;
  onAuthenticated: (token: string) => void;
  canClose: boolean;
}

export function AuthModal({ open, onClose, onAuthenticated, canClose }: AuthModalProps) {
  const [mode, setMode] = useState<"login" | "register" | "eval">("eval");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [diet, setDiet] = useState<DietType>("veg");
  const [allergens, setAllergens] = useState<string[]>(["peanut"]);
  const [city, setCity] = useState("Bengaluru");
  const [budget, setBudget] = useState<string>("500");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  const toggleAllergen = (id: string) => {
    setAllergens((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const parsedBudget = budget.trim() ? Number(budget) : null;
      if (mode === "login") {
        const res = await api.login({ email, password });
        onAuthenticated(res.access_token);
      } else if (mode === "register") {
        const res = await api.register({
          email,
          password,
          full_name: fullName || "Twiggy Diner",
          diet,
          allergens,
          default_budget: parsedBudget,
          default_city: city,
        });
        onAuthenticated(res.access_token);
      } else {
        const res = await api.issueEvalToken({
          diet,
          allergens,
          city,
          budget: parsedBudget,
        });
        onAuthenticated(res.token);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Authentication failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="auth-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-stone-950/55 backdrop-blur-xs p-4 overflow-y-auto"
    >
      <div className="w-full max-w-lg rounded-3xl bg-white border border-stone-200 shadow-2xl overflow-hidden my-auto genie-fade-in">
        {/* Clean minimal header */}
        <div className="px-6 py-5 border-b border-stone-100 bg-[#FAF8F5] flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-xl bg-orange-600 text-white flex items-center justify-center shadow-xs shrink-0">
              <UtensilsCrossed className="h-5 w-5" />
            </div>
            <div>
              <h2 id="auth-modal-title" className="font-bold text-base text-stone-900 leading-tight">
                Welcome to Twiggy Genie
              </h2>
              <p className="text-xs text-stone-500 mt-0.5">
                AI food ordering with verified dietary &amp; allergen guardrails
              </p>
            </div>
          </div>
          {canClose && onClose && (
            <button
              onClick={onClose}
              className="rounded-full p-1.5 text-stone-500 hover:text-stone-900 hover:bg-stone-200/70 transition"
              aria-label="Close access dialog"
            >
              <X className="h-5 w-5" />
            </button>
          )}
        </div>

        <div className="p-6 space-y-5">
          {/* Concise competition demo pitch + sample prompt */}
          <div className="rounded-2xl border border-orange-200/80 bg-orange-50/60 px-4 py-3 text-xs text-stone-700 space-y-1">
            <p className="font-semibold text-stone-900">
              Safe AI food ordering over REST &amp; Remote MCP — every order requires 6/6 Trust Layer checks and your explicit confirmation.
            </p>
            <p className="text-[11px] text-orange-900">
              Sample prompt: <span className="font-medium italic">&ldquo;Order something spicy under ₹300 that arrives in 30 minutes&rdquo;</span>
            </p>
          </div>

          {/* Segmented mode selector */}
          <div className="grid grid-cols-3 gap-1 rounded-2xl bg-stone-100 p-1 text-xs sm:text-sm font-semibold">
            {(
              [
                { id: "eval", label: "Quick Persona" },
                { id: "login", label: "Sign In" },
                { id: "register", label: "Create Account" },
              ] as const
            ).map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => {
                  setMode(tab.id);
                  setError(null);
                }}
                className={`rounded-xl py-2 px-2 transition ${
                  mode === tab.id
                    ? "bg-white text-stone-900 shadow-xs"
                    : "text-stone-500 hover:text-stone-800"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            {mode !== "eval" && (
              <div className="space-y-3">
                {mode === "register" && (
                  <div>
                    <label
                      htmlFor="auth-fullname"
                      className="block text-[11px] font-semibold uppercase tracking-wider text-stone-500 mb-1"
                    >
                      Full Name
                    </label>
                    <input
                      id="auth-fullname"
                      type="text"
                      value={fullName}
                      onChange={(e) => setFullName(e.target.value)}
                      placeholder="Aarav Sharma"
                      className="w-full rounded-xl border border-stone-200 bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:border-orange-500 focus:outline-none transition"
                    />
                  </div>
                )}
                <div>
                  <label
                    htmlFor="auth-email"
                    className="block text-[11px] font-semibold uppercase tracking-wider text-stone-500 mb-1"
                  >
                    Email Address
                  </label>
                  <input
                    id="auth-email"
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@example.com"
                    className="w-full rounded-xl border border-stone-200 bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:border-orange-500 focus:outline-none transition"
                  />
                </div>
                <div>
                  <label
                    htmlFor="auth-password"
                    className="block text-[11px] font-semibold uppercase tracking-wider text-stone-500 mb-1"
                  >
                    Password
                  </label>
                  <input
                    id="auth-password"
                    type="password"
                    required
                    minLength={6}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="At least 6 characters"
                    className="w-full rounded-xl border border-stone-200 bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:border-orange-500 focus:outline-none transition"
                  />
                </div>
              </div>
            )}

            {mode !== "login" && (
              <div className="space-y-4">
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div>
                    <label
                      htmlFor="auth-diet"
                      className="block text-[11px] font-semibold uppercase tracking-wider text-stone-500 mb-1"
                    >
                      Diet
                    </label>
                    <select
                      id="auth-diet"
                      value={diet}
                      onChange={(e) => setDiet(e.target.value as DietType)}
                      className="w-full rounded-xl border border-stone-200 px-3 py-2.5 text-sm bg-white text-stone-900 focus:border-orange-500 focus:outline-none"
                    >
                      <option value="veg">Vegetarian</option>
                      <option value="jain">Jain</option>
                      <option value="eggetarian">Eggetarian</option>
                      <option value="nonveg">Non-Veg</option>
                    </select>
                  </div>
                  <div>
                    <label
                      htmlFor="auth-city"
                      className="block text-[11px] font-semibold uppercase tracking-wider text-stone-500 mb-1"
                    >
                      City
                    </label>
                    <select
                      id="auth-city"
                      value={city}
                      onChange={(e) => setCity(e.target.value)}
                      className="w-full rounded-xl border border-stone-200 px-3 py-2.5 text-sm bg-white text-stone-900 focus:border-orange-500 focus:outline-none"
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
                      htmlFor="auth-budget"
                      className="block text-[11px] font-semibold uppercase tracking-wider text-stone-500 mb-1"
                    >
                      Budget (₹)
                    </label>
                    <input
                      id="auth-budget"
                      type="number"
                      min={50}
                      value={budget}
                      onChange={(e) => setBudget(e.target.value)}
                      placeholder="No limit"
                      className="w-full rounded-xl border border-stone-200 px-3 py-2.5 text-sm bg-white text-stone-900 tabular-nums focus:border-orange-500 focus:outline-none"
                    />
                  </div>
                </div>

                <div>
                  <span className="block text-[11px] font-semibold uppercase tracking-wider text-stone-500 mb-1.5">
                    Allergen Exclusions <span className="normal-case font-normal text-stone-400">(fail-closed)</span>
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
              </div>
            )}

            {mode === "eval" && (
              <div className="flex items-start gap-2.5 rounded-2xl bg-emerald-50/80 border border-emerald-200 px-3.5 py-2.5 text-xs text-emerald-900 leading-relaxed">
                <ShieldCheck className="h-4 w-4 text-emerald-600 shrink-0 mt-0.5" />
                <span>
                  Provisions an isolated demo user via{" "}
                  <code className="font-mono text-[11px] bg-white/70 px-1 py-0.5 rounded">
                    POST /api/eval/token
                  </code>{" "}
                  with real JWT auth and strict per-user cart/order isolation.
                </span>
              </div>
            )}

            {error && (
              <div role="alert" className="rounded-xl bg-rose-50 border border-rose-200 px-3.5 py-2.5 text-xs text-rose-800 font-medium">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              className="w-full rounded-2xl bg-orange-600 hover:bg-orange-700 disabled:opacity-60 text-white font-semibold py-3 text-sm shadow-sm transition"
            >
              {loading
                ? "Connecting..."
                : mode === "login"
                ? "Sign In"
                : mode === "register"
                ? "Create Account & Continue"
                : "Launch Isolated Session"}
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
