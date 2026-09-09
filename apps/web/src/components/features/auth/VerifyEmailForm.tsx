"use client";

import Link from "next/link";
import { useActionState } from "react";

import { Alert } from "@/components/ui/alert";
import { idleFormState, type FormState } from "@/lib/actions/types";

import { ResendVerificationForm, type ResendVerificationFormAction } from "./ResendVerificationForm";
import { SubmitButton } from "./SubmitButton";

export type VerifyEmailFormAction = (state: FormState, formData: FormData) => Promise<FormState>;

/**
 * One explicit button, not an automatic verify-on-load — a mail client or link-preview
 * scanner that pre-fetches the emailed URL only ever renders this page; it does not
 * click buttons or submit forms, so it cannot burn the single-use token before the real
 * user does. The cost is one extra click; the benefit is the token surviving until the
 * person it was sent to actually acts on it.
 */
export function VerifyEmailForm({
  token,
  action,
  resendAction,
}: {
  token: string | null;
  action: VerifyEmailFormAction;
  resendAction: ResendVerificationFormAction;
}) {
  const [state, formAction] = useActionState(action, idleFormState);

  if (!token) {
    return (
      <Alert variant="destructive">
        This verification link is missing its token. Check the link in your email, or
        request a new one below.
      </Alert>
    );
  }

  if (state.status === "success") {
    return (
      <div className="space-y-4">
        <Alert>{state.message}</Alert>
        <Link href="/dashboard" className="text-sm font-medium text-momentum hover:underline">
          Go to your dashboard
        </Link>
      </div>
    );
  }

  if (state.status === "error") {
    return (
      <div className="space-y-5">
        <Alert variant="destructive">{state.message}</Alert>
        <div className="space-y-2">
          <p className="text-sm text-muted-foreground">Request a new verification link:</p>
          <ResendVerificationForm action={resendAction} />
        </div>
      </div>
    );
  }

  return (
    <form action={formAction} className="space-y-5">
      <input type="hidden" name="token" value={token} />
      <p className="text-sm text-muted-foreground">
        Click below to confirm this is your email address.
      </p>
      <SubmitButton variant="momentum" className="w-full" pendingLabel="Verifying…">
        Verify my email
      </SubmitButton>
    </form>
  );
}
