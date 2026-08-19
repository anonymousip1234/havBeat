import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { OnboardingExperience } from "@/components/features/onboarding/OnboardingExperience";
import type { OnboardingState } from "@/lib/api/types";

const { saveAboutYouAction, saveFutureYouAction, savePreferencesAction, completeOnboardingAction } =
  vi.hoisted(() => ({
    saveAboutYouAction: vi.fn(),
    saveFutureYouAction: vi.fn(),
    savePreferencesAction: vi.fn(),
    completeOnboardingAction: vi.fn(),
  }));

// Only the actions above are exercised below; the rest just need to exist as callable
// stubs so `OnboardingExperience` (which imports every action module-level, matching
// `@/lib/actions/*` convention) can render without those steps ever being reached.
vi.mock("@/lib/actions/onboarding", () => ({
  saveAboutYouAction: (...args: unknown[]) => saveAboutYouAction(...args),
  saveFocusAreasAction: vi.fn(),
  saveChallengesAction: vi.fn(),
  saveFutureYouAction: (...args: unknown[]) => saveFutureYouAction(...args),
  savePreferencesAction: (...args: unknown[]) => savePreferencesAction(...args),
  createOnboardingGoalAction: vi.fn(),
  createOnboardingActionsAction: vi.fn(),
  completeOnboardingAction: (...args: unknown[]) => completeOnboardingAction(...args),
}));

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

const goal = {
  id: "g1",
  user_id: "u1",
  title: "Become better at AI",
  description: null,
  status: "active" as const,
  start_date: "2026-08-19",
  target_date: null,
  created_at: "2026-08-19T00:00:00Z",
  updated_at: "2026-08-19T00:00:00Z",
};

const action = {
  id: "a1",
  user_id: "u1",
  goal_id: "g1",
  title: "Learn AI for 1 hour",
  description: null,
  cadence: "daily" as const,
  weight: "1.00",
  target_quantity: null,
  unit: null,
  start_date: "2026-08-19",
  end_date: null,
  is_active: true,
  created_at: "2026-08-19T00:00:00Z",
  updated_at: "2026-08-19T00:00:00Z",
};

describe("OnboardingExperience", () => {
  it("resumes on the step matching the server's current_stage", () => {
    render(
      <OnboardingExperience
        initialState={{ ...baseState, current_stage: "future_you", life_stage: "professional" }}
        initialGoal={null}
        initialActions={[]}
        timezone="UTC"
      />,
    );

    expect(screen.getByRole("heading", { name: /imagine yourself/i })).toBeInTheDocument();
    expect(screen.getByText(/step 4 of 5/i)).toBeInTheDocument();
  });

  it("calls complete and shows the closing screen once a goal and its actions exist", async () => {
    completeOnboardingAction.mockResolvedValue({
      status: "success",
      data: { ...baseState, current_stage: "complete", status: "completed" },
    });

    render(
      <OnboardingExperience
        initialState={{ ...baseState, current_stage: "check_in_intro", primary_goal_id: "g1" }}
        initialGoal={goal}
        initialActions={[action]}
        timezone="UTC"
      />,
    );

    // Completion is in flight on mount — the CTA is not yet a navigable link.
    expect(screen.queryByRole("link", { name: /start my havbeat/i })).not.toBeInTheDocument();

    await waitFor(() => expect(completeOnboardingAction).toHaveBeenCalledOnce());
    expect(screen.getByText(/your future you starts today/i)).toBeInTheDocument();
    expect(screen.getByText("Become better at AI")).toBeInTheDocument();

    expect(await screen.findByRole("link", { name: /start my havbeat/i })).toHaveAttribute(
      "href",
      "/dashboard",
    );
  });

  it("does not re-call complete when the profile is already completed", () => {
    render(
      <OnboardingExperience
        initialState={{ ...baseState, current_stage: "complete", status: "completed", primary_goal_id: "g1" }}
        initialGoal={goal}
        initialActions={[action]}
        timezone="UTC"
      />,
    );

    expect(screen.getByRole("link", { name: /start my havbeat/i })).toBeInTheDocument();
    expect(completeOnboardingAction).not.toHaveBeenCalled();
  });

  it("preserves the About You selection when navigating forward and back", async () => {
    saveAboutYouAction.mockResolvedValue({
      status: "success",
      data: { ...baseState, life_stage: "student", current_stage: "what_matters" },
    });

    render(<OnboardingExperience initialState={baseState} initialGoal={null} initialActions={[]} timezone="UTC" />);

    await userEvent.click(screen.getByText("Student"));
    await userEvent.click(screen.getByRole("button", { name: /continue/i }));

    // Advanced to Stage 2.
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: /what matters most/i })).toBeInTheDocument(),
    );

    await userEvent.click(screen.getByRole("button", { name: /back/i }));

    // Back on Stage 1, with the earlier answer still selected — nothing was lost.
    expect(await screen.findByRole("heading", { name: /what best describes you/i })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /^student$/i })).toBeChecked();
  });

  it("offers optional Preferences after Future You, outside the counted progress bar", async () => {
    saveFutureYouAction.mockResolvedValue({
      status: "success",
      data: { ...baseState, current_stage: "future_you", future_you_statement: "Disciplined." },
    });

    render(
      <OnboardingExperience
        initialState={{
          ...baseState,
          current_stage: "future_you",
          life_stage: "professional",
          future_you_statement: "Disciplined.",
        }}
        initialGoal={null}
        initialActions={[]}
        timezone="Europe/Berlin"
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: /continue/i }));

    expect(
      await screen.findByRole("heading", { name: /want havbeat to feel more like you/i }),
    ).toBeInTheDocument();
    // Optional and unnumbered: it must not claim a segment in the required 5-step bar.
    expect(screen.queryByLabelText(/onboarding progress/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/step \d of 5/i)).not.toBeInTheDocument();
  });

  it("Skip for now advances to Goal without calling savePreferencesAction", async () => {
    render(
      <OnboardingExperience
        initialState={{
          ...baseState,
          current_stage: "future_you",
          life_stage: "professional",
          future_you_statement: "Disciplined.",
        }}
        initialGoal={null}
        initialActions={[]}
        timezone="UTC"
      />,
    );

    saveFutureYouAction.mockResolvedValue({
      status: "success",
      data: { ...baseState, current_stage: "future_you" },
    });
    await userEvent.click(screen.getByRole("button", { name: /continue/i }));
    await screen.findByRole("heading", { name: /want havbeat to feel more like you/i });

    await userEvent.click(screen.getByRole("button", { name: /skip for now/i }));

    expect(
      await screen.findByRole("heading", { name: /turn your intention into a goal/i }),
    ).toBeInTheDocument();
    expect(savePreferencesAction).not.toHaveBeenCalled();
  });

  it("saves a chosen preference and advances to Goal, with the custom time field gated on the Custom option", async () => {
    render(
      <OnboardingExperience
        initialState={{
          ...baseState,
          current_stage: "future_you",
          life_stage: "professional",
          future_you_statement: "Disciplined.",
        }}
        initialGoal={null}
        initialActions={[]}
        timezone="Asia/Kolkata"
      />,
    );

    saveFutureYouAction.mockResolvedValue({
      status: "success",
      data: { ...baseState, current_stage: "future_you" },
    });
    await userEvent.click(screen.getByRole("button", { name: /continue/i }));
    await screen.findByRole("heading", { name: /want havbeat to feel more like you/i });

    // The custom time input only appears once "Custom time" is chosen.
    expect(screen.queryByLabelText(/pick a time/i)).not.toBeInTheDocument();
    await userEvent.click(screen.getByText("Custom time"));
    expect(screen.getByText(/Asia\/Kolkata/)).toBeInTheDocument();

    await userEvent.click(screen.getByText("Gentle & supportive"));

    savePreferencesAction.mockResolvedValue({
      status: "success",
      data: {
        ...baseState,
        current_stage: "future_you",
        reflection_time_preference: "custom",
        reflection_time_custom: "22:30",
        motivation_style: "gentle",
      },
    });
    await userEvent.click(screen.getByRole("button", { name: /save & continue/i }));

    expect(
      await screen.findByRole("heading", { name: /turn your intention into a goal/i }),
    ).toBeInTheDocument();
    expect(savePreferencesAction).toHaveBeenCalledOnce();
  });
});
