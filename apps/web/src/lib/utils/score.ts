/**
 * Score formatting shared by every score-shaped UI element (the progress ring, momentum
 * card, goal cards).
 *
 * `null` always means "nothing eligible" (see `docs/database.md`'s absence-vs-zero rule) and
 * must never be coerced into `0` — every function here returns `null`/"—" rather than 0/"0%"
 * for it, and callers must not paper over that distinction.
 */

import type { TrendClassification } from "@/lib/api/types";

export type MomentumBand = "strong" | "building" | "low" | null;

/** Accepts both wire shapes a score can arrive in — see `@/lib/api/types`. */
export function parseScore(score: string | number | null | undefined): number | null {
  if (score === null || score === undefined) return null;
  const value = typeof score === "number" ? score : Number(score);
  return Number.isFinite(value) ? value : null;
}

export function momentumBand(score: string | number | null | undefined): MomentumBand {
  const value = parseScore(score);
  if (value === null) return null;
  if (value >= 0.8) return "strong";
  if (value >= 0.5) return "building";
  return "low";
}

export function momentumLabel(band: MomentumBand): string {
  switch (band) {
    case "strong":
      return "Strong momentum";
    case "building":
      return "Building momentum";
    case "low":
      return "Momentum is slipping";
    default:
      return "No momentum yet";
  }
}

export function formatPercent(score: string | number | null | undefined): string {
  const value = parseScore(score);
  return value === null ? "—" : `${Math.round(value * 100)}%`;
}

/**
 * The Goal Analysis Dashboard's Daily Action Score (DAS) — a signed momentum figure
 * (+3, -2, ...), never a percentage. Unlike `parseScore`, this does **not** multiply by
 * 100: the API already returns DAS in its own units. One decimal place survives the
 * round-trip so a partial-credit day (e.g. a half-completed quantified action) doesn't
 * silently disappear into a misleading whole number.
 */
export function formatMomentum(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const parsed = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(parsed)) return "—";
  const rounded = Math.round(parsed * 10) / 10;
  const sign = rounded > 0 ? "+" : "";
  const text = Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
  return `${sign}${text}`;
}

/**
 * A percentage-**point** delta (already in pp units from the API, e.g. "14.00" means
 * "+14 percentage points") — deliberately labelled "pp", never "%", so it can never be
 * misread as a relative-percentage figure. See METRICS CONTRACT §18-19.
 */
export function formatPercentagePoints(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const parsed = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(parsed)) return "—";
  const rounded = Math.round(parsed);
  const sign = rounded > 0 ? "+" : "";
  return `${sign}${rounded} pp`;
}

/** Human label for `TrendClassification` — the vocabulary is uppercase on the wire
 * (matching the backend's `ActionTrendClassification`) but sentence case in the UI. */
export function trendLabel(classification: TrendClassification): string {
  switch (classification) {
    case "IMPROVING":
      return "Improving";
    case "DECLINING":
      return "Declining";
    case "STABLE":
      return "Stable";
    default:
      return "Not enough data yet";
  }
}

/** Which design-token color communicates each trend classification. */
export function trendTone(classification: TrendClassification): "growth" | "warn" | "muted" {
  switch (classification) {
    case "IMPROVING":
      return "growth";
    case "DECLINING":
      return "warn";
    default:
      return "muted";
  }
}
