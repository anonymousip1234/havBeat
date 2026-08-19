"use client";

import { useQuery } from "@tanstack/react-query";

import { fetchGoalAnalysisFromBff } from "@/lib/api/browser";
import type { GoalAnalysisDashboard } from "@/lib/api/types";

import { queryKeys } from "./keys";
import { toPanelState } from "./useDashboardData";

/**
 * The Goal Analysis Dashboard for one goal, as a single `PanelState` — see
 * `useDashboardData`'s doc comment for why that shape (loading/error/data, never a
 * silently-coerced default) is the one every panel in this app is built around.
 */
export function useGoalAnalysis(goalId: string) {
  return toPanelState(
    useQuery<GoalAnalysisDashboard>({
      queryKey: queryKeys.goalAnalysis(goalId),
      queryFn: () => fetchGoalAnalysisFromBff(goalId),
    }),
  );
}
