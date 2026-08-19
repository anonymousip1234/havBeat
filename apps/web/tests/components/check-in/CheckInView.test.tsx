import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ActionLogWithMetric } from "@/lib/api/types";

import { testAction, testToday } from "../../fixtures";
import { renderWithQuery } from "../../utils";

/**
 * The daily check-in contract this phase adds:
 *
 * 1. It is *the* check-in — no fabricated score is ever shown, and today's actions are
 *    always the real ones from `/api/bff/today` (the same source the dashboard reads).
 * 2. Before anything has been logged today, any illustrative content is unmistakably
 *    labelled "Example" and phrased hypothetically — never presented as this goal's data.
 * 3. Once the user logs an action, the score shown comes verbatim from the
 *    `POST /action-logs` response — nothing here recomputes it.
 * 4. A failed write can be retried with the *same* idempotency key; a successful one
 *    rotates to a fresh key for the next write.
 */

const mocks = vi.hoisted(() => ({
  fetchTodayFromBff: vi.fn(),
  logActionAction: vi.fn(),
}));

vi.mock("@/lib/api/browser", () => mocks);
vi.mock("@/lib/actions/action-logs", () => ({
  logActionAction: (...args: unknown[]) => mocks.logActionAction(...args),
}));

// Imported after the mocks so the module picks them up.
const { CheckInView } = await import("@/components/features/check-in/CheckInView");

function loggedResult(overrides: Partial<ActionLogWithMetric> = {}): ActionLogWithMetric {
  return {
    log: {
      id: "log-1",
      user_id: "u1",
      action_id: testAction.id,
      goal_id: testAction.goal_id,
      local_date: testToday.local_date,
      logged_at: "2026-08-17T09:00:00Z",
      status: "completed",
      quantity: null,
      completion_ratio: "1.0000",
      note: null,
      superseded_by_id: null,
      created_at: "2026-08-17T09:00:00Z",
    },
    daily_score: "0.6500",
    scoring_algorithm_version: "v1",
    superseded_log_id: null,
    ...overrides,
  };
}

function formDataFromCall(callIndex: number): FormData {
  return mocks.logActionAction.mock.calls[callIndex]![1] as FormData;
}

describe("CheckInView", () => {
  beforeEach(() => {
    mocks.fetchTodayFromBff.mockReset().mockResolvedValue(testToday);
    mocks.logActionAction.mockReset();
  });

  it("explains the check-in and shows only real actions, with example content clearly labelled", async () => {
    renderWithQuery(<CheckInView />);

    expect(await screen.findByText(testAction.title)).toBeInTheDocument();
    expect(screen.getByText(/how this works/i)).toBeInTheDocument();

    // The only percentage on the page pre-check-in is the explicitly-labelled example.
    const example = screen.getByText(/^Example:/).closest("p")!;
    expect(example.textContent).toMatch(/67%/);

    // The real per-goal panel makes no numeric claim before anything is logged.
    expect(screen.getByText(/nothing logged for/i)).toBeInTheDocument();
    expect(screen.queryByText(/today's score for/i)).not.toBeInTheDocument();
  });

  it("shows the real score from the API response after the first check-in, never before", async () => {
    mocks.logActionAction.mockResolvedValue({ status: "success", data: loggedResult() });

    renderWithQuery(<CheckInView />);
    await screen.findByText(testAction.title);

    expect(screen.queryByText(/65%/)).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /completed/i }));

    expect(await screen.findByText(/today's score for/i)).toBeInTheDocument();
    // Appears twice by design: once in the ring itself, once in the caption below it.
    expect(screen.getAllByText(/65%/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/nothing logged for/i)).not.toBeInTheDocument();

    // The write went through the real action-log path with the real action id.
    const submitted = formDataFromCall(0);
    expect(submitted.get("action_id")).toBe(testAction.id);
    expect(submitted.get("status")).toBe("completed");
    expect(submitted.get("idempotency_key")).toBeTruthy();
  });

  it("only offers a quantified Partial log for an action that has a target quantity", async () => {
    const binaryAction = {
      ...testAction,
      id: "22222222-2222-2222-2222-222222222222",
      title: "Meditate",
      target_quantity: null,
      unit: null,
    };
    mocks.fetchTodayFromBff.mockResolvedValue({
      local_date: testToday.local_date,
      actions: [
        { action: testAction, goal_id: testAction.goal_id, goal_title: "Read every day", log: null },
        { action: binaryAction, goal_id: testAction.goal_id, goal_title: "Read every day", log: null },
      ],
    });

    renderWithQuery(<CheckInView />);
    await screen.findByText(testAction.title);

    const quantifiedRow = screen.getByText(testAction.title).closest("li")!;
    expect(within(quantifiedRow).getByRole("button", { name: /^partial$/i })).toBeInTheDocument();
    expect(within(quantifiedRow).getByRole("spinbutton")).toBeInTheDocument();

    const binaryRow = screen.getByText("Meditate").closest("li")!;
    expect(within(binaryRow).queryByRole("button", { name: /^partial$/i })).not.toBeInTheDocument();
    expect(within(binaryRow).queryByRole("spinbutton")).not.toBeInTheDocument();
  });

  it("reuses the same idempotency key on retry after a failure, and rotates it after success", async () => {
    mocks.logActionAction
      .mockResolvedValueOnce({ status: "error", message: "The service did not respond in time." })
      .mockResolvedValueOnce({ status: "success", data: loggedResult() })
      .mockResolvedValueOnce({
        status: "success",
        data: loggedResult({ daily_score: "0.3000" }),
      });

    renderWithQuery(<CheckInView />);
    const row = (await screen.findByText(testAction.title)).closest("li")!;

    await userEvent.click(within(row).getByRole("button", { name: /completed/i }));
    await screen.findByText(/did not respond in time/i);

    await userEvent.click(within(row).getByRole("button", { name: /completed/i }));
    await waitFor(() => expect(mocks.logActionAction).toHaveBeenCalledTimes(2));

    const firstKey = formDataFromCall(0).get("idempotency_key");
    const secondKey = formDataFromCall(1).get("idempotency_key");
    expect(secondKey).toBe(firstKey);

    // A third, later write (a correction) gets a fresh key — never reused after success.
    await screen.findByText(/today's score for/i);
    await userEvent.click(within(row).getByRole("button", { name: /skipped/i }));
    await waitFor(() => expect(mocks.logActionAction).toHaveBeenCalledTimes(3));
    const thirdKey = formDataFromCall(2).get("idempotency_key");
    expect(thirdKey).not.toBe(secondKey);
  });
});
