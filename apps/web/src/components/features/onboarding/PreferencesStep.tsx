"use client";

import { useActionState, useEffect } from "react";

import { SubmitButton } from "@/components/features/auth/SubmitButton";
import { Button } from "@/components/ui/button";
import type { MotivationStyle, OnboardingState, ReflectionTimePreference } from "@/lib/api/types";
import type { OnboardingStepState } from "@/lib/actions/onboarding";

import { PreferencesFields } from "./PreferencesFields";
import { StepShell } from "./StepShell";

const idle: OnboardingStepState = { status: "idle" };

/**
 * Entirely optional, between Future You and Goal — no `OnboardingStage` gates it and
 * no progress segment counts it (see `OnboardingExperience`), because unlike the five
 * required stages, skipping this one must have zero effect on whether onboarding can
 * finish. "Save & continue" and "Skip for now" both land on the same next step;
 * skipping makes no network call at all, since there is nothing optional to fail.
 *
 * The questions themselves are `PreferencesFields`, the same component the Settings
 * page's editor renders later — this is not a separate preferences UI, just this one
 * shown a second time with different chrome around it.
 */
export function PreferencesStep({
  reflectionTime,
  reflectionTimeCustom,
  motivationStyle,
  timezone,
  onReflectionTimeChange,
  onReflectionTimeCustomChange,
  onMotivationStyleChange,
  action,
  onBack,
  onSkip,
  onSuccess,
}: {
  reflectionTime: ReflectionTimePreference | null;
  reflectionTimeCustom: string;
  motivationStyle: MotivationStyle | null;
  timezone: string;
  onReflectionTimeChange: (value: ReflectionTimePreference) => void;
  onReflectionTimeCustomChange: (value: string) => void;
  onMotivationStyleChange: (value: MotivationStyle) => void;
  action: (state: OnboardingStepState, formData: FormData) => Promise<OnboardingStepState>;
  onBack: () => void;
  onSkip: () => void;
  onSuccess: (state: OnboardingState) => void;
}) {
  const [state, formAction] = useActionState(action, idle);

  useEffect(() => {
    if (state.status === "success" && state.data) onSuccess(state.data);
  }, [state, onSuccess]);

  return (
    <StepShell
      title="Want havBeat to feel more like you?"
      description="Both of these are optional and you can change them anytime — from here, or later from Settings. Skipping never affects whether onboarding finishes."
      onBack={onBack}
      error={state.status === "error" ? state.message : undefined}
      correlationId={state.correlationId}
    >
      <form action={formAction} className="space-y-7" noValidate>
        <PreferencesFields
          reflectionTime={reflectionTime}
          reflectionTimeCustom={reflectionTimeCustom}
          motivationStyle={motivationStyle}
          timezone={timezone}
          onReflectionTimeChange={onReflectionTimeChange}
          onReflectionTimeCustomChange={onReflectionTimeCustomChange}
          onMotivationStyleChange={onMotivationStyleChange}
        />

        <div className="flex flex-wrap items-center gap-3">
          <SubmitButton variant="momentum" size="lg" pendingLabel="Saving…">
            Save & continue
          </SubmitButton>
          <Button type="button" variant="ghost" onClick={onSkip}>
            Skip for now
          </Button>
        </div>
      </form>
    </StepShell>
  );
}
