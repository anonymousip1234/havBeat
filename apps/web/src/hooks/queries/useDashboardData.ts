"use client";

import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import {
  fetchBriefingFromBff,
  fetchMetricsSummaryFromBff,
  fetchTodayFromBff,
} from "@/lib/api/browser";
import { ApiError } from "@/lib/api/errors";
import type { AssistantBriefing, MetricsSummary, TodayPayload } from "@/lib/api/types";

import { queryKeys } from "./keys";

/**
 * The dashboard's data, as three **independent** queries.
 *
 * This is the point of the composing hook: it deliberately does not merge the three into one
 * combined status. Momentum, today's actions and the AI briefing each keep their own
 * loading/error state, so a 503 from the assistant cannot take the page down with it. The
 * backend fails closed on the AI path by design; the UI has to honour that instead of treating
 * it as a page-level failure.
 *
 * Error *classification* also happens here, so presentational components receive a plain
 * message and a boolean rather than an `ApiError` they would have to reason about.
 */

export interface PanelState<T> {
  data: T | null;
  isLoading: boolean;
  errorMessage: string | null;
  /** Set only for the AI path: the assistant failed closed (503 `ai_unavailable`/timeout). */
  isUnavailable: boolean;
  refetch: () => void;
}

export function toPanelState<T>(query: UseQueryResult<T>): PanelState<T> {
  const unavailable = query.error instanceof ApiError && query.error.isAiUnavailable;
  return {
    data: query.data ?? null,
    isLoading: query.isPending || (query.isFetching && !query.data),
    errorMessage:
      query.isError && !unavailable
        ? query.error instanceof Error
          ? query.error.message
          : "Unexpected error."
        : null,
    isUnavailable: unavailable,
    refetch: () => void query.refetch(),
  };
}

export function useTodayQuery() {
  return useQuery<TodayPayload>({ queryKey: queryKeys.today, queryFn: fetchTodayFromBff });
}

export function useMetricsSummaryQuery() {
  return useQuery<MetricsSummary>({
    queryKey: queryKeys.metricsSummary,
    queryFn: fetchMetricsSummaryFromBff,
  });
}

export function useAiBriefingQuery() {
  return useQuery<AssistantBriefing>({
    queryKey: queryKeys.aiBriefing,
    queryFn: fetchBriefingFromBff,
    // The assistant is slow and optional. Never block, never auto-hammer, and keep the last
    // good answer for a while rather than re-asking on every visit.
    staleTime: 10 * 60_000,
    gcTime: 30 * 60_000,
  });
}

export interface DashboardData {
  today: PanelState<TodayPayload>;
  momentum: PanelState<MetricsSummary>;
  briefing: PanelState<AssistantBriefing>;
}

export function useDashboardData(): DashboardData {
  return {
    today: toPanelState(useTodayQuery()),
    momentum: toPanelState(useMetricsSummaryQuery()),
    briefing: toPanelState(useAiBriefingQuery()),
  };
}
