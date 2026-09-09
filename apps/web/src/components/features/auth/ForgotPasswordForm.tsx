"use client";

import { useActionState } from "react";

import { Alert } from "@/components/ui/alert";
import { FormErrorBanner } from "@/components/ui/form-error-banner";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { idleFormState, type FormState } from "@/lib/actions/types";

import { FieldError } from "./FieldError";
import { SubmitButton } from "./SubmitButton";

export type ForgotPasswordFormAction = (
  state: FormState,
  formData: FormData,
) => Promise<FormState>;

/**
 * Deliberately shows the exact same success state whether or not the email address is
 * actually registered — the backend already returns identical wording either way (see
 * `app/services/auth_service.py`'s `request_password_reset`), and this form never adds
 * a distinguishing hint of its own (e.g. it never says "check your inbox" in a way that
 * implies the address was found).
 */
export function ForgotPasswordForm({ action }: { action: ForgotPasswordFormAction }) {
  const [state, formAction] = useActionState(action, idleFormState);

  if (state.status === "success") {
    return <Alert>{state.message}</Alert>;
  }

  return (
    <form action={formAction} className="space-y-5" noValidate>
      {state.status === "error" && state.message ? (
        <FormErrorBanner message={state.message} correlationId={state.correlationId} />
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

      <SubmitButton variant="momentum" className="w-full" pendingLabel="Sending…">
        Send reset link
      </SubmitButton>
    </form>
  );
}
