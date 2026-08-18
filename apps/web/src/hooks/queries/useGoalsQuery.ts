"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";

import { fetchGoalsFromBff } from "@/lib/api/browser";
import type { GoalStatus, GoalWithStats, Page } from "@/lib/api/types";

import { queryKeys } from "./keys";

/**
 * Goals list.
 *
 * Loading/error/refetch state is owned here, in the client, even when the page prefetched the
 * same key on the server: a hydrated cache is a head start, not a reason to render server-owned
 * loading states.
 */
export function useGoalsQuery(status?: GoalStatus) {
  return useQuery<Page<GoalWithStats>>({
    queryKey: queryKeys.goals.list(status),
    queryFn: () => fetchGoalsFromBff({ status }),
  });
}

/** Invalidation hook used after a goal Server Action redirects back into a list view. */
export function useInvalidateGoals() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.goals.all });
    void queryClient.invalidateQueries({ queryKey: queryKeys.metricsSummary });
    void queryClient.invalidateQueries({ queryKey: queryKeys.today });
  };
}
