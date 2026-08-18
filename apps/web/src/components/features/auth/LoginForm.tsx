"use client";

import { useActionState } from "react";

import { Alert } from "@/components/ui/alert";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { idleFormState, type FormState } from "@/lib/actions/types";

import { FieldError } from "./FieldError";
import { SubmitButton } from "./SubmitButton";

export type AuthFormAction = (state: FormState, formData: FormData) => Promise<FormState>;

/**
 * Presentational: the Server Action arrives as a prop, so this component has no data-layer
 * import at all and can be rendered in a test with a stub action.
 */
export function LoginForm({
  action,
  redirectTo,
}: {
  action: AuthFormAction;
  redirectTo?: string;
}) {
  const [state, formAction] = useActionState(action, idleFormState);

  return (
    <form action={formAction} className="space-y-5" noValidate>
      {redirectTo ? <input type="hidden" name="redirect" value={redirectTo} /> : null}

      {state.status === "error" && state.message ? (
        <Alert variant="destructive">
          {state.message}
          {state.correlationId ? (
            <span className="mt-1 block text-xs opacity-70">Reference {state.correlationId}</span>
          ) : null}
        </Alert>
      ) : null}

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
          autoComplete="current-password"
          required
          aria-describedby={state.fieldErrors?.password ? "password-error" : undefined}
        />
        <FieldError id="password-error" message={state.fieldErrors?.password} />
      </div>

      <SubmitButton variant="momentum" className="w-full" pendingLabel="Signing in…">
        Sign in
      </SubmitButton>
    </form>
  );
}
