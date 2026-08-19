/**
 * Score formatting shared by every score-shaped UI element (the progress ring, momentum
 * card, goal cards).
 *
 * `null` always means "nothing eligible" (see `docs/database.md`'s absence-vs-zero rule) and
 * must never be coerced into `0` — every function here returns `null`/"—" rather than 0/"0%"
 * for it, and callers must not paper over that distinction.
 */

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
