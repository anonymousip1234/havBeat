import Link from "next/link";
import { Circle, CircleCheck, CircleSlash, MinusCircle, RefreshCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import type { TodayPayload } from "@/lib/api/types";
import { formatLongDate } from "@/lib/utils/dates";

/**
 * What today asks of you, and what you have already recorded.
 *
 * Unlogged is shown as "not recorded yet" rather than as a failure: the backend only counts a
 * missing log as zero once the day has elapsed, and the UI should not pass judgement earlier
 * than the scoring rules do.
 */
export function TodaysActionsList({
  today,
  isLoading = false,
  errorMessage = null,
  onRetry,
}: {
  today: TodayPayload | null;
  isLoading?: boolean;
  errorMessage?: string | null;
  onRetry?: () => void;
}) {
  return (
    <Card>
      <CardHeader className="flex-row items-baseline justify-between space-y-0">
        <CardTitle as="h2">Today</CardTitle>
        {today ? (
          <span className="text-xs text-muted-foreground">{formatLongDate(today.local_date)}</span>
        ) : null}
      </CardHeader>
      <CardContent>
        {isLoading ? (
          <div className="space-y-3">
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-2/3" />
          </div>
        ) : errorMessage ? (
          <div className="space-y-3">
            <p className="text-sm text-muted-foreground">
              Today&apos;s actions could not be loaded. {errorMessage}
            </p>
            {onRetry ? (
              <Button size="sm" variant="outline" onClick={onRetry}>
                <RefreshCw /> Try again
              </Button>
            ) : null}
          </div>
        ) : !today || today.actions.length === 0 ? (
          <EmptyState
            title="Nothing is due today"
            description="Actions appear here once a goal has at least one daily action that has started."
            action={
              <Button size="sm" variant="momentum" asChild>
                <Link href="/goals">Review your goals</Link>
              </Button>
            }
          />
        ) : (
          <ul className="space-y-2">
            {today.actions.map(({ action, goal_title, log }) => (
              <li
                key={action.id}
                className="flex items-center gap-3 rounded-md border border-border/60 px-3 py-2.5"
              >
                <StatusIcon status={log?.status ?? null} />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium">{action.title}</p>
                  <p className="truncate text-xs text-muted-foreground">
                    {goal_title}
                    {action.target_quantity
                      ? ` · target ${Number(action.target_quantity)}${action.unit ? ` ${action.unit}` : ""}`
                      : ""}
                  </p>
                </div>
                <span className="shrink-0 text-xs text-muted-foreground">
                  {log ? statusLabel(log.status) : "Not recorded yet"}
                </span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
      {today && today.actions.length > 0 ? (
        <div className="px-5 pb-5">
          <Button variant="subtle" size="sm" asChild>
            <Link href="/check-in">Open daily check-in</Link>
          </Button>
        </div>
      ) : null}
    </Card>
  );
}

function statusLabel(status: string): string {
  switch (status) {
    case "completed":
      return "Completed";
    case "partial":
      return "Partial";
    case "skipped":
      return "Skipped";
    default:
      return "Recorded";
  }
}

function StatusIcon({ status }: { status: string | null }) {
  const className = "h-5 w-5 shrink-0";
  switch (status) {
    case "completed":
      return <CircleCheck className={`${className} text-growth`} aria-hidden />;
    case "partial":
      return <MinusCircle className={`${className} text-momentum`} aria-hidden />;
    case "skipped":
      return <CircleSlash className={`${className} text-muted-foreground`} aria-hidden />;
    default:
      return <Circle className={`${className} text-muted-foreground/60`} aria-hidden />;
  }
}
