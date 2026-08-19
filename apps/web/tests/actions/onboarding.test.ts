import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type { OnboardingActionsResult, OnboardingGoalResult, OnboardingState } from "@/lib/api/types";

/**
 * `@/lib/actions/onboarding.ts`'s Server Actions, one `describe` per step. `@/lib/api/onboarding`
 * is mocked for the same reason `tests/actions/action-logs.test.ts` mocks `@/lib/api/action-logs`:
 * the real client goes through `apiFetch`, which reads `next/headers` cookies that only exist
 * inside a real Next.js request. What is under test here is each action's own contract: the
 * client-side validation that runs *before* any network call, passthrough of a successful
 * response, translation of a thrown `ApiError` into the shared field-error shape (an "API
 * error" / expired-session-after-failed-refresh case — `apiFetch` throws the same `ApiError`
 * whether the 401 was masked by a successful silent refresh or not), and the generic
 * "check your connection" fallback for a non-`ApiError` throw (a real network failure — fetch
 * itself rejecting, not the server answering with an error status).
 */

const mocks = vi.hoisted(() => ({
  updateAboutYou: vi.fn(),
  updateFocusAreas: vi.fn(),
  updateChallenges: vi.fn(),
  updateFutureYou: vi.fn(),
  createOnboardingGoal: vi.fn(),
  createOnboardingActions: vi.fn(),
  updatePreferences: vi.fn(),
  completeOnboarding: vi.fn(),
}));

vi.mock("@/lib/api/onboarding", () => ({
  updateAboutYou: mocks.updateAboutYou,
  updateFocusAreas: mocks.updateFocusAreas,
  updateChallenges: mocks.updateChallenges,
  updateFutureYou: mocks.updateFutureYou,
  createOnboardingGoal: mocks.createOnboardingGoal,
  createOnboardingActions: mocks.createOnboardingActions,
  updatePreferences: mocks.updatePreferences,
  completeOnboarding: mocks.completeOnboarding,
}));

const {
  saveAboutYouAction,
  saveFocusAreasAction,
  saveChallengesAction,
  saveFutureYouAction,
  createOnboardingGoalAction,
  createOnboardingActionsAction,
  savePreferencesAction,
  completeOnboardingAction,
} = await import("@/lib/actions/onboarding");

function formData(fields: Record<string, string | string[]>): FormData {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) {
    if (Array.isArray(value)) {
      for (const v of value) data.append(key, v);
    } else {
      data.append(key, value);
    }
  }
  return data;
}

const idle = { status: "idle" as const };

const state: OnboardingState = {
  id: "profile-1",
  user_id: "u1",
  status: "in_progress",
  current_stage: "focus_areas",
  life_stage: "student",
  focus_areas: [],
  challenges: [],
  future_you_statement: null,
  pride_statement: null,
  primary_goal_id: null,
  reflection_time_preference: null,
  reflection_time_custom: null,
  motivation_style: null,
  completed_at: null,
  created_at: "2026-08-19T09:00:00Z",
  updated_at: "2026-08-19T09:00:00Z",
} as unknown as OnboardingState;

// A real network failure — fetch itself rejects, never reaches the server.
const networkFailure = new TypeError("fetch failed");

// An expired session that survived `apiFetch`'s one silent refresh attempt: from the
// action's point of view this is indistinguishable from any other `ApiError`.
const unauthorized = new ApiError({
  status: 401,
  code: "unauthorized",
  message: "Your session has expired. Please sign in again.",
  correlationId: "corr-401",
});

describe("saveAboutYouAction", () => {
  beforeEach(() => mocks.updateAboutYou.mockReset());

  it("rejects a blank life stage without calling the API", async () => {
    const result = await saveAboutYouAction(idle, formData({ life_stage: "" }));
    expect(result.status).toBe("error");
    expect(mocks.updateAboutYou).not.toHaveBeenCalled();
  });

  it("passes a chosen life stage straight through", async () => {
    mocks.updateAboutYou.mockResolvedValueOnce(state);
    const result = await saveAboutYouAction(idle, formData({ life_stage: "student" }));
    expect(result.status).toBe("success");
    expect(result.data).toEqual(state);
    expect(mocks.updateAboutYou).toHaveBeenCalledWith("student");
  });

  it("surfaces an expired-session ApiError with its correlation id", async () => {
    mocks.updateAboutYou.mockRejectedValueOnce(unauthorized);
    const result = await saveAboutYouAction(idle, formData({ life_stage: "student" }));
    expect(result.status).toBe("error");
    expect(result.correlationId).toBe("corr-401");
    expect(result.message).toMatch(/session has expired/i);
  });

  it("falls back to a generic connection message on a network failure", async () => {
    mocks.updateAboutYou.mockRejectedValueOnce(networkFailure);
    const result = await saveAboutYouAction(idle, formData({ life_stage: "student" }));
    expect(result.status).toBe("error");
    expect(result.message).toMatch(/check your connection/i);
    expect(result.correlationId).toBeUndefined();
  });
});

describe("saveFocusAreasAction", () => {
  beforeEach(() => mocks.updateFocusAreas.mockReset());

  it("rejects an empty selection without calling the API", async () => {
    const result = await saveFocusAreasAction(idle, formData({}));
    expect(result.status).toBe("error");
    expect(mocks.updateFocusAreas).not.toHaveBeenCalled();
  });

  it("passes the selected categories straight through", async () => {
    mocks.updateFocusAreas.mockResolvedValueOnce(state);
    const result = await saveFocusAreasAction(
      idle,
      formData({ focus_areas: ["health", "career"] }),
    );
    expect(result.status).toBe("success");
    expect(mocks.updateFocusAreas).toHaveBeenCalledWith(["health", "career"]);
  });

  it("translates a validation ApiError into field errors", async () => {
    mocks.updateFocusAreas.mockRejectedValueOnce(
      new ApiError({
        status: 422,
        code: "validation_error",
        message: "Select at most 3 focus areas.",
        correlationId: "corr-fa",
        details: { fields: [{ field: "focus_areas", message: "Too many selected." }] },
      }),
    );
    const result = await saveFocusAreasAction(idle, formData({ focus_areas: ["health"] }));
    expect(result.status).toBe("error");
    expect(result.fieldErrors).toEqual({ focus_areas: "Too many selected." });
  });
});

describe("saveChallengesAction", () => {
  beforeEach(() => mocks.updateChallenges.mockReset());

  it("rejects an empty selection without calling the API", async () => {
    const result = await saveChallengesAction(idle, formData({}));
    expect(result.status).toBe("error");
    expect(mocks.updateChallenges).not.toHaveBeenCalled();
  });

  it("passes the selected challenges straight through", async () => {
    mocks.updateChallenges.mockResolvedValueOnce(state);
    const result = await saveChallengesAction(idle, formData({ challenges: ["time"] }));
    expect(result.status).toBe("success");
    expect(mocks.updateChallenges).toHaveBeenCalledWith(["time"]);
  });
});

describe("saveFutureYouAction", () => {
  beforeEach(() => mocks.updateFutureYou.mockReset());

  it("rejects a blank statement without calling the API", async () => {
    const result = await saveFutureYouAction(
      idle,
      formData({ future_you_statement: "   ", pride_statement: "" }),
    );
    expect(result.status).toBe("error");
    expect(result.fieldErrors?.future_you_statement).toBeTruthy();
    expect(mocks.updateFutureYou).not.toHaveBeenCalled();
  });

  it("trims the statement and sends a null pride statement when blank", async () => {
    mocks.updateFutureYou.mockResolvedValueOnce(state);
    const result = await saveFutureYouAction(
      idle,
      formData({ future_you_statement: "  Calmer and consistent.  ", pride_statement: "  " }),
    );
    expect(result.status).toBe("success");
    expect(mocks.updateFutureYou).toHaveBeenCalledWith({
      future_you_statement: "Calmer and consistent.",
      pride_statement: null,
    });
  });
});

describe("createOnboardingGoalAction", () => {
  const goalResult = { goal: { id: "g1" }, created: true } as unknown as OnboardingGoalResult;

  beforeEach(() => mocks.createOnboardingGoal.mockReset());

  it("rejects a blank title without calling the API", async () => {
    const result = await createOnboardingGoalAction(
      idle,
      formData({ title: "", duration_band: "long_term" }),
    );
    expect(result.status).toBe("error");
    expect(result.fieldErrors?.title).toBeTruthy();
    expect(mocks.createOnboardingGoal).not.toHaveBeenCalled();
  });

  it("rejects a missing duration band without calling the API", async () => {
    const result = await createOnboardingGoalAction(
      idle,
      formData({ title: "Read daily", duration_band: "" }),
    );
    expect(result.status).toBe("error");
    expect(mocks.createOnboardingGoal).not.toHaveBeenCalled();
  });

  it("submits a valid goal, treating a resubmission the same as any other success (idempotent create)", async () => {
    mocks.createOnboardingGoal.mockResolvedValueOnce(goalResult);
    const result = await createOnboardingGoalAction(
      idle,
      formData({ title: "Read daily", description: "", duration_band: "long_term" }),
    );
    expect(result.status).toBe("success");
    expect(mocks.createOnboardingGoal).toHaveBeenCalledWith({
      title: "Read daily",
      description: null,
      duration_band: "long_term",
    });

    // A duplicate submission (e.g. a double-click) goes through the exact same action —
    // the server, not the client, is what makes this idempotent (`created: false` on replay).
    mocks.createOnboardingGoal.mockResolvedValueOnce({ ...goalResult, created: false });
    const retry = await createOnboardingGoalAction(
      idle,
      formData({ title: "Read daily", description: "", duration_band: "long_term" }),
    );
    expect(retry.status).toBe("success");
  });
});

describe("createOnboardingActionsAction", () => {
  const actionsResult = { actions: [], created: true } as unknown as OnboardingActionsResult;

  beforeEach(() => mocks.createOnboardingActions.mockReset());

  it("rejects fewer than 3 actions without calling the API", async () => {
    const result = await createOnboardingActionsAction(
      idle,
      formData({ action_title: ["Only one"] }),
    );
    expect(result.status).toBe("error");
    expect(result.message).toMatch(/at least 3/i);
    expect(mocks.createOnboardingActions).not.toHaveBeenCalled();
  });

  it("rejects an 8th action without calling the API (the UI's own mirror of the server's 7-max rule)", async () => {
    const result = await createOnboardingActionsAction(
      idle,
      formData({ action_title: Array.from({ length: 8 }, (_, i) => `Action ${i}`) }),
    );
    expect(result.status).toBe("error");
    expect(result.message).toMatch(/at most 7/i);
    expect(mocks.createOnboardingActions).not.toHaveBeenCalled();
  });

  it("accepts exactly 7 actions", async () => {
    mocks.createOnboardingActions.mockResolvedValueOnce(actionsResult);
    const result = await createOnboardingActionsAction(
      idle,
      formData({ action_title: Array.from({ length: 7 }, (_, i) => `Action ${i}`) }),
    );
    expect(result.status).toBe("success");
    expect(mocks.createOnboardingActions).toHaveBeenCalledWith(
      Array.from({ length: 7 }, (_, i) => `Action ${i}`),
    );
  });

  it("drops blank rows before counting and submitting", async () => {
    mocks.createOnboardingActions.mockResolvedValueOnce(actionsResult);
    await createOnboardingActionsAction(
      idle,
      formData({ action_title: ["Read", "  ", "Walk", "Sleep"] }),
    );
    expect(mocks.createOnboardingActions).toHaveBeenCalledWith(["Read", "Walk", "Sleep"]);
  });
});

describe("savePreferencesAction", () => {
  beforeEach(() => mocks.updatePreferences.mockReset());

  it("submits an entirely blank form as nulls — the one onboarding action with no empty-input rejection", async () => {
    mocks.updatePreferences.mockResolvedValueOnce(state);
    const result = await savePreferencesAction(idle, formData({}));
    expect(result.status).toBe("success");
    expect(mocks.updatePreferences).toHaveBeenCalledWith({
      reflection_time: null,
      reflection_time_custom: null,
      motivation_style: null,
    });
  });

  it("falls back to the generic connection message on a network failure", async () => {
    mocks.updatePreferences.mockRejectedValueOnce(networkFailure);
    const result = await savePreferencesAction(idle, formData({}));
    expect(result.status).toBe("error");
    expect(result.message).toMatch(/check your connection/i);
  });
});

describe("completeOnboardingAction", () => {
  beforeEach(() => mocks.completeOnboarding.mockReset());

  it("passes a successful completion straight through", async () => {
    mocks.completeOnboarding.mockResolvedValueOnce(state);
    const result = await completeOnboardingAction();
    expect(result.status).toBe("success");
    expect(result.data).toEqual(state);
  });

  it("surfaces the API's rejection when actions do not exist yet, for the retry UI to show", async () => {
    mocks.completeOnboarding.mockRejectedValueOnce(
      new ApiError({
        status: 422,
        code: "validation_error",
        message: "Add at least 3 actions to your goal before finishing onboarding.",
        correlationId: "corr-complete",
      }),
    );
    const result = await completeOnboardingAction();
    expect(result.status).toBe("error");
    expect(result.correlationId).toBe("corr-complete");
  });

  it("falls back to the generic connection message on a network failure", async () => {
    mocks.completeOnboarding.mockRejectedValueOnce(networkFailure);
    const result = await completeOnboardingAction();
    expect(result.status).toBe("error");
    expect(result.message).toMatch(/check your connection/i);
  });
});
