import type { MetricFormat, TimeRange } from "./types";

const inr = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const num = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 1 });

/** ₹ in lakh and crore, the way Indian teams read money. */
export function formatValue(value: unknown, format: MetricFormat | undefined, short = false): string {
  if (value === null || value === undefined || value === "") return "–";
  if (typeof value !== "number") return String(value);
  if (format === "percent") return `${(value * 100).toFixed(1)}%`;
  if (format === "inr") {
    const abs = Math.abs(value);
    if (abs >= 1e7) return `₹${(value / 1e7).toFixed(2)} Cr`;
    if (abs >= 1e5) return `₹${(value / 1e5).toFixed(short ? 1 : 2)} L`;
    if (short && abs >= 1e3) return `₹${(value / 1e3).toFixed(0)}k`;
    return `₹${inr.format(value)}`;
  }
  if (short && Math.abs(value) >= 1e5) return `${(value / 1e5).toFixed(1)} L`;
  return num.format(value);
}

export function formatPeriod(value: unknown, grain: string | null): string {
  if (typeof value !== "string") return String(value ?? "");
  const d = new Date(`${value}T00:00:00`);
  if (grain === "month") return d.toLocaleDateString("en-IN", { month: "short", year: "2-digit" });
  if (grain === "quarter") return `Q${Math.floor(d.getMonth() / 3) + 1} ${d.getFullYear()}`;
  if (grain === "year") return String(d.getFullYear());
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

export function describeRange(range: TimeRange | null | undefined): string {
  if (!range) return "all time";
  if (range.preset) return range.preset.replace(/_/g, " ");
  return `${range.start ?? "start"} to ${range.end ?? "end"}`;
}

/** Fixed categorical order (validated default palette, light mode). Never cycled. */
export const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];

/** Metrics where going up is bad news. */
export const LOWER_IS_BETTER = new Set(["cac", "discounts", "discount_rate", "marketing_spend"]);
