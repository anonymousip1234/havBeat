"use client";

import { useActionState, useEffect, useState } from "react";

import { FormErrorBanner } from "@/components/ui/form-error-banner";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { idleFormState } from "@/lib/actions/types";

import { FieldError } from "./FieldError";
import { SubmitButton } from "./SubmitButton";
import type { AuthFormAction } from "./LoginForm";

/**
 * Registration.
 *
 * The timezone field matters more than it looks: the API computes and then **freezes**
 * `local_date` from it on every log you write, so we detect it from the browser and show the
 * user what we detected rather than silently defaulting them to UTC.
 */
export function RegisterForm({ action }: { action: AuthFormAction }) {
  const [state, formAction] = useActionState(action, idleFormState);
  const [timezone, setTimezone] = useState("UTC");

  useEffect(() => {
    try {
      const detected = Intl.DateTimeFormat().resolvedOptions().timeZone;
      if (detected) setTimezone(detected);
    } catch {
      /* keep UTC */
    }
  }, []);

  return (
    <form action={formAction} className="space-y-5" noValidate>
      {state.status === "error" && state.message ? (
        <FormErrorBanner message={state.message} correlationId={state.correlationId} />
      ) : null}

      <div className="space-y-2">
        <Label htmlFor="display_name">Name</Label>
        <Input
          id="display_name"
          name="display_name"
          autoComplete="name"
          placeholder="What should we call you?"
          aria-describedby={state.fieldErrors?.display_name ? "display_name-error" : undefined}
        />
        <FieldError id="display_name-error" message={state.fieldErrors?.display_name} />
      </div>

      <div className="space-y-2">
        <Label htmlFor="email">Email</Label>
        <Input
          id="email"
          name="email"
          type="email"
          autoComplete="email"
          required
          aria-describedby={state.fieldErrors?.email ? "email-error" : undefined}
        />
        <FieldError id="email-error" message={state.fieldErrors?.email} />
      </div>

      <div className="space-y-2">
        <Label htmlFor="password">Password</Label>
        <Input
          id="password"
          name="password"
          type="password"
          autoComplete="new-password"
          required
          minLength={8}
          aria-describedby={
            state.fieldErrors?.password ? "password-hint password-error" : "password-hint"
          }
        />
        <p id="password-hint" className="text-xs text-muted-foreground">
          At least 8 characters, with either mixed case or a digit.
        </p>
        <FieldError id="password-error" message={state.fieldErrors?.password} />
      </div>

      <input type="hidden" name="timezone" value={timezone} />
      <p className="text-xs text-muted-foreground">
        Your days will be counted in <span className="font-medium text-foreground">{timezone}</span>
        . You can change this later in settings; past days stay as they were recorded.
      </p>

      <SubmitButton variant="momentum" className="w-full" pendingLabel="Creating your account…">
        Create account
      </SubmitButton>
    </form>
  );
}
