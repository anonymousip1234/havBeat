import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { MomentumCard } from "@/components/features/dashboard/MomentumCard";
import { testSummary } from "../../fixtures";

describe("MomentumCard", () => {
  it("states plainly that there is no momentum yet, with a way to fix that", () => {
    render(<MomentumCard summary={{ ...testSummary, goals: [] }} />);

    expect(screen.getByText("No momentum to show yet")).toBeInTheDocument();
    expect(
      screen.getByText("Momentum is computed from days you have logged."),
    ).toBeInTheDocument();

    const link = screen.getByRole("link", { name: /create your first goal/i });
    expect(link).toBeInTheDocument();
    expect(link).toHaveAttribute("href", "/goals/new");
    // The honesty rule: no fabricated score for a summary with nothing in it.
    expect(screen.queryByText("0%")).not.toBeInTheDocument();
  });

  it("renders real rollups once goals exist", () => {
    render(<MomentumCard summary={testSummary} />);

    expect(screen.queryByText("No momentum to show yet")).not.toBeInTheDocument();
    expect(screen.getAllByText("75%").length).toBeGreaterThan(0);
  });

  it("offers a retry when momentum failed to load", () => {
    const onRetry = vi.fn();
    render(<MomentumCard summary={null} errorMessage="Service unavailable." onRetry={onRetry} />);

    expect(screen.getByText(/momentum could not be loaded/i)).toBeInTheDocument();
    screen.getByRole("button", { name: /try again/i }).click();
    expect(onRetry).toHaveBeenCalledOnce();
  });
});
