"use client";

import { useActionState, useEffect } from "react";

import { SubmitButton } from "@/components/features/auth/SubmitButton";
import { ToggleChip } from "@/components/ui/toggle-chip";
import type { OnboardingState } from "@/lib/api/types";
import type { OnboardingStepState } from "@/lib/actions/onboarding";

import { MAX_SELECTIONS } from "./options";
import { StepShell } from "./StepShell";

const idle: OnboardingStepState = { status: "idle" };

/**
 * Shared implementation for the two "select up to 3, no duplicates" stages (What
 * Matters / What's Holding You Back). One generic component rather than two near-copies
 * — the only things that differ between the stages are copy, the option list, the field
 * name, and which Server Action to call.
 */
export function ChipSelectStep<Value extends string>({
  fieldName,
  title,
  description,
  options,
  values,
  onChange,
  action,
  onBack,
  onSuccess,
}: {
  fieldName: string;
  title: string;
  description: string;
  options: { value: Value; label: string }[];
  values: Value[];
  onChange: (values: Value[]) => void;
  action: (state: OnboardingStepState, formData: FormData) => Promise<OnboardingStepState>;
  onBack: () => void;
  onSuccess: (state: OnboardingState) => void;
}) {
  const [state, formAction] = useActionState(action, idle);

  useEffect(() => {
    if (state.status === "success" && state.data) onSuccess(state.data);
  }, [state, onSuccess]);

  const atMax = values.length >= MAX_SELECTIONS;

  function toggle(value: Value, pressed: boolean) {
    if (pressed) {
      if (!atMax) onChange([...values, value]);
    } else {
      onChange(values.filter((existing) => existing !== value));
    }
  }

  return (
    <StepShell
      title={title}
      description={description}
      onBack={onBack}
      error={state.status === "error" ? state.message : undefined}
      correlationId={state.correlationId}
    >
      <form action={formAction} className="space-y-6" noValidate>
        {values.map((value) => (
          <input key={value} type="hidden" name={fieldName} value={value} />
        ))}

        <div className="flex flex-wrap gap-2.5" role="group" aria-label={title}>
          {options.map((option) => {
            const pressed = values.includes(option.value);
            return (
              <ToggleChip
                key={option.value}
                pressed={pressed}
                disabled={!pressed && atMax}
                onPressedChange={(next) => toggle(option.value, next)}
              >
                {option.label}
              </ToggleChip>
            );
          })}
        </div>

        <p className="text-xs text-muted-foreground" aria-live="polite">
          {values.length} of {MAX_SELECTIONS} selected
          {atMax ? " — that's the max for now. You can change this later." : "."}
        </p>

        <SubmitButton variant="momentum" size="lg" pendingLabel="Saving…">
          Continue
        </SubmitButton>
      </form>
    </StepShell>
  );
}
