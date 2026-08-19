import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type { GoalAnalysisDashboard } from "@/lib/api/types";

import { renderWithQuery } from "../../utils";

/**
 * The Goal Analysis Dashboard's UX contract (Phase H): loading, error, and — the part
 * most worth pinning down — that an "insufficient data" goal never renders a fabricated
 * 0% or 0 momentum. Every assertion below reads through to real component output, not
 * mocked child components, so a regression in any card shows up here.
 */

const mocks = vi.hoisted(() => ({
  fetchGoalAnalysisFromBff: vi.fn(),
}));

vi.mock("@/lib/api/browser", () => mocks);

const { GoalAnalysisSection } = await import(
  "@/components/features/goal-analysis/GoalAnalysisSection"
);

const FULL_DASHBOARD: GoalAnalysisDashboard = {
  goal_id: "11111111-1111-1111-1111-111111111111",
  goal_title: "Ship the AI feature",
  scoring_algorithm_version: "v1",
  today: {
    local_date: "2026-08-19",
    has_data: true,
    momentum: "3.0000",
    achievement: "0.8000",
    eligible_action_count: 5,
    completed_action_count: 4,
    missed_action_count: 1,
  },
  week: {
    week_start: "2026-08-17",
    week_end: "2026-08-23",
    has_data: true,
    achievement: "0.7800",
    net_action_score: "12.0000",
    trend: {
      current_rate: "0.7800",
      previous_rate: "0.6400",
      delta_percentage_points: "14.00",
      classification: "IMPROVING",
    },
  },
  month: {
    period_kind: "calendar_month",
    period_start: "2026-08-01",
    period_end: "2026-08-31",
    has_data: true,
    achievement: "0.7000",
    net_action_score: "40.0000",
    weeks: [
      { label: "Week 1", week_start: "2026-08-01", week_end: "2026-08-07", achievement: "0.6400" },
      { label: "Week 2", week_start: "2026-08-08", week_end: "2026-08-14", achievement: "0.6800" },
      { label: "Week 3", week_start: "2026-08-15", week_end: "2026-08-21", achievement: "0.7400" },
      { label: "Week 4", week_start: "2026-08-22", week_end: "2026-08-28", achievement: "0.7800" },
    ],
  },
  actions: {
    strongest: {
      action_id: "aaaaaaaa-1111-1111-1111-111111111111",
      title: "AI Learning",
      eligible_count: 7,
      completed_count: 6,
      missed_count: 1,
      completion_rate: "0.9100",
      net_score: "5.0000",
      classification: "IMPROVING",
    },
    weakest: {
      action_id: "bbbbbbbb-2222-2222-2222-222222222222",
      title: "Sleep",
      eligible_count: 7,
      completed_count: 3,
      missed_count: 4,
      completion_rate: "0.5200",
      net_score: "-1.0000",
      classification: "DECLINING",
    },
    items: [
      {
        action_id: "aaaaaaaa-1111-1111-1111-111111111111",
        title: "AI Learning",
        eligible_count: 7,
        completed_count: 6,
        missed_count: 1,
        completion_rate: "0.9100",
        net_score: "5.0000",
        classification: "IMPROVING",
      },
      {
        action_id: "bbbbbbbb-2222-2222-2222-222222222222",
        title: "Sleep",
        eligible_count: 7,
        completed_count: 3,
        missed_count: 4,
        completion_rate: "0.5200",
        net_score: "-1.0000",
        classification: "DECLINING",
      },
    ],
  },
  trend: {
    weeks: [
      { label: "Week 1", week_start: "2026-08-01", week_end: "2026-08-07", achievement: "0.6400" },
      { label: "Week 2", week_start: "2026-08-08", week_end: "2026-08-14", achievement: "0.6800" },
      { label: "Week 3", week_start: "2026-08-15", week_end: "2026-08-21", achievement: "0.7400" },
      { label: "Week 4", week_start: "2026-08-22", week_end: "2026-08-28", achievement: "0.7800" },
    ],
    change: {
      current_rate: "0.7800",
      previous_rate: "0.6400",
      delta_percentage_points: "14.00",
      classification: "IMPROVING",
    },
  },
};

const EMPTY_DASHBOARD: GoalAnalysisDashboard = {
  goal_id: "22222222-2222-2222-2222-222222222222",
  goal_title: "Brand new goal",
  scoring_algorithm_version: "v1",
  today: { local_date: "2026-08-19", has_data: false, momentum: null, achievement: null, eligible_action_count: null, completed_action_count: null, missed_action_count: null },
  week: {
    week_start: "2026-08-17",
    week_end: "2026-08-23",
    has_data: false,
    achievement: null,
    net_action_score: null,
    trend: { current_rate: null, previous_rate: null, delta_percentage_points: null, classification: "INSUFFICIENT_DATA" },
  },
  month: {
    period_kind: "calendar_month",
    period_start: "2026-08-01",
    period_end: "2026-08-31",
    has_data: false,
    achievement: null,
    net_action_score: null,
    weeks: [],
  },
  actions: { strongest: null, weakest: null, items: [] },
  trend: { weeks: [], change: null },
};

describe("GoalAnalysisSection", () => {
  beforeEach(() => {
    mocks.fetchGoalAnalysisFromBff.mockReset();
  });

  it("renders every panel's real numbers once the query resolves", async () => {
    mocks.fetchGoalAnalysisFromBff.mockResolvedValue(FULL_DASHBOARD);

    renderWithQuery(<GoalAnalysisSection goalId="11111111-1111-1111-1111-111111111111" />);

    // TODAY
    expect(await screen.findByText("+3")).toBeInTheDocument();
    expect(screen.getAllByText("80%").length).toBeGreaterThan(0);

    // THIS WEEK (78% also appears as Week 4 in the Trend panel, so allow multiple)
    expect(screen.getAllByText("78%").length).toBeGreaterThan(0);
    expect(screen.getByText("+12")).toBeInTheDocument();
    expect(screen.getAllByText(/improving/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText("+14 pp").length).toBeGreaterThan(0);

    // ACTIONS (each title/rate appears twice: the strongest/weakest highlight, and the list row)
    expect(screen.getAllByText("AI Learning").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Sleep").length).toBeGreaterThan(0);
    expect(screen.getAllByText("91%").length).toBeGreaterThan(0);
    expect(screen.getAllByText("52%").length).toBeGreaterThan(0);

    // TREND
    expect(screen.getAllByText("Week 1").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Week 4").length).toBeGreaterThan(0);
  });

  it("never fabricates a 0% or a 0 momentum for a goal with no data yet", async () => {
    mocks.fetchGoalAnalysisFromBff.mockResolvedValue(EMPTY_DASHBOARD);

    renderWithQuery(<GoalAnalysisSection goalId="22222222-2222-2222-2222-222222222222" />);

    await waitFor(() =>
      expect(
        screen.getByText(/no actions were eligible today yet/i),
      ).toBeInTheDocument(),
    );
    expect(screen.getByText(/no eligible actions have been scored yet this week/i)).toBeInTheDocument();
    expect(screen.getByText(/no eligible actions have been scored yet this month/i)).toBeInTheDocument();
    expect(screen.getByText(/no actions to analyse yet/i)).toBeInTheDocument();
    expect(screen.getByText(/not enough weeks are available yet/i)).toBeInTheDocument();

    // Critically: no fabricated "0%" anywhere on the page.
    expect(screen.queryByText("0%")).not.toBeInTheDocument();
    expect(screen.queryByText(/^0$/)).not.toBeInTheDocument();
    // The week trend badge reads "not enough data", not a fabricated "stable"/"0 pp".
    expect(screen.getByText(/not enough data yet/i)).toBeInTheDocument();
    expect(screen.queryByText("0 pp")).not.toBeInTheDocument();
  });

  it("shows a retry control on failure, which triggers another request on click", async () => {
    mocks.fetchGoalAnalysisFromBff.mockRejectedValue(
      new ApiError({ status: 500, code: "internal_error", message: "Boom." }),
    );

    renderWithQuery(<GoalAnalysisSection goalId="11111111-1111-1111-1111-111111111111" />);

    await waitFor(() =>
      expect(screen.getByText(/goal analysis could not be loaded/i)).toBeInTheDocument(),
    );
    expect(screen.getByText(/boom/i)).toBeInTheDocument();

    const callsBeforeRetry = mocks.fetchGoalAnalysisFromBff.mock.calls.length;
    await userEvent.click(screen.getByRole("button", { name: /try again/i }));

    await waitFor(() =>
      expect(mocks.fetchGoalAnalysisFromBff.mock.calls.length).toBeGreaterThan(callsBeforeRetry),
    );
  });
});
