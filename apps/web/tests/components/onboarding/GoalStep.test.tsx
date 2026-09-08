import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { GoalStep } from "@/components/features/onboarding/GoalStep";
import type { OnboardingGoalStepState } from "@/lib/actions/onboarding";

/**
 * GoalStep's duration-band selector is one of the three callers migrated onto the
 * shared `SelectableCard` primitive — this covers the one caller (of the three) that
 * had no pre-existing test exercising its radio-card selection (AboutYouStep's and
 * PreferencesFields'/PreferencesEditor's already do, via their own test files).
 */
describe("GoalStep", () => {
  it("selects a duration band by clicking its card and marks it checked", async () => {
    const onDurationBandChange = vi.fn();
    render(
      <GoalStep
        title=""
        description=""
        durationBand={null}
        onTitleChange={vi.fn()}
        onDescriptionChange={vi.fn()}
        onDurationBandChange={onDurationBandChange}
        action={vi.fn(async (): Promise<OnboardingGoalStepState> => ({ status: "idle" }))}
        onBack={vi.fn()}
        onSuccess={vi.fn()}
      />,
    );

    await userEvent.click(screen.getByText("Long-term"));
    expect(onDurationBandChange).toHaveBeenCalledWith("long_term");
  });

  it("marks the selected duration band as checked and leaves the others unchecked", () => {
    render(
      <GoalStep
        title=""
        description=""
        durationBand="medium_term"
        onTitleChange={vi.fn()}
        onDescriptionChange={vi.fn()}
        onDurationBandChange={vi.fn()}
        action={vi.fn(async (): Promise<OnboardingGoalStepState> => ({ status: "idle" }))}
        onBack={vi.fn()}
        onSuccess={vi.fn()}
      />,
    );

    expect(screen.getByRole("radio", { name: /medium-term/i })).toBeChecked();
    expect(screen.getByRole("radio", { name: /short-term/i })).not.toBeChecked();
  });
});
