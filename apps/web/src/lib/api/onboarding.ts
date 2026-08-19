import { apiFetch } from "./client";
import type {
  Challenge,
  FocusArea,
  GoalDurationBand,
  LifeStage,
  OnboardingActionsResult,
  OnboardingGoalResult,
  OnboardingState,
} from "./types";

/**
 * Server-side client for `/api/v1/onboarding/*` — same conventions as `@/lib/api/goals`:
 * every call goes through `apiFetch`, which attaches the bearer token and turns a
 * non-2xx response into an `ApiError` the callers in `@/lib/actions/onboarding.ts` know
 * how to render.
 */

/** Idempotent get-or-create. Safe to call unconditionally on entering the flow. */
export async function startOnboarding(): Promise<OnboardingState> {
  return apiFetch<OnboardingState>("/onboarding/start", { method: "POST" });
}

/** Read-only. Throws a 404 `ApiError` if onboarding has not been started. */
export async function getOnboardingState(): Promise<OnboardingState> {
  return apiFetch<OnboardingState>("/onboarding");
}

export async function updateAboutYou(lifeStage: LifeStage): Promise<OnboardingState> {
  return apiFetch<OnboardingState>("/onboarding/about-you", {
    method: "PATCH",
    body: JSON.stringify({ life_stage: lifeStage }),
  });
}

export async function updateFocusAreas(focusAreas: FocusArea[]): Promise<OnboardingState> {
  return apiFetch<OnboardingState>("/onboarding/focus-areas", {
    method: "PATCH",
    body: JSON.stringify({ focus_areas: focusAreas }),
  });
}

export async function updateChallenges(challenges: Challenge[]): Promise<OnboardingState> {
  return apiFetch<OnboardingState>("/onboarding/challenges", {
    method: "PATCH",
    body: JSON.stringify({ challenges }),
  });
}

export interface FutureYouInput {
  future_you_statement: string;
  pride_statement: string | null;
}

export async function updateFutureYou(input: FutureYouInput): Promise<OnboardingState> {
  return apiFetch<OnboardingState>("/onboarding/future-you", {
    method: "PATCH",
    body: JSON.stringify(input),
  });
}

export interface OnboardingGoalInput {
  title: string;
  description: string | null;
  duration_band: GoalDurationBand;
}

/** Idempotent: retrying never creates a second goal — see `OnboardingGoalResult.created`. */
export async function createOnboardingGoal(
  input: OnboardingGoalInput,
): Promise<OnboardingGoalResult> {
  return apiFetch<OnboardingGoalResult>("/onboarding/goal", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

/** Idempotent: retrying never creates duplicate actions — see `OnboardingActionsResult.created`. */
export async function createOnboardingActions(
  titles: string[],
): Promise<OnboardingActionsResult> {
  return apiFetch<OnboardingActionsResult>("/onboarding/actions", {
    method: "POST",
    body: JSON.stringify({ actions: titles.map((title) => ({ title })) }),
  });
}

/**
 * Marks onboarding complete. The API re-verifies the goal *and* its 3-7 actions
 * actually exist before allowing this — a merely-linked goal id is not enough — so a
 * call made before actions exist yet fails with a 422 `ApiError` rather than silently
 * succeeding. Idempotent: completing an already-completed profile just returns it.
 */
export async function completeOnboarding(): Promise<OnboardingState> {
  return apiFetch<OnboardingState>("/onboarding/complete", { method: "POST" });
}
