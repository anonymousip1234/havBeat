import { apiFetch } from "./client";
import type { MetricsSummary } from "./types";

/** Cross-goal averages, perfect-day counts and streaks over the API's default window. */
export async function getMetricsSummary(): Promise<MetricsSummary> {
  return apiFetch<MetricsSummary>("/metrics/summary");
}
