"use server";

import { isApiError } from "@/lib/api/errors";
import {
  completeOnboarding,
  createOnboardingActions,
  createOnboardingGoal,
  updateAboutYou,
  updateChallenges,
  updateFocusAreas,
  updateFutureYou,
  updatePreferences,
} from "@/lib/api/onboarding";
import type {
  Challenge,
  FocusArea,
  GoalDurationBand,
  LifeStage,
  MotivationStyle,
  OnboardingActionsResult,
  OnboardingGoalResult,
  OnboardingState,
  ReflectionTimePreference,
} from "@/lib/api/types";

import { fieldErrorsFromDetails, type FormState } from "./types";

/**
 * One Server Action per onboarding step, following the same shape every other form in
 * this app uses (`@/lib/actions/{auth,goals}.ts`): validate the minimum needed to avoid
 * an obviously-bad request, call the server-only `@/lib/api/onboarding` client, and
 * translate a failure into the shared `FormState` shape so the field errors and
 * correlation id render exactly like every other form.
 *
 * Unlike `loginAction`/`createGoalAction`, none of these redirect — the wizard stays on
 * one page and advances by reading `state.data` client-side, so a network failure never
 * loses the page the user was on, only requires clicking the same button again (the
 * inputs are controlled by `OnboardingExperience`'s draft state, so nothing is cleared).
 */

function failureState<T extends FormState>(error: unknown): T {
  if (isApiError(error)) {
    return {
      status: "error",
      message: error.message,
      correlationId: error.correlationId,
      fieldErrors: fieldErrorsFromDetails(error.details),
    } as T;
  }
  return {
    status: "error",
    message: "Something went wrong. Please check your connection and try again.",
  } as T;
}

export interface OnboardingStepState extends FormState {
  data?: OnboardingState;
}

export async function saveAboutYouAction(
  _prev: OnboardingStepState,
  formData: FormData,
): Promise<OnboardingStepState> {
  const lifeStage = String(formData.get("life_stage") ?? "").trim() as LifeStage;
  if (!lifeStage) {
    return { status: "error", message: "Choose the option that fits you best." };
  }

  try {
    return { status: "success", data: await updateAboutYou(lifeStage) };
  } catch (error) {
    return failureState(error);
  }
}

export async function saveFocusAreasAction(
  _prev: OnboardingStepState,
  formData: FormData,
): Promise<OnboardingStepState> {
  const focusAreas = formData.getAll("focus_areas").map(String) as FocusArea[];
  if (focusAreas.length === 0) {
    return { status: "error", message: "Pick at least one thing that matters to you right now." };
  }

  try {
    return { status: "success", data: await updateFocusAreas(focusAreas) };
  } catch (error) {
    return failureState(error);
  }
}

export async function saveChallengesAction(
  _prev: OnboardingStepState,
  formData: FormData,
): Promise<OnboardingStepState> {
  const challenges = formData.getAll("challenges").map(String) as Challenge[];
  if (challenges.length === 0) {
    return { status: "error", message: "Pick at least one thing that usually gets in the way." };
  }

  try {
    return { status: "success", data: await updateChallenges(challenges) };
  } catch (error) {
    return failureState(error);
  }
}

export async function saveFutureYouAction(
  _prev: OnboardingStepState,
  formData: FormData,
): Promise<OnboardingStepState> {
  const statement = String(formData.get("future_you_statement") ?? "").trim();
  const pride = String(formData.get("pride_statement") ?? "").trim();

  if (!statement) {
    return {
      status: "error",
      message: "Tell us who you're becoming — this field can't be blank.",
      fieldErrors: { future_you_statement: "Required." },
    };
  }

  try {
    return {
      status: "success",
      data: await updateFutureYou({
        future_you_statement: statement,
        pride_statement: pride || null,
      }),
    };
  } catch (error) {
    return failureState(error);
  }
}

export interface OnboardingGoalStepState extends FormState {
  data?: OnboardingGoalResult;
}

export async function createOnboardingGoalAction(
  _prev: OnboardingGoalStepState,
  formData: FormData,
): Promise<OnboardingGoalStepState> {
  const title = String(formData.get("title") ?? "").trim();
  const description = String(formData.get("description") ?? "").trim();
  const durationBand = String(formData.get("duration_band") ?? "").trim() as GoalDurationBand;

  if (!title) {
    return {
      status: "error",
      message: "Give your goal a name.",
      fieldErrors: { title: "Required." },
    };
  }
  if (!durationBand) {
    return { status: "error", message: "Choose how long you're working toward this." };
  }

  try {
    return {
      status: "success",
      data: await createOnboardingGoal({
        title,
        description: description || null,
        duration_band: durationBand,
      }),
    };
  } catch (error) {
    return failureState(error);
  }
}

export interface OnboardingActionsStepState extends FormState {
  data?: OnboardingActionsResult;
}

export async function createOnboardingActionsAction(
  _prev: OnboardingActionsStepState,
  formData: FormData,
): Promise<OnboardingActionsStepState> {
  const titles = formData
    .getAll("action_title")
    .map((value) => String(value).trim())
    .filter((value) => value.length > 0);

  if (titles.length < 3) {
    return { status: "error", message: "Add at least 3 actions before continuing." };
  }
  if (titles.length > 7) {
    return {
      status: "error",
      message: "A first goal works best with at most 7 actions. You can add more later.",
    };
  }

  try {
    return { status: "success", data: await createOnboardingActions(titles) };
  } catch (error) {
    return failureState(error);
  }
}

/**
 * Entirely optional, and the *only* onboarding action that never fails on an empty
 * submission — every field may be blank, matching `PATCH /onboarding/preferences`
 * accepting `{}`. `PreferencesStep`'s own "Skip for now" control does not even call
 * this; it advances locally without a network call at all. This is also what the
 * Settings page's editor calls later, so "editable later" is the same call again,
 * not a second mechanism.
 */
export async function savePreferencesAction(
  _prev: OnboardingStepState,
  formData: FormData,
): Promise<OnboardingStepState> {
  const reflectionTime = String(formData.get("reflection_time") ?? "").trim();
  const reflectionTimeCustom = String(formData.get("reflection_time_custom") ?? "").trim();
  const motivationStyle = String(formData.get("motivation_style") ?? "").trim();

  try {
    return {
      status: "success",
      data: await updatePreferences({
        reflection_time: (reflectionTime || null) as ReflectionTimePreference | null,
        reflection_time_custom: reflectionTimeCustom || null,
        motivation_style: (motivationStyle || null) as MotivationStyle | null,
      }),
    };
  } catch (error) {
    return failureState(error);
  }
}

/**
 * Not bound to a `<form>` — completion takes no user input, so `OnboardingClosing`
 * calls this directly (on mount, and again on retry) rather than through
 * `useActionState`. The API itself is what actually enforces "only once the goal and
 * its actions exist"; this action is just the thin, retryable wrapper the closing
 * screen needs to show a pending/error state around that call.
 */
export async function completeOnboardingAction(): Promise<OnboardingStepState> {
  try {
    return { status: "success", data: await completeOnboarding() };
  } catch (error) {
    return failureState(error);
  }
}
