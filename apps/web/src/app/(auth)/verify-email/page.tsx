import type { Metadata } from "next";

import { VerifyEmailForm } from "@/components/features/auth/VerifyEmailForm";
import { resendVerificationAction, verifyEmailAction } from "@/lib/actions/auth";

export const metadata: Metadata = { title: "Verify your email" };

export default async function VerifyEmailPage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string }>;
}) {
  const { token } = await searchParams;

  return (
    <div>
      <h1 className="text-2xl font-semibold tracking-tight">Verify your email</h1>

      <div className="mt-8">
        <VerifyEmailForm
          token={token ?? null}
          action={verifyEmailAction}
          resendAction={resendVerificationAction}
        />
      </div>
    </div>
  );
}
