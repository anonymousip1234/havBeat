import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { OnboardingState } from "@/lib/api/types";

/**
 * "Editable later" made concrete: `PreferencesEditor` is the Settings-page venue for
 * the same two onboarding preferences, calling the exact same `savePreferencesAction`
 * `PreferencesStep` calls during onboarding — never a second mechanism.
 */

const { savePreferencesAction } = vi.hoisted(() => ({ savePreferencesAction: vi.fn() }));
vi.mock("@/lib/actions/onboarding", () => ({
  savePreferencesAction: (...args: unknown[]) => savePreferencesAction(...args),
}));

const { PreferencesEditor } = await import("@/components/features/settings/PreferencesEditor");

const baseState: OnboardingState = {
  id: "p1",
  status: "completed",
  current_stage: "complete",
  life_stage: "professional",
  focus_areas: [],
  challenges: [],
  future_you_statement: null,
  pride_statement: null,
  primary_goal_duration_band: null,
  primary_goal_id: "g1",
  reflection_time_preference: null,
  reflection_time_custom: null,
  motivation_style: null,
  completed_at: "2026-08-18T00:00:00Z",
  created_at: "2026-08-10T00:00:00Z",
  updated_at: "2026-08-18T00:00:00Z",
};

describe("PreferencesEditor", () => {
  beforeEach(() => {
    savePreferencesAction.mockReset();
  });

  it("prefills the previously saved preferences, editable without touching completion", () => {
    render(
      <PreferencesEditor
        initialState={{
          ...baseState,
          reflection_time_preference: "evening",
          motivation_style: "direct",
        }}
        timezone="UTC"
      />,
    );

    expect(screen.getByRole("radio", { name: /evening/i })).toBeChecked();
    expect(screen.getByRole("radio", { name: /direct & accountable/i })).toBeChecked();
    // Purely optional — nothing here claims to affect onboarding status.
    expect(screen.getByText(/nothing here is ever required/i)).toBeInTheDocument();
  });

  it("saves a change and shows a confirmation that clears on the next edit", async () => {
    savePreferencesAction.mockResolvedValue({
      status: "success",
      data: { ...baseState, motivation_style: "data_driven" },
    });

    render(<PreferencesEditor initialState={baseState} timezone="UTC" />);

    await userEvent.click(screen.getByText("Data-driven"));
    await userEvent.click(screen.getByRole("button", { name: /save preferences/i }));

    expect(await screen.findByText(/^saved$/i)).toBeInTheDocument();
    expect(savePreferencesAction).toHaveBeenCalledOnce();

    // A further edit invalidates the stale confirmation immediately.
    await userEvent.click(screen.getByText("Gentle & supportive"));
    expect(screen.queryByText(/^saved$/i)).not.toBeInTheDocument();
  });

  it("surfaces an API failure instead of silently discarding the edit", async () => {
    savePreferencesAction.mockResolvedValue({
      status: "error",
      message: "reflection_time_custom must be a 24-hour time in HH:MM format.",
    });

    render(<PreferencesEditor initialState={baseState} timezone="UTC" />);

    await userEvent.click(screen.getByText("Custom time"));
    await userEvent.click(screen.getByRole("button", { name: /save preferences/i }));

    expect(await screen.findByText(/24-hour time in HH:MM format/i)).toBeInTheDocument();
    expect(screen.queryByText(/^saved$/i)).not.toBeInTheDocument();
  });
});
