/** Query keys, in one place so server prefetch and client refetch can never diverge. */
export const queryKeys = {
  goals: {
    all: ["goals"] as const,
    list: (status?: string) => ["goals", "list", status ?? "all"] as const,
  },
  today: ["today"] as const,
  metricsSummary: ["metrics", "summary"] as const,
  aiBriefing: ["ai", "briefing"] as const,
  goalAnalysis: (goalId: string) => ["goals", goalId, "analysis"] as const,
};
