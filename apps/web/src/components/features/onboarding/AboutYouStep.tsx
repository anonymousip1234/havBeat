"use client";

import { useActionState, useEffect } from "react";

import { SubmitButton } from "@/components/features/auth/SubmitButton";
import type { LifeStage, OnboardingState } from "@/lib/api/types";
import type { OnboardingStepState } from "@/lib/actions/onboarding";
import { cn } from "@/lib/utils/cn";

import { LIFE_STAGE_OPTIONS } from "./options";
import { StepShell } from "./StepShell";

const idle: OnboardingStepState = { status: "idle" };

export function AboutYouStep({
  value,
  onChange,
  action,
  onSuccess,
}: {
  value: LifeStage | null;
  onChange: (value: LifeStage) => void;
  action: (state: OnboardingStepState, formData: FormData) => Promise<OnboardingStepState>;
  onSuccess: (state: OnboardingState) => void;
}) {
  const [state, formAction] = useActionState(action, idle);

  useEffect(() => {
    if (state.status === "success" && state.data) onSuccess(state.data);
  }, [state, onSuccess]);

  return (
    <StepShell
      title="What best describes you?"
      description="Pick whichever fits today. You can be more than one of these at once — it never limits which goals you can set."
      error={state.status === "error" ? state.message : undefined}
      correlationId={state.correlationId}
    >
      <form action={formAction} className="space-y-7" noValidate>
        <fieldset className="grid gap-3 sm:grid-cols-2">
          <legend className="sr-only">What best describes you?</legend>
          {LIFE_STAGE_OPTIONS.map((option) => (
            <label
              key={option.value}
              className={cn(
                "flex min-h-[3.25rem] cursor-pointer items-center gap-3 rounded-lg border px-4 py-3 text-sm font-medium transition-colors focus-within:ring-2 focus-within:ring-ring focus-within:ring-offset-2 focus-within:ring-offset-background",
                value === option.value
                  ? "border-transparent bg-gradient-future text-white shadow-sm"
                  : "border-input bg-background hover:bg-muted",
              )}
            >
              <input
                type="radio"
                name="life_stage"
                value={option.value}
                checked={value === option.value}
                onChange={() => onChange(option.value)}
                required
                className="sr-only"
              />
              {option.label}
            </label>
          ))}
        </fieldset>

        <SubmitButton variant="momentum" size="lg" pendingLabel="Saving…">
          Continue
        </SubmitButton>
      </form>
    </StepShell>
  );
}
