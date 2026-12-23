"use client";

import React, { useState } from "react";
import {
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  HelpCircle,
  ShieldAlert,
  ShieldCheck,
  ShieldQuestion,
  XCircle,
} from "lucide-react";
import { formatEta } from "@/lib/formatters";
import type { DishTrustReport, TrustStatus } from "@/lib/types";

interface TrustBadgePanelProps {
  trust?: DishTrustReport | null;
  compact?: boolean;
}

function overallBadge(status: TrustStatus) {
  if (status === "PASS") {
    return {
      cls: "bg-emerald-50 text-emerald-800 border-emerald-200",
      label: "Verified Safe (6/6)",
      Icon: ShieldCheck,
      iconCls: "text-emerald-600",
    };
  }
  if (status === "FAIL") {
    return {
      cls: "bg-rose-50 text-rose-800 border-rose-200",
      label: "Blocked — Check Failed",
      Icon: ShieldAlert,
      iconCls: "text-rose-600",
    };
  }
  return {
    cls: "bg-amber-50 text-amber-900 border-amber-200",
    label: "Blocked — Needs Verification",
    Icon: ShieldQuestion,
    iconCls: "text-amber-600",
  };
}

function checkTileClasses(status: TrustStatus): string {
  if (status === "PASS") return "bg-emerald-50/70 border-emerald-200/80 text-emerald-900";
  if (status === "FAIL") return "bg-rose-50/80 border-rose-200 text-rose-900";
  return "bg-amber-50/80 border-amber-200 text-amber-900";
}

function StatusGlyph({ status }: { status: TrustStatus }) {
  if (status === "PASS") return <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />;
  if (status === "FAIL") return <XCircle className="h-3.5 w-3.5 shrink-0 text-rose-600" />;
  return <HelpCircle className="h-3.5 w-3.5 shrink-0 text-amber-600" />;
}

export function TrustBadgePanel({ trust, compact = false }: TrustBadgePanelProps) {
  const [expanded, setExpanded] = useState(false);
  if (!trust) return null;

  const checks = trust.checks || [];
  const passCount = checks.filter((c) => c.status === "PASS").length;
  const failCount = checks.filter((c) => c.status === "FAIL").length;
  const unknownCount = checks.filter((c) => c.status === "UNKNOWN").length;
  const badge = overallBadge(trust.overall_status);
  const OverallIcon = badge.Icon;
  const hasBreakdown =
    typeof trust.prep_minutes === "number" &&
    typeof trust.travel_minutes === "number";

  return (
    <div
      className={`rounded-2xl border bg-[#FAF8F5]/90 ${
        trust.overall_status === "FAIL"
          ? "border-rose-200"
          : trust.overall_status === "UNKNOWN"
          ? "border-amber-200/90"
          : "border-stone-200/90"
      } ${compact ? "p-2.5 mt-2 space-y-2" : "p-3 mt-2.5 space-y-2.5"}`}
    >
      {/* Top verdict strip */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <span
            className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${badge.cls}`}
            title="Overall backend Trust Layer verdict"
          >
            <OverallIcon className={`h-3.5 w-3.5 ${badge.iconCls}`} />
            {badge.label}
          </span>
          <span className="text-[11px] font-medium text-stone-500 tabular-nums">
            {passCount}/{checks.length} pass
            {failCount > 0 ? ` · ${failCount} fail` : ""}
            {unknownCount > 0 ? ` · ${unknownCount} unknown` : ""}
          </span>
        </div>

        <button
          type="button"
          onClick={() => setExpanded((p) => !p)}
          className="inline-flex items-center gap-1 rounded-lg px-2 py-0.5 text-[11px] font-semibold text-stone-600 hover:text-orange-700 hover:bg-white transition"
          aria-expanded={expanded}
          aria-label={expanded ? "Hide Trust Layer verification details" : "Show Trust Layer verification details"}
        >
          <span>{expanded ? "Hide details" : "Why?"}</span>
          {expanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
        </button>
      </div>

      {/* 6-Check Compact Matrix */}
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-1.5">
        {checks.map((chk) => (
          <div
            key={chk.key}
            title={chk.detail}
            className={`flex items-center justify-between gap-1.5 rounded-xl border px-2 py-1 text-[10.5px] font-medium ${checkTileClasses(
              chk.status
            )}`}
          >
            <span className="inline-flex items-center gap-1 truncate">
              <StatusGlyph status={chk.status} />
              <span className="truncate">{chk.label}</span>
            </span>
            <span className="text-[9.5px] font-bold tracking-wide shrink-0 uppercase">
              {chk.status}
            </span>
          </div>
        ))}
      </div>

      {/* Summary line */}
      <p className="text-[11px] text-stone-600 leading-relaxed">
        {trust.recommendation_reason}
      </p>

      {/* Expanded Backend Evidence Panel */}
      {expanded && (
        <div className="rounded-xl border border-stone-200/80 bg-white p-2.5 space-y-2 genie-fade-in">
          <div className="flex flex-wrap items-center justify-between gap-2 pb-1.5 border-b border-stone-100 text-[10.5px] text-stone-500">
            <span className="font-semibold text-stone-700 uppercase tracking-wider">
              Verification Evidence
            </span>
            <span className="tabular-nums">
              Total: <strong className="text-stone-800">₹{trust.total_with_delivery}</strong>
              {typeof trust.subtotal === "number" && typeof trust.delivery_fee === "number"
                ? ` (₹${trust.subtotal} + ₹${trust.delivery_fee})`
                : ""}
              {" · "}
              {formatEta(trust.estimated_eta_minutes)}
              {hasBreakdown
                ? ` (${trust.prep_minutes}m prep + ${trust.travel_minutes}m travel${
                    typeof trust.dispatch_buffer_minutes === "number"
                      ? ` + ${trust.dispatch_buffer_minutes}m buf`
                      : ""
                  })`
                : ""}
            </span>
          </div>

          {(trust.budget_source === "request" || trust.budget_source === "profile") &&
            typeof trust.effective_budget === "number" && (
              <p className="text-[10.5px] text-stone-500 tabular-nums">
                Active budget ({trust.budget_source === "request" ? "request limit" : "profile default"}):{" "}
                <strong className="text-stone-800">
                  {trust.budget_strict ? "<" : "≤"} ₹{trust.effective_budget}
                </strong>
                {trust.budget_source === "request" && typeof trust.default_budget === "number"
                  ? ` · Profile default: ₹${trust.default_budget}`
                  : ""}
              </p>
            )}

          <div className="space-y-1.5">
            {checks.map((chk) => (
              <div
                key={chk.key}
                className="flex items-start justify-between gap-3 text-[11px] leading-snug"
              >
                <span className="inline-flex items-center gap-1.5 font-semibold text-stone-800 shrink-0 min-w-[88px]">
                  <StatusGlyph status={chk.status} />
                  {chk.label}
                </span>
                <span className="text-stone-600 text-right">{chk.detail}</span>
              </div>
            ))}
          </div>

          <p className="pt-1.5 border-t border-stone-100 text-[10px] text-stone-400">
            Calculated deterministically by backend policy engine — never generated by the AI model. Any{" "}
            <strong className="text-rose-700">FAIL</strong> or <strong className="text-amber-700">UNKNOWN</strong>{" "}
            check blocks checkout.
          </p>
        </div>
      )}
    </div>
  );
}
