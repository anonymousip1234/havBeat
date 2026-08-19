"use client";

import { useActionState, useEffect, useState } from "react";
import { CheckCircle2 } from "lucide-react";

import { SubmitButton } from "@/components/features/auth/SubmitButton";
import { PreferencesFields } from "@/components/features/onboarding/PreferencesFields";
import { Alert } from "@/components/ui/alert";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { savePreferencesAction, type OnboardingStepState } from "@/lib/actions/onboarding";
import type { MotivationStyle, OnboardingState, ReflectionTimePreference } from "@/lib/api/types";

const idle: OnboardingStepState = { status: "idle" };

/**
 * "Editable later," made concrete: the exact same optional call `PreferencesStep`
 * makes during onboarding (`savePreferencesAction` -> `PATCH /onboarding/preferences`
 * on the one `OnboardingProfile` row), just reachable from Settings instead. There is
 * no separate preferences table or endpoint here — reusing the mechanism is the point.
 */
export function PreferencesEditor({
  initialState,
  timezone,
}: {
  initialState: OnboardingState;
  timezone: string;
}) {
  const [state, formAction] = useActionState(savePreferencesAction, idle);
  const [reflectionTime, setReflectionTime] = useState<ReflectionTimePreference | null>(
    initialState.reflection_time_preference,
  );
  const [reflectionTimeCustom, setReflectionTimeCustom] = useState(
    initialState.reflection_time_custom ?? "",
  );
  const [motivationStyle, setMotivationStyle] = useState<MotivationStyle | null>(
    initialState.motivation_style,
  );
  // Tracks whether the form has changed since the last successful save, so "Saved"
  // never lingers next to an edit it does not actually describe.
  const [dirtySinceSave, setDirtySinceSave] = useState(false);

  useEffect(() => {
    if (state.status === "success") setDirtySinceSave(false);
  }, [state]);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Personalization</CardTitle>
        <CardDescription>
          Optional, and reused from onboarding — the same two questions, editable anytime. Nothing
          here is ever required to keep using havBeat.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form
          action={formAction}
          onChange={() => setDirtySinceSave(true)}
          className="space-y-6"
          noValidate
        >
          <PreferencesFields
            reflectionTime={reflectionTime}
            reflectionTimeCustom={reflectionTimeCustom}
            motivationStyle={motivationStyle}
            timezone={timezone}
            onReflectionTimeChange={setReflectionTime}
            onReflectionTimeCustomChange={setReflectionTimeCustom}
            onMotivationStyleChange={setMotivationStyle}
          />

          {state.status === "error" ? (
            <Alert variant="destructive">
              {state.message}
              {state.correlationId ? (
                <span className="mt-1 block text-xs opacity-70">Reference {state.correlationId}</span>
              ) : null}
            </Alert>
          ) : null}

          <div className="flex items-center gap-3">
            <SubmitButton pendingLabel="Saving…">Save preferences</SubmitButton>
            {state.status === "success" && !dirtySinceSave ? (
              <span className="inline-flex items-center gap-1.5 text-sm text-growth" role="status">
                <CheckCircle2 className="h-4 w-4" aria-hidden /> Saved
              </span>
            ) : null}
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
