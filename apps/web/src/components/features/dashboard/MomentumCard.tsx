import Link from "next/link";
import { Flame, RefreshCw } from "lucide-react";

import { GoalProgressRing } from "@/components/features/goals/GoalProgressRing";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import type { MetricsSummary } from "@/lib/api/types";
import { formatPercent, momentumBand, momentumLabel } from "@/lib/utils/score";

/**
 * Momentum across every goal. Presentational: it receives the summary and its own
 * loading/error state as props, and never fetches.
 */
export function MomentumCard({
  summary,
  isLoading = false,
  errorMessage = null,
  onRetry,
}: {
  summary: MetricsSummary | null;
  isLoading?: boolean;
  errorMessage?: string | null;
  onRetry?: () => void;
}) {
  return (
    <Card className="relative overflow-hidden">
      {/* Decorative header glow only — must stay clear of CardContent below it. It used
          to be `-top-24 h-40` (bottom edge ~64px into the card), which put its hard,
          unmasked edge partway through the momentum ring's top arc (the ring starts
          right after the header, ~56-57px in) and read as the ring being clipped/
          overlapped. `h-28` keeps its box within the header, and the mask fades it to
          fully transparent well before even that, so there is no hard seam to land on
          anything, ring or otherwise. */}
      <div className="pointer-events-none absolute inset-x-0 -top-24 h-28 bg-gradient-future opacity-[0.09] [mask-image:linear-gradient(to_bottom,black,transparent)]" />
      <CardHeader className="relative">
        <CardTitle as="h2">Momentum</CardTitle>
      </CardHeader>
      <CardContent className="relative">
        {isLoading ? (
          <div className="flex items-center gap-5">
            <Skeleton className="h-20 w-20 rounded-full" />
            <div className="flex-1 space-y-2">
              <Skeleton className="h-4 w-40" />
              <Skeleton className="h-3 w-56" />
            </div>
          </div>
        ) : errorMessage ? (
          <div className="space-y-3">
            <p className="text-sm text-muted-foreground">
              Momentum could not be loaded. {errorMessage}
            </p>
            {onRetry ? (
              <Button size="sm" variant="outline" onClick={onRetry}>
                <RefreshCw /> Try again
              </Button>
            ) : null}
          </div>
        ) : !summary || summary.goals.length === 0 ? (
          <EmptyState
            title="No momentum to show yet"
            description="Momentum is computed from days you have logged."
            action={
              <Button size="sm" variant="momentum" asChild>
                <Link href="/goals/new">Create your first goal</Link>
              </Button>
            }
          />
        ) : (
          <div className="space-y-5">
            <div className="flex items-center gap-5">
              <GoalProgressRing
                score={summary.overall_average_score}
                size={80}
                label="Overall average score"
              />
              <div>
                <p className="text-lg font-semibold tracking-tight">
                  {momentumLabel(momentumBand(summary.overall_average_score))}
                </p>
                <p className="text-sm text-muted-foreground">
                  Average across {summary.goals.length}{" "}
                  {summary.goals.length === 1 ? "goal" : "goals"} · {summary.period_start} to{" "}
                  {summary.period_end}
                </p>
              </div>
            </div>

            <ul className="divide-y divide-border/60">
              {summary.goals.slice(0, 4).map((goal) => (
                <li key={goal.goal_id} className="flex items-center justify-between gap-3 py-2.5">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">{goal.goal_title}</p>
                    <p className="text-xs text-muted-foreground">
                      {goal.days_with_data === 0
                        ? "No days recorded in this window"
                        : `${goal.days_with_data} day${goal.days_with_data === 1 ? "" : "s"} recorded · ${goal.perfect_days} perfect`}
                    </p>
                  </div>
                  <div className="flex items-center gap-3">
                    {goal.current_streak > 0 ? (
                      <span className="inline-flex items-center gap-1 text-xs font-medium text-growth">
                        <Flame className="h-3.5 w-3.5" />
                        {goal.current_streak}
                      </span>
                    ) : null}
                    <span className="text-sm font-semibold tabular-nums">
                      {formatPercent(goal.average_score)}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
