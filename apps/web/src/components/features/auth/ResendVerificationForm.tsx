"use client";

import { useActionState } from "react";

import { Alert } from "@/components/ui/alert";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { idleFormState, type FormState } from "@/lib/actions/types";

import { SubmitButton } from "./SubmitButton";

export type ResendVerificationFormAction = (
  state: FormState,
  formData: FormData,
) => Promise<FormState>;

/**
 * Same enumeration-safety shape as the forgot-password form: the outward response is
 * identical whether the address is unknown, already verified, or genuinely resent.
 */
export function ResendVerificationForm({ action }: { action: ResendVerificationFormAction }) {
  const [state, formAction] = useActionState(action, idleFormState);

  if (state.status === "success") {
    return <Alert>{state.message}</Alert>;
  }

  return (
    <form action={formAction} className="space-y-3">
      <Label htmlFor="resend-email" className="sr-only">
        Email
      </Label>
      <Input
        id="resend-email"
        name="email"
        type="email"
        autoComplete="email"
        required
        placeholder="you@example.com"
      />
      <SubmitButton variant="outline" size="sm" pendingLabel="Sending…">
        Resend verification email
      </SubmitButton>
    </form>
  );
}
