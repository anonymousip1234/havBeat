import { Minus, TrendingDown, TrendingUp } from "lucide-react";

import type { TrendPoint } from "@/lib/api/types";
import { cn } from "@/lib/utils/cn";
import { formatPercentagePoints, trendLabel, trendTone } from "@/lib/utils/score";

const TONE_CLASSES = {
  growth: "bg-growth/15 text-growth",
  warn: "bg-warn/15 text-warn",
  muted: "bg-muted text-muted-foreground",
} as const;

/**
 * One shared trend indicator for the whole dashboard — a week's, a month's, or an
 * action's trend all render identically, since they all carry the same `TrendPoint`
 * shape. Never renders a bare "+14%": the pp delta is always paired with its
 * IMPROVING/DECLINING/STABLE/INSUFFICIENT_DATA classification, so "insufficient data"
 * can never be mistaken for "stable" (a real, computed 0pp change).
 */
export function TrendBadge({ trend, className }: { trend: TrendPoint; className?: string }) {
  const tone = trendTone(trend.classification);
  const Icon =
    trend.classification === "IMPROVING"
      ? TrendingUp
      : trend.classification === "DECLINING"
        ? TrendingDown
        : Minus;

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium",
        TONE_CLASSES[tone],
        className,
      )}
    >
      <Icon className="h-3.5 w-3.5" aria-hidden />
      <span>{trendLabel(trend.classification)}</span>
      {trend.classification !== "INSUFFICIENT_DATA" ? (
        <span className="tabular-nums">{formatPercentagePoints(trend.delta_percentage_points)}</span>
      ) : null}
    </span>
  );
}
