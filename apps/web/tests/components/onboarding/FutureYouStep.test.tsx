import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { FutureYouStep } from "@/components/features/onboarding/FutureYouStep";
import type { OnboardingStepState } from "@/lib/actions/onboarding";
import type { OnboardingState } from "@/lib/api/types";

const baseState: OnboardingState = {
  id: "p1",
  status: "in_progress",
  current_stage: "future_you",
  life_stage: "professional",
  focus_areas: ["career_growth"],
  challenges: ["procrastination"],
  future_you_statement: null,
  pride_statement: null,
  primary_goal_duration_band: null,
  primary_goal_id: null,
  reflection_time_preference: null,
  reflection_time_custom: null,
  motivation_style: null,
  completed_at: null,
  created_at: "2026-08-19T00:00:00Z",
  updated_at: "2026-08-19T00:00:00Z",
};

describe("FutureYouStep", () => {
  it("shows a live character count for both fields", async () => {
    render(
      <FutureYouStep
        statement="A disciplined"
        prideStatement=""
        onStatementChange={vi.fn()}
        onPrideStatementChange={vi.fn()}
        action={vi.fn()}
        onBack={vi.fn()}
        onSuccess={vi.fn()}
      />,
    );

    expect(screen.getByText("13 / 2000")).toBeInTheDocument();
    expect(screen.getByText("0 / 1000")).toBeInTheDocument();
  });

  it("submits the statement and optional pride statement to the injected action", async () => {
    const action = vi.fn(
      async (_state: OnboardingStepState, formData: FormData): Promise<OnboardingStepState> => ({
        status: "success",
        data: {
          ...baseState,
          future_you_statement: String(formData.get("future_you_statement")),
          current_stage: "goal",
        },
      }),
    );
    const onSuccess = vi.fn();
    render(
      <FutureYouStep
        statement="A calmer, more disciplined version of me."
        prideStatement="I kept showing up."
        onStatementChange={vi.fn()}
        onPrideStatementChange={vi.fn()}
        action={action}
        onBack={vi.fn()}
        onSuccess={onSuccess}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: /continue/i }));

    await waitFor(() => expect(action).toHaveBeenCalledOnce());
    const formData = action.mock.calls[0]![1];
    expect(formData.get("future_you_statement")).toBe("A calmer, more disciplined version of me.");
    expect(formData.get("pride_statement")).toBe("I kept showing up.");
    expect(onSuccess).toHaveBeenCalledWith(
      expect.objectContaining({ current_stage: "goal" }),
    );
  });

  it("shows the API's message when the statement is rejected as too long", async () => {
    const action = vi.fn(
      async (): Promise<OnboardingStepState> => ({
        status: "error",
        message: "Your Future YOU statement must not exceed 2000 characters.",
      }),
    );
    render(
      <FutureYouStep
        statement={"x".repeat(2500)}
        prideStatement=""
        onStatementChange={vi.fn()}
        onPrideStatementChange={vi.fn()}
        action={action}
        onBack={vi.fn()}
        onSuccess={vi.fn()}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: /continue/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/must not exceed 2000/i);
  });
});
