"use client";

import { useActionState, useEffect } from "react";

import { FieldError } from "@/components/features/auth/FieldError";
import { SubmitButton } from "@/components/features/auth/SubmitButton";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import type { GoalDurationBand, OnboardingGoalResult } from "@/lib/api/types";
import type { OnboardingGoalStepState } from "@/lib/actions/onboarding";
import { cn } from "@/lib/utils/cn";

import { GOAL_DURATION_OPTIONS } from "./options";
import { StepShell } from "./StepShell";

const idle: OnboardingGoalStepState = { status: "idle" };

/** Stage 5, part 1 — the goal itself. `ActionsStep` (part 2) follows once this succeeds. */
export function GoalStep({
  title,
  description,
  durationBand,
  onTitleChange,
  onDescriptionChange,
  onDurationBandChange,
  action,
  onBack,
  onSuccess,
}: {
  title: string;
  description: string;
  durationBand: GoalDurationBand | null;
  onTitleChange: (value: string) => void;
  onDescriptionChange: (value: string) => void;
  onDurationBandChange: (value: GoalDurationBand) => void;
  action: (state: OnboardingGoalStepState, formData: FormData) => Promise<OnboardingGoalStepState>;
  onBack: () => void;
  onSuccess: (result: OnboardingGoalResult) => void;
}) {
  const [state, formAction] = useActionState(action, idle);

  useEffect(() => {
    if (state.status === "success" && state.data) onSuccess(state.data);
  }, [state, onSuccess]);

  return (
    <StepShell
      title="Let's turn your intention into a goal."
      description="What is your most important goal right now?"
      onBack={onBack}
      error={state.status === "error" ? state.message : undefined}
      correlationId={state.correlationId}
    >
      <form action={formAction} className="space-y-6" noValidate>
        <div className="space-y-2">
          <Label htmlFor="title">Your goal</Label>
          <Input
            id="title"
            name="title"
            required
            maxLength={200}
            value={title}
            onChange={(event) => onTitleChange(event.target.value)}
            placeholder="e.g. Clear my competitive exam, Become better at AI, Exercise consistently"
            aria-describedby="title-error"
          />
          <FieldError id="title-error" message={state.fieldErrors?.title} />
        </div>

        <div className="space-y-2">
          <Label htmlFor="description">
            Why it matters <span className="font-normal text-muted-foreground">(optional)</span>
          </Label>
          <Textarea
            id="description"
            name="description"
            maxLength={4000}
            rows={3}
            value={description}
            onChange={(event) => onDescriptionChange(event.target.value)}
            placeholder="What changes about you if this becomes normal?"
          />
        </div>

        <fieldset className="space-y-2.5">
          <legend className="text-sm font-medium text-foreground">
            How long do you want to work toward this goal?
          </legend>
          <div className="grid gap-3 sm:grid-cols-3">
            {GOAL_DURATION_OPTIONS.map((option) => (
              <label
                key={option.value}
                className={cn(
                  "flex cursor-pointer flex-col gap-0.5 rounded-lg border px-4 py-3 text-sm font-medium transition-colors focus-within:ring-2 focus-within:ring-ring focus-within:ring-offset-2 focus-within:ring-offset-background",
                  durationBand === option.value
                    ? "border-transparent bg-gradient-future text-white shadow-sm"
                    : "border-input bg-background hover:bg-muted",
                )}
              >
                <input
                  type="radio"
                  name="duration_band"
                  value={option.value}
                  checked={durationBand === option.value}
                  onChange={() => onDurationBandChange(option.value)}
                  required
                  className="sr-only"
                />
                {option.label}
                <span
                  className={cn(
                    "text-xs font-normal",
                    durationBand === option.value ? "text-white/80" : "text-muted-foreground",
                  )}
                >
                  {option.hint}
                </span>
              </label>
            ))}
          </div>
        </fieldset>

        <SubmitButton variant="momentum" size="lg" pendingLabel="Creating your goal…">
          Continue
        </SubmitButton>
      </form>
    </StepShell>
  );
}
