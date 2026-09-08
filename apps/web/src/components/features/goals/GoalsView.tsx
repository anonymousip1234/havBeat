"use client";

import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";

import { Alert } from "@/components/ui/alert";
import { PanelBoundary } from "@/components/ui/panel-boundary";
import { useGoalsQuery, useInvalidateGoals } from "@/hooks/queries/useGoalsQuery";
import type { GoalStatus } from "@/lib/api/types";

import { GoalsList } from "./GoalsList";

const FILTERS: { label: string; value: GoalStatus | undefined }[] = [
  { label: "Active", value: "active" },
  { label: "Paused", value: "paused" },
  { label: "Achieved", value: "achieved" },
  { label: "All", value: undefined },
];

/**
 * Goals list orchestration.
 *
 * The create/edit path is a Server Action that redirects back here with `?created=1`. That is
 * the signal to invalidate the cached list — without it, TanStack Query would happily serve the
 * pre-create snapshot it already had.
 */
export function GoalsView() {
  const searchParams = useSearchParams();
  const justCreated = searchParams.get("created") === "1";
  const [status, setStatus] = useState<GoalStatus | undefined>("active");
  const query = useGoalsQuery(status);
  const invalidateGoals = useInvalidateGoals();

  useEffect(() => {
    if (justCreated) invalidateGoals();
    // Runs once per arrival with the flag; `invalidateGoals` is stable per render tree.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [justCreated]);

  return (
    <div className="space-y-5">
      {justCreated ? <Alert>Goal created. It is live from its start date onward.</Alert> : null}

      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter goals by status">
        {FILTERS.map((filter) => {
          const active = filter.value === status;
          return (
            <button
              key={filter.label}
              type="button"
              onClick={() => setStatus(filter.value)}
              aria-pressed={active}
              className={
                active
                  ? "rounded-full bg-momentum/15 px-3 py-1.5 text-xs font-medium text-momentum focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
                  : "rounded-full px-3 py-1.5 text-xs text-muted-foreground hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
              }
            >
              {filter.label}
            </button>
          );
        })}
      </div>

      <PanelBoundary label="Your goals">
        <GoalsList
          goals={query.data?.items ?? null}
          isLoading={query.isPending}
          errorMessage={
            query.isError
              ? query.error instanceof Error
                ? query.error.message
                : "Unexpected error."
              : null
          }
          onRetry={() => void query.refetch()}
        />
      </PanelBoundary>
    </div>
  );
}
