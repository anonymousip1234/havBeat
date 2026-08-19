"use client";

import { ApiError } from "./errors";
import type {
  AssistantBriefing,
  GoalAnalysisDashboard,
  GoalStatus,
  GoalWithStats,
  MetricsSummary,
  Page,
  TodayPayload,
} from "./types";

/**
 * Browser-side reads, all against our own same-origin `/api/bff/*` routes — never FastAPI
 * directly, because that would mean putting the access token somewhere client-side JS can
 * reach it. These are the `queryFn`s behind every TanStack Query hook in `@/hooks/queries`.
 */

async function bffGet<T>(path: string): Promise<T> {
  const response = await fetch(path);

  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as {
      error?: { code?: string; message?: string; correlation_id?: string | null; details?: unknown };
    } | null;
    throw new ApiError({
      status: response.status,
      code: body?.error?.code ?? "http_error",
      message: body?.error?.message ?? "Request failed.",
      correlationId: body?.error?.correlation_id ?? null,
      details: body?.error?.details,
    });
  }

  return (await response.json()) as T;
}

export function fetchTodayFromBff(): Promise<TodayPayload> {
  return bffGet<TodayPayload>("/api/bff/today");
}

export function fetchMetricsSummaryFromBff(): Promise<MetricsSummary> {
  return bffGet<MetricsSummary>("/api/bff/metrics-summary");
}

export function fetchBriefingFromBff(): Promise<AssistantBriefing> {
  return bffGet<AssistantBriefing>("/api/bff/ai-briefing");
}

export function fetchGoalsFromBff(params: { status?: GoalStatus } = {}): Promise<Page<GoalWithStats>> {
  const suffix = params.status ? `?status=${params.status}` : "";
  return bffGet<Page<GoalWithStats>>(`/api/bff/goals${suffix}`);
}

export function fetchGoalAnalysisFromBff(goalId: string): Promise<GoalAnalysisDashboard> {
  return bffGet<GoalAnalysisDashboard>(`/api/bff/goal-analysis/${goalId}`);
}
