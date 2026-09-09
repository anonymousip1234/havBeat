"use client";

import Link from "next/link";
import { useActionState } from "react";

import { Alert } from "@/components/ui/alert";
import { FormErrorBanner } from "@/components/ui/form-error-banner";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { idleFormState, type FormState } from "@/lib/actions/types";

import { FieldError } from "./FieldError";
import { SubmitButton } from "./SubmitButton";

export type ResetPasswordFormAction = (
  state: FormState,
  formData: FormData,
) => Promise<FormState>;

/**
 * The token travels as a hidden field, read once from the page's own `?token=` query
 * param — this form never re-derives or validates its shape client-side; the API is the
 * only authority on whether it's still good, and an invalid/expired/already-used token
 * all render as the same generic error (see `app/services/auth_service.py`'s
 * `reset_password` docstring).
 */
export function ResetPasswordForm({
  token,
  action,
}: {
  token: string;
  action: ResetPasswordFormAction;
}) {
  const [state, formAction] = useActionState(action, idleFormState);

  if (state.status === "success") {
    return (
      <div className="space-y-4">
        <Alert>{state.message}</Alert>
        <Link href="/login" className="text-sm font-medium text-momentum hover:underline">
          Sign in
        </Link>
      </div>
    );
  }

  return (
    <form action={formAction} className="space-y-5" noValidate>
      <input type="hidden" name="token" value={token} />

      {state.status === "error" && state.message ? (
        <FormErrorBanner message={state.message} correlationId={state.correlationId} />
      ) : null}

      <div className="space-y-2">
        <Label htmlFor="new_password">New password</Label>
        <Input
          id="new_password"
          name="new_password"
          type="password"
          autoComplete="new-password"
          required
          minLength={8}
          aria-describedby={
            state.fieldErrors?.new_password
              ? "new-password-hint new-password-error"
              : "new-password-hint"
          }
        />
        <p id="new-password-hint" className="text-xs text-muted-foreground">
          At least 8 characters, with either mixed case or a digit.
        </p>
        <FieldError id="new-password-error" message={state.fieldErrors?.new_password} />
      </div>

      <SubmitButton variant="momentum" className="w-full" pendingLabel="Changing password…">
        Set new password
      </SubmitButton>
    </form>
  );
}
