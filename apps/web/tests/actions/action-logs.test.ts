import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type { ActionLogWithMetric } from "@/lib/api/types";

/**
 * `logActionAction` is the one Server Action every check-in control submits through.
 * `@/lib/api/action-logs` is mocked because the real `createActionLog` goes through
 * `apiFetch`, which reads `next/headers` cookies — real only inside a Next.js request,
 * not in this test runner. What is under test here is the action's own contract: field
 * parsing, the partial-needs-a-quantity rule, and error-shape translation — exactly the
 * kind of logic `@/lib/actions/onboarding.ts`'s sibling actions carry.
 */

const mocks = vi.hoisted(() => ({ createActionLog: vi.fn() }));
vi.mock("@/lib/api/action-logs", () => ({ createActionLog: mocks.createActionLog }));

const { logActionAction } = await import("@/lib/actions/action-logs");

function formData(fields: Record<string, string>): FormData {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.append(key, value);
  return data;
}

const idle = { status: "idle" as const };

const result: ActionLogWithMetric = {
  log: {
    id: "log-1",
    user_id: "u1",
    action_id: "a1",
    goal_id: "g1",
    local_date: "2026-08-19",
    logged_at: "2026-08-19T09:00:00Z",
    status: "completed",
    quantity: null,
    completion_ratio: "1.0000",
    note: null,
    superseded_by_id: null,
    created_at: "2026-08-19T09:00:00Z",
  },
  daily_score: "0.8000",
  scoring_algorithm_version: "v1",
  superseded_log_id: null,
};

describe("logActionAction", () => {
  beforeEach(() => {
    mocks.createActionLog.mockReset();
  });

  it("rejects a partial log with no quantity, without calling the API", async () => {
    const state = await logActionAction(
      idle,
      formData({ action_id: "a1", status: "partial", idempotency_key: "k1" }),
    );

    expect(state.status).toBe("error");
    expect(state.fieldErrors?.quantity).toBeTruthy();
    expect(mocks.createActionLog).not.toHaveBeenCalled();
  });

  it("passes a completed log straight through, never sending a quantity", async () => {
    mocks.createActionLog.mockResolvedValue(result);

    const state = await logActionAction(
      idle,
      formData({ action_id: "a1", status: "completed", quantity: "999", idempotency_key: "k1" }),
    );

    expect(state.status).toBe("success");
    expect(state.data).toEqual(result);
    expect(mocks.createActionLog).toHaveBeenCalledWith(
      { action_id: "a1", status: "completed", quantity: null, note: null },
      "k1",
    );
  });

  it("sends the quantity through for a partial log", async () => {
    mocks.createActionLog.mockResolvedValue(result);

    await logActionAction(
      idle,
      formData({ action_id: "a1", status: "partial", quantity: "12.5", idempotency_key: "k1" }),
    );

    expect(mocks.createActionLog).toHaveBeenCalledWith(
      { action_id: "a1", status: "partial", quantity: "12.5", note: null },
      "k1",
    );
  });

  it("translates an ApiError into the shared field-error shape", async () => {
    mocks.createActionLog.mockRejectedValue(
      new ApiError({
        status: 422,
        code: "validation_error",
        message: "A 'partial' log needs a quantified action.",
        correlationId: "corr-1",
        details: { fields: [{ field: "status", message: "Not quantified." }] },
      }),
    );

    const state = await logActionAction(
      idle,
      formData({ action_id: "a1", status: "partial", quantity: "1", idempotency_key: "k1" }),
    );

    expect(state.status).toBe("error");
    expect(state.correlationId).toBe("corr-1");
    expect(state.fieldErrors).toEqual({ status: "Not quantified." });
  });

  it("never writes without a real idempotency key", async () => {
    const state = await logActionAction(
      idle,
      formData({ action_id: "a1", status: "completed" }),
    );

    expect(state.status).toBe("error");
    expect(mocks.createActionLog).not.toHaveBeenCalled();
  });
});
