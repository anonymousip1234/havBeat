import Link from "next/link";
import { Compass, RefreshCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import type { GoalWithStats } from "@/lib/api/types";

import { GoalCard } from "./GoalCard";

/** Presentational list. All state arrives as props; the query lives in `useGoalsQuery`. */
export function GoalsList({
  goals,
  isLoading = false,
  errorMessage = null,
  onRetry,
}: {
  goals: GoalWithStats[] | null;
  isLoading?: boolean;
  errorMessage?: string | null;
  onRetry?: () => void;
}) {
  if (isLoading) {
    return (
      <div className="space-y-3">
        <Skeleton className="h-28 w-full" />
        <Skeleton className="h-28 w-full" />
      </div>
    );
  }

  if (errorMessage) {
    return (
      <div className="space-y-3 rounded-lg border border-destructive/30 bg-destructive/5 p-5">
        <p className="text-sm">Your goals could not be loaded. {errorMessage}</p>
        {onRetry ? (
          <Button size="sm" variant="outline" onClick={onRetry}>
            <RefreshCw /> Try again
          </Button>
        ) : null}
      </div>
    );
  }

  if (!goals || goals.length === 0) {
    return (
      <EmptyState
        icon={<Compass className="h-7 w-7" />}
        title="You haven't created a goal yet"
        description="A goal is a direction; the daily actions under it are what actually get scored. Start with one."
        action={
          <Button variant="momentum" asChild>
            <Link href="/goals/new">Create your first goal</Link>
          </Button>
        }
      />
    );
  }

  return (
    <div className="space-y-3">
      {goals.map((goal) => (
        <GoalCard key={goal.id} goal={goal} />
      ))}
    </div>
  );
}
