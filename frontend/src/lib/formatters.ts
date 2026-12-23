import type { Address } from "./types";

/** Unambiguous ETA label — never displays a tilde (~) that looks like a minus sign (-). */
export function formatEta(minutes?: number | null): string {
  if (typeof minutes !== "number" || !Number.isFinite(minutes) || minutes <= 0) {
    return "ETA unavailable";
  }
  return `Est. ${Math.round(minutes)} min`;
}

/** Format a human-readable retry wait from backend retry_after_seconds. */
export function formatRetryAfter(seconds?: unknown): string | null {
  if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds <= 0) {
    return null;
  }
  const total = Math.round(seconds);
  if (total < 60) return `${total}s`;
  if (total < 3600) return `${Math.ceil(total / 60)} min`;
  const hrs = Math.floor(total / 3600);
  const mins = Math.round((total % 3600) / 60);
  return mins > 0 ? `${hrs}h ${mins}m` : `${hrs}h`;
}

/** Build a clean multi-part display line from real non-empty address fields. */
export function formatFullAddress(addr?: Partial<Address> | null): string {
  if (!addr) return "";
  const parts: string[] = [];
  if (addr.house_number) parts.push(addr.house_number);
  if (addr.building) parts.push(addr.building);
  if (addr.street) parts.push(addr.street);
  if (addr.area) parts.push(addr.area);
  const cityState = [addr.city, addr.state].filter(Boolean).join(", ");
  if (cityState) parts.push(addr.pin_code ? `${cityState} - ${addr.pin_code}` : cityState);
  else if (addr.pin_code) parts.push(addr.pin_code);
  return parts.join(", ");
}

export function formatOrderDateTime(iso?: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleString([], {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatClockTime(iso?: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
