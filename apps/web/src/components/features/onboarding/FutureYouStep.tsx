"use client";

import { useActionState, useEffect } from "react";

import { FieldError } from "@/components/features/auth/FieldError";
import { SubmitButton } from "@/components/features/auth/SubmitButton";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import type { OnboardingState } from "@/lib/api/types";
import type { OnboardingStepState } from "@/lib/actions/onboarding";

import { StepShell } from "./StepShell";

const idle: OnboardingStepState = { status: "idle" };

/** Sanity ceilings matching the schema layer's — the service's real 2000/1000-char
 * limits are what actually reject a too-long submission (see the API's onboarding
 * plan), so these are just what the textarea's own `maxLength` stops you from typing. */
const STATEMENT_MAX = 2000;
const PRIDE_MAX = 1000;

export function FutureYouStep({
  statement,
  prideStatement,
  onStatementChange,
  onPrideStatementChange,
  action,
  onBack,
  onSuccess,
}: {
  statement: string;
  prideStatement: string;
  onStatementChange: (value: string) => void;
  onPrideStatementChange: (value: string) => void;
  action: (state: OnboardingStepState, formData: FormData) => Promise<OnboardingStepState>;
  onBack: () => void;
  onSuccess: (state: OnboardingState) => void;
}) {
  const [state, formAction] = useActionState(action, idle);

  useEffect(() => {
    if (state.status === "success" && state.data) onSuccess(state.data);
  }, [state, onSuccess]);

  return (
    <StepShell
      title="Imagine yourself 12 months from now."
      description="Who do you want to become? This is yours — it's never sent to the assistant as an instruction, only ever as something about you to understand."
      onBack={onBack}
      error={state.status === "error" ? state.message : undefined}
      correlationId={state.correlationId}
    >
      <form action={formAction} className="space-y-6" noValidate>
        <div className="space-y-2">
          <Label htmlFor="future_you_statement">Who do you want to become?</Label>
          <Textarea
            id="future_you_statement"
            name="future_you_statement"
            required
            maxLength={STATEMENT_MAX}
            rows={4}
            value={statement}
            onChange={(event) => onStatementChange(event.target.value)}
            placeholder="A disciplined professional who has developed strong AI skills, improved my health, and built a better financial future."
            aria-describedby="future_you_statement-count future_you_statement-error"
          />
          <div className="flex items-center justify-between">
            <FieldError
              id="future_you_statement-error"
              message={state.fieldErrors?.future_you_statement}
            />
            <p id="future_you_statement-count" className="text-xs text-muted-foreground">
              {statement.length} / {STATEMENT_MAX}
            </p>
          </div>
        </div>

        <div className="space-y-2">
          <Label htmlFor="pride_statement">
            What would make you proud of yourself one year from now?{" "}
            <span className="font-normal text-muted-foreground">(optional)</span>
          </Label>
          <Textarea
            id="pride_statement"
            name="pride_statement"
            maxLength={PRIDE_MAX}
            rows={3}
            value={prideStatement}
            onChange={(event) => onPrideStatementChange(event.target.value)}
            placeholder="I stayed consistent even on the hard weeks."
            aria-describedby="pride_statement-count"
          />
          <p id="pride_statement-count" className="text-right text-xs text-muted-foreground">
            {prideStatement.length} / {PRIDE_MAX}
          </p>
        </div>

        <SubmitButton variant="momentum" size="lg" pendingLabel="Saving…">
          Continue
        </SubmitButton>
      </form>
    </StepShell>
  );
}
