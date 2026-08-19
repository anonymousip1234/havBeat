import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AboutYouStep } from "@/components/features/onboarding/AboutYouStep";
import type { OnboardingStepState } from "@/lib/actions/onboarding";
import type { OnboardingState } from "@/lib/api/types";

const baseState: OnboardingState = {
  id: "p1",
  status: "not_started",
  current_stage: "about_you",
  life_stage: null,
  focus_areas: [],
  challenges: [],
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

describe("AboutYouStep", () => {
  it("submits the selected life stage to the injected Server Action", async () => {
    const action = vi.fn(
      async (_state: OnboardingStepState, _formData: FormData): Promise<OnboardingStepState> => ({
        status: "success",
        data: { ...baseState, life_stage: "student", current_stage: "what_matters" },
      }),
    );
    const onChange = vi.fn();
    render(
      <AboutYouStep value={null} onChange={onChange} action={action} onSuccess={vi.fn()} />,
    );

    await userEvent.click(screen.getByText("Student"));
    expect(onChange).toHaveBeenCalledWith("student");
  });

  it("advances to the next step once the action succeeds", async () => {
    const action = vi.fn(
      async (): Promise<OnboardingStepState> => ({
        status: "success",
        data: { ...baseState, life_stage: "professional", current_stage: "what_matters" },
      }),
    );
    const onSuccess = vi.fn();
    render(
      <AboutYouStep value="professional" onChange={vi.fn()} action={action} onSuccess={onSuccess} />,
    );

    await userEvent.click(screen.getByRole("button", { name: /continue/i }));

    await waitFor(() => expect(onSuccess).toHaveBeenCalledOnce());
    expect(onSuccess).toHaveBeenCalledWith(
      expect.objectContaining({ life_stage: "professional", current_stage: "what_matters" }),
    );
  });

  it("shows the API's error message and correlation id on failure", async () => {
    const action = vi.fn(
      async (): Promise<OnboardingStepState> => ({
        status: "error",
        message: "Choose the option that fits you best.",
        correlationId: "abc123",
      }),
    );
    render(<AboutYouStep value="student" onChange={vi.fn()} action={action} onSuccess={vi.fn()} />);

    await userEvent.click(screen.getByRole("button", { name: /continue/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/fits you best/i);
    expect(screen.getByText(/abc123/)).toBeInTheDocument();
  });

  it("marks the selected option so it is announced correctly", () => {
    render(
      <AboutYouStep value="entrepreneur" onChange={vi.fn()} action={vi.fn()} onSuccess={vi.fn()} />,
    );

    expect(screen.getByRole("radio", { name: /entrepreneur/i })).toBeChecked();
    expect(screen.getByRole("radio", { name: /^student$/i })).not.toBeChecked();
  });
});
