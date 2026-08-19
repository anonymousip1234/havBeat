"use client";

import { useActionState, useEffect } from "react";
import { Plus, X } from "lucide-react";

import { SubmitButton } from "@/components/features/auth/SubmitButton";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { OnboardingActionsResult } from "@/lib/api/types";
import type { OnboardingActionsStepState } from "@/lib/actions/onboarding";

import { MAX_ACTIONS, MIN_ACTIONS } from "./options";
import { StepShell } from "./StepShell";

const idle: OnboardingActionsStepState = { status: "idle" };

const PLACEHOLDERS = [
  "e.g. Exercise 30 minutes",
  "e.g. Read for 20 minutes",
  "e.g. Plan tomorrow before bed",
  "e.g. Drink 2 litres of water",
  "e.g. No phone for the first hour",
  "e.g. Practice for 1 hour",
  "e.g. Journal for 5 minutes",
];

/**
 * Stage 5, part 2 — actions for the goal `GoalStep` just created.
 *
 * No `onBack`: the goal already exists server-side by the time this renders (creation
 * is idempotent, so a resubmitted goal step would just replay the same goal rather than
 * let you rename it here) — offering a "back to goal" control would invite an edit that
 * silently would not take effect, which is exactly the silent-data-loss failure mode
 * onboarding needs to avoid. Renaming the goal after this point uses the ordinary
 * `PATCH /goals/{id}` from the goal's own page.
 */
export function ActionsStep({
  goalTitle,
  titles,
  onTitlesChange,
  action,
  onSuccess,
}: {
  goalTitle: string;
  titles: string[];
  onTitlesChange: (titles: string[]) => void;
  action: (
    state: OnboardingActionsStepState,
    formData: FormData,
  ) => Promise<OnboardingActionsStepState>;
  onSuccess: (result: OnboardingActionsResult) => void;
}) {
  const [state, formAction] = useActionState(action, idle);

  useEffect(() => {
    if (state.status === "success" && state.data) onSuccess(state.data);
  }, [state, onSuccess]);

  const filledCount = titles.filter((title) => title.trim().length > 0).length;
  const atMax = titles.length >= MAX_ACTIONS;

  function updateAt(index: number, value: string) {
    onTitlesChange(titles.map((title, i) => (i === index ? value : title)));
  }

  function addRow() {
    if (!atMax) onTitlesChange([...titles, ""]);
  }

  function removeAt(index: number) {
    onTitlesChange(titles.filter((_, i) => i !== index));
  }

  return (
    <StepShell
      title="Turn it into a routine."
      description={`Break "${goalTitle}" into ${MIN_ACTIONS}–${MAX_ACTIONS} concrete, repeatable actions — small enough that you could actually do them today.`}
      error={state.status === "error" ? state.message : undefined}
      correlationId={state.correlationId}
    >
      <p className="text-xs text-muted-foreground">
        Every action here repeats <span className="font-medium text-foreground">daily</span> —
        that&apos;s the only frequency havBeat supports right now.
      </p>

      <form action={formAction} className="mt-5 space-y-5" noValidate>
        <ul className="space-y-2.5">
          {titles.map((title, index) => (
            <li key={index} className="flex items-center gap-2">
              <Input
                name="action_title"
                value={title}
                onChange={(event) => updateAt(index, event.target.value)}
                placeholder={PLACEHOLDERS[index % PLACEHOLDERS.length] ?? "e.g. A small daily action"}
                maxLength={200}
                aria-label={`Action ${index + 1}, repeats daily`}
              />
              {titles.length > MIN_ACTIONS ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={() => removeAt(index)}
                  aria-label={`Remove action ${index + 1}`}
                >
                  <X className="h-4 w-4" />
                </Button>
              ) : (
                <span className="w-10 shrink-0" aria-hidden />
              )}
            </li>
          ))}
        </ul>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <Button type="button" variant="outline" size="sm" onClick={addRow} disabled={atMax}>
            <Plus className="h-4 w-4" /> Add another action
          </Button>
          <p className="text-xs text-muted-foreground" aria-live="polite">
            {atMax
              ? `Maximum of ${MAX_ACTIONS} reached — you can add more later from the goal page.`
              : `${filledCount} of ${MIN_ACTIONS}–${MAX_ACTIONS} actions`}
          </p>
        </div>

        <SubmitButton variant="momentum" size="lg" pendingLabel="Creating your actions…">
          Continue
        </SubmitButton>
      </form>
    </StepShell>
  );
}
