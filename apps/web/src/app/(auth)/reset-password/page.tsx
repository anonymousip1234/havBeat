import type { Metadata } from "next";
import Link from "next/link";

import { ResetPasswordForm } from "@/components/features/auth/ResetPasswordForm";
import { Alert } from "@/components/ui/alert";
import { resetPasswordAction } from "@/lib/actions/auth";

export const metadata: Metadata = { title: "Set a new password" };

export default async function ResetPasswordPage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string }>;
}) {
  const { token } = await searchParams;

  return (
    <div>
      <h1 className="text-2xl font-semibold tracking-tight">Set a new password</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        Choose a new password for your account.
      </p>

      <div className="mt-8">
        {token ? (
          <ResetPasswordForm token={token} action={resetPasswordAction} />
        ) : (
          <div className="space-y-4">
            <Alert variant="destructive">
              This reset link is missing its token. Check the link in your email, or
              request a new one.
            </Alert>
            <Link
              href="/forgot-password"
              className="text-sm font-medium text-momentum hover:underline"
            >
              Request a new reset link
            </Link>
          </div>
        )}
      </div>
    </div>
  );
}
