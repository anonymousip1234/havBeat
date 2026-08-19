import { apiFetch } from "./client";
import type { GoalAnalysisDashboard } from "./types";

/** The Goal Analysis Dashboard for one goal — today/week/month/actions/trend. */
export async function getGoalAnalysis(goalId: string): Promise<GoalAnalysisDashboard> {
  return apiFetch<GoalAnalysisDashboard>(`/goals/${goalId}/dashboard`);
}
