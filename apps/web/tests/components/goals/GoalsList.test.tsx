import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { GoalsList } from "@/components/features/goals/GoalsList";
import type { GoalWithStats } from "@/lib/api/types";

const goal: GoalWithStats = {
  id: "g1",
  user_id: "u1",
  title: "Read every day",
  description: "Ten minutes, every evening.",
  status: "active",
  start_date: "2026-08-10",
  target_date: null,
  created_at: "2026-08-10T08:00:00Z",
  updated_at: "2026-08-10T08:00:00Z",
  action_count: 2,
  latest_daily_score: 0.25,
  latest_score_date: "2026-08-17",
};

describe("GoalsList", () => {
  it("states plainly that no goal exists rather than showing an example", () => {
    render(<GoalsList goals={[]} />);

    expect(screen.getByText("You haven't created a goal yet")).toBeInTheDocument();
    // The honesty rule: nothing that could be mistaken for a real goal.
    expect(screen.queryByText(/read every day/i)).not.toBeInTheDocument();
  });

  it("renders a goal with its real rollups", () => {
    render(<GoalsList goals={[goal]} />);

    expect(screen.getByText("Read every day")).toBeInTheDocument();
    expect(screen.getByText("active")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
    expect(screen.getByText("25%")).toBeInTheDocument();
  });

  it("shows a goal that has never been scored as 'not yet', never as 0%", () => {
    render(
      <GoalsList
        goals={[{ ...goal, latest_daily_score: null, latest_score_date: null, action_count: 0 }]}
      />,
    );

    expect(screen.getByText("not yet")).toBeInTheDocument();
    expect(screen.queryByText("0%")).not.toBeInTheDocument();
    // The ring renders an em dash for an undefined score.
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.getByLabelText(/no data/i)).toBeInTheDocument();
  });

  it("offers a retry when the list failed to load", () => {
    const onRetry = vi.fn();
    render(<GoalsList goals={null} errorMessage="Service unavailable." onRetry={onRetry} />);

    expect(screen.getByText(/your goals could not be loaded/i)).toBeInTheDocument();
    screen.getByRole("button", { name: /try again/i }).click();
    expect(onRetry).toHaveBeenCalledOnce();
  });
});
