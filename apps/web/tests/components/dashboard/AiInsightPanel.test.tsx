import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AiInsightPanel } from "@/components/features/dashboard/AiInsightPanel";

const sampleBriefing = {
  answer: "Steady overall.",
  facts: [],
  interpretations: [],
  suggestions: [],
  tool_calls: [],
  generated_at: "2026-08-17T20:00:00Z",
};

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

describe("AiInsightPanel — long-wait message", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows only the skeleton for the first 5 seconds of loading", () => {
    render(<AiInsightPanel briefing={null} isLoading />);

    expect(screen.queryByText(/still working/i)).not.toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(4_999);
    });
    expect(screen.queryByText(/still working/i)).not.toBeInTheDocument();
  });

  it("shows the long-wait message once loading has run for 5 seconds", () => {
    render(<AiInsightPanel briefing={null} isLoading />);

    act(() => {
      vi.advanceTimersByTime(5_000);
    });
    expect(screen.getByRole("status")).toHaveTextContent(/still working/i);
  });

  it("never shows the long-wait message if loading ends before 5 seconds", () => {
    const { rerender } = render(<AiInsightPanel briefing={null} isLoading />);

    act(() => {
      vi.advanceTimersByTime(3_000);
    });
    rerender(<AiInsightPanel briefing={sampleBriefing} isLoading={false} />);

    act(() => {
      vi.advanceTimersByTime(5_000);
    });
    expect(screen.queryByText(/still working/i)).not.toBeInTheDocument();
  });

  it("hides the long-wait message the instant loading ends, even after it was shown", () => {
    const { rerender } = render(<AiInsightPanel briefing={null} isLoading />);

    act(() => {
      vi.advanceTimersByTime(6_000);
    });
    expect(screen.getByText(/still working/i)).toBeInTheDocument();

    rerender(<AiInsightPanel briefing={sampleBriefing} isLoading={false} />);
    expect(screen.queryByText(/still working/i)).not.toBeInTheDocument();
    expect(screen.getByText("Steady overall.")).toBeInTheDocument();
  });

  it("does not show the long-wait message once the turn resolves to the unavailable state", () => {
    const { rerender } = render(<AiInsightPanel briefing={null} isLoading />);

    act(() => {
      vi.advanceTimersByTime(6_000);
    });
    rerender(<AiInsightPanel briefing={null} isLoading={false} isUnavailable />);

    expect(screen.queryByText(/still working/i)).not.toBeInTheDocument();
    expect(screen.getByText(/assistant is unavailable right now/i)).toBeInTheDocument();
  });

  it("cleans up its timer on unmount without throwing", () => {
    const { unmount } = render(<AiInsightPanel briefing={null} isLoading />);
    unmount();

    expect(() => {
      act(() => {
        vi.advanceTimersByTime(5_000);
      });
    }).not.toThrow();
  });
});
