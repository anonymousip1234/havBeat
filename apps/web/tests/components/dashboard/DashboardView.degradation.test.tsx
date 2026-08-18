import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";

import { testSummary, testToday } from "../../fixtures";
import { renderWithQuery } from "../../utils";

/**
 * The dashboard degradation contract.
 *
 * The backend fails closed on the AI path: it answers 503 `ai_unavailable` rather than
 * inventing an answer, and guarantees the failed turn changed nothing. The frontend obligation
 * that mirrors it is what this file pins down — an AI failure must be contained to the AI card.
 *
 * Everything below asserts *both halves* of that: the panel degrades, and the other panels are
 * still fully rendered with real data.
 */

const mocks = vi.hoisted(() => ({
  fetchTodayFromBff: vi.fn(),
  fetchMetricsSummaryFromBff: vi.fn(),
  fetchBriefingFromBff: vi.fn(),
}));

vi.mock("@/lib/api/browser", () => mocks);

// Imported after the mock so the hook picks up the mocked module.
const { DashboardView } = await import("@/components/features/dashboard/DashboardView");

describe("DashboardView AI degradation", () => {
  beforeEach(() => {
    mocks.fetchTodayFromBff.mockReset().mockResolvedValue(testToday);
    mocks.fetchMetricsSummaryFromBff.mockReset().mockResolvedValue(testSummary);
    mocks.fetchBriefingFromBff.mockReset();
  });

  it("shows the assistant as unavailable on a 503 while the rest of the dashboard renders", async () => {
    mocks.fetchBriefingFromBff.mockRejectedValue(
      new ApiError({
        status: 503,
        code: "ai_unavailable",
        message: "The assistant failed closed.",
        correlationId: "abc123",
      }),
    );

    renderWithQuery(<DashboardView />);

    // The AI panel degrades, in place, without throwing.
    await waitFor(() =>
      expect(screen.getByText(/assistant is unavailable right now/i)).toBeInTheDocument(),
    );

    // Today's actions: real data, unaffected.
    expect(await screen.findByText("Read 20 pages")).toBeInTheDocument();
    expect(screen.getByText(/not recorded yet/i)).toBeInTheDocument();

    // Momentum: real data, unaffected.
    expect(await screen.findByText(/strong momentum|building momentum/i)).toBeInTheDocument();
    expect(screen.getAllByText("75%").length).toBeGreaterThan(0);

    // And the failure is genuinely local: no route-level error boundary text, and the panel
    // boundary never tripped.
    expect(screen.queryByText(/could not be displayed/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/could not finish loading this page/i)).not.toBeInTheDocument();
  });

  it("keeps the other panels intact when the assistant times out", async () => {
    mocks.fetchBriefingFromBff.mockRejectedValue(
      new ApiError({
        status: 504,
        code: "upstream_timeout",
        message: "The service did not respond in time.",
      }),
    );

    renderWithQuery(<DashboardView />);

    await waitFor(() => expect(screen.getByTestId("ai-insight-panel")).toBeInTheDocument());
    await waitFor(() =>
      expect(screen.getByText(/nothing you have recorded is affected/i)).toBeInTheDocument(),
    );
    expect(await screen.findByText("Read 20 pages")).toBeInTheDocument();
    expect(screen.getAllByText("75%").length).toBeGreaterThan(0);
  });

  it("renders the assistant's answer when the AI call succeeds", async () => {
    mocks.fetchBriefingFromBff.mockResolvedValue({
      answer: "Your reading is steady on weekdays.",
      facts: [{ id: "f1", statement: "Logged on 6 of the last 7 days", source: "get_behavior_patterns" }],
      interpretations: [
        { statement: "Weekdays are your reliable window.", fact_ids: ["f1"], confidence: "medium" },
      ],
      suggestions: [],
      tool_calls: [{ tool_name: "get_behavior_patterns", ok: true }],
      generated_at: "2026-08-17T20:00:00Z",
    });

    renderWithQuery(<DashboardView />);

    expect(await screen.findByText(/your reading is steady on weekdays/i)).toBeInTheDocument();
    expect(screen.getByText(/logged on 6 of the last 7 days/i)).toBeInTheDocument();
    // The fact/interpretation split from the API is preserved rather than flattened.
    expect(screen.getByText(/weekdays are your reliable window/i)).toBeInTheDocument();
    expect(screen.queryByText(/assistant is unavailable/i)).not.toBeInTheDocument();
  });

  it("degrades the today panel alone when only today's data fails", async () => {
    mocks.fetchTodayFromBff.mockRejectedValue(
      new ApiError({ status: 500, code: "internal_error", message: "Boom." }),
    );
    mocks.fetchBriefingFromBff.mockResolvedValue({
      answer: "Nothing alarming.",
      facts: [],
      interpretations: [],
      suggestions: [],
      tool_calls: [],
      generated_at: "2026-08-17T20:00:00Z",
    });

    renderWithQuery(<DashboardView />);

    await waitFor(() =>
      expect(screen.getByText(/today's actions could not be loaded/i)).toBeInTheDocument(),
    );
    // Independence works in both directions.
    expect(await screen.findByText(/nothing alarming/i)).toBeInTheDocument();
    expect(screen.getAllByText("75%").length).toBeGreaterThan(0);
  });
});
