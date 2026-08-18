import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AiInsightPanel } from "@/components/features/dashboard/AiInsightPanel";

describe("AiInsightPanel", () => {
  it("says the assistant is unavailable and reassures about the data", () => {
    render(<AiInsightPanel briefing={null} isUnavailable />);

    expect(screen.getByText(/assistant is unavailable right now/i)).toBeInTheDocument();
    expect(screen.getByText(/nothing you have recorded is affected/i)).toBeInTheDocument();
  });

  it("keeps the retry local to the panel", async () => {
    const onRetry = vi.fn();
    render(<AiInsightPanel briefing={null} isUnavailable onRetry={onRetry} />);

    screen.getByRole("button", { name: /ask again/i }).click();
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it("does not fabricate an answer when there is nothing to report", () => {
    render(<AiInsightPanel briefing={null} />);

    expect(screen.getByText(/needs a few logged days to read from/i)).toBeInTheDocument();
  });

  it("shows interpretations with the fact ids they cite", () => {
    render(
      <AiInsightPanel
        briefing={{
          answer: "Steady overall.",
          facts: [{ id: "f1", statement: "6 of 7 days logged", source: "get_action_history" }],
          interpretations: [
            { statement: "You are consistent midweek.", fact_ids: ["f1"], confidence: "high" },
          ],
          suggestions: [{ statement: "Protect Sunday.", rationale: "It is your weakest day." }],
          tool_calls: [{ tool_name: "get_action_history", ok: true }],
          generated_at: "2026-08-17T20:00:00Z",
        }}
      />,
    );

    expect(screen.getByText("Steady overall.")).toBeInTheDocument();
    expect(screen.getByText(/\[f1 · high confidence\]/)).toBeInTheDocument();
    expect(screen.getByText(/1 data read/)).toBeInTheDocument();
    expect(screen.getByText("It is your weakest day.")).toBeInTheDocument();
  });
});
