import type { Action, MetricsSummary, TodayPayload } from "@/lib/api/types";

/**
 * Fixtures for tests only.
 *
 * They live under `tests/` deliberately: no production code path may import them, because the
 * app must never be able to render invented data.
 */

export const testAction: Action = {
  id: "11111111-1111-1111-1111-111111111111",
  user_id: "u1",
  goal_id: "g1",
  title: "Read 20 pages",
  description: null,
  cadence: "daily",
  weight: "2.00",
  target_quantity: "20.000",
  unit: "pages",
  start_date: "2026-08-10",
  end_date: null,
  is_active: true,
  created_at: "2026-08-10T08:00:00Z",
  updated_at: "2026-08-10T08:00:00Z",
};

export const testToday: TodayPayload = {
  local_date: "2026-08-17",
  actions: [{ action: testAction, goal_id: "g1", goal_title: "Read every day", log: null }],
};

export const testSummary: MetricsSummary = {
  period_start: "2026-07-19",
  period_end: "2026-08-17",
  scoring_algorithm_version: "v1",
  overall_average_score: "0.7500",
  goals: [
    {
      goal_id: "g1",
      goal_title: "Read every day",
      average_score: "0.7500",
      days_with_data: 8,
      perfect_days: 5,
      current_streak: 3,
    },
  ],
};
