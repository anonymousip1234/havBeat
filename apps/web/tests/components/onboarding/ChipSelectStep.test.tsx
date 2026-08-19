import { useState } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ChipSelectStep } from "@/components/features/onboarding/ChipSelectStep";
import type { OnboardingStepState } from "@/lib/actions/onboarding";
import type { FocusArea, OnboardingState } from "@/lib/api/types";

const options: { value: FocusArea; label: string }[] = [
  { value: "health_fitness", label: "Health & fitness" },
  { value: "career_growth", label: "Career growth" },
  { value: "finance", label: "Money / Financial goals" },
  { value: "business", label: "Business / Entrepreneurship" },
];

const baseState: OnboardingState = {
  id: "p1",
  status: "in_progress",
  current_stage: "what_matters",
  life_stage: "professional",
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

function Harness({ initial = [] as FocusArea[] }: { initial?: FocusArea[] }) {
  const [values, setValues] = useState<FocusArea[]>(initial);
  const action = vi.fn(
    async (): Promise<OnboardingStepState> => ({
      status: "success",
      data: { ...baseState, focus_areas: values },
    }),
  );
  return (
    <ChipSelectStep
      fieldName="focus_areas"
      title="What matters most to you right now?"
      description="Choose up to 3."
      options={options}
      values={values}
      onChange={setValues}
      action={action}
      onBack={vi.fn()}
      onSuccess={vi.fn()}
    />
  );
}

describe("ChipSelectStep", () => {
  it("selects up to the max and disables the rest", async () => {
    render(<Harness />);

    await userEvent.click(screen.getByRole("button", { name: "Health & fitness" }));
    await userEvent.click(screen.getByRole("button", { name: "Career growth" }));
    await userEvent.click(screen.getByRole("button", { name: "Money / Financial goals" }));

    expect(screen.getByText("3 of 3 selected — that's the max for now. You can change this later.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Business / Entrepreneurship" })).toBeDisabled();
  });

  it("deselecting frees a slot back up", async () => {
    render(<Harness initial={["health_fitness", "career_growth", "finance"]} />);

    expect(screen.getByRole("button", { name: "Business / Entrepreneurship" })).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "Career growth" }));

    expect(screen.getByRole("button", { name: "Business / Entrepreneurship" })).not.toBeDisabled();
    expect(screen.getByText("2 of 3 selected.")).toBeInTheDocument();
  });

  it("submits every selected value and reports the failure inline on error", async () => {
    const action = vi.fn(
      async (): Promise<OnboardingStepState> => ({
        status: "error",
        message: "Pick at least one thing that matters to you right now.",
      }),
    );
    render(
      <ChipSelectStep
        fieldName="focus_areas"
        title="What matters most to you right now?"
        description="Choose up to 3."
        options={options}
        values={[]}
        onChange={vi.fn()}
        action={action}
        onBack={vi.fn()}
        onSuccess={vi.fn()}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: /continue/i }));

    await waitFor(() => expect(action).toHaveBeenCalledOnce());
    expect(await screen.findByRole("alert")).toHaveTextContent(/pick at least one/i);
  });

  it("calls onBack when the back control is used", async () => {
    const onBack = vi.fn();
    render(
      <ChipSelectStep
        fieldName="focus_areas"
        title="What matters most to you right now?"
        description="Choose up to 3."
        options={options}
        values={[]}
        onChange={vi.fn()}
        action={vi.fn()}
        onBack={onBack}
        onSuccess={vi.fn()}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: /back/i }));
    expect(onBack).toHaveBeenCalledOnce();
  });
});
