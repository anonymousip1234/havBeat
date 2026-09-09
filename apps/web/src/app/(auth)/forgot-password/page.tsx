import type { Metadata } from "next";
import Link from "next/link";

import { ForgotPasswordForm } from "@/components/features/auth/ForgotPasswordForm";
import { forgotPasswordAction } from "@/lib/actions/auth";

export const metadata: Metadata = { title: "Reset your password" };

export default function ForgotPasswordPage() {
  return (
    <div>
      <h1 className="text-2xl font-semibold tracking-tight">Reset your password</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        Enter the email on your account and we&apos;ll send you a link to set a new one.
      </p>

      <div className="mt-8">
        <ForgotPasswordForm action={forgotPasswordAction} />
      </div>

      <p className="mt-6 text-sm text-muted-foreground">
        Remembered it after all?{" "}
        <Link href="/login" className="font-medium text-momentum hover:underline">
          Sign in
        </Link>
      </p>
    </div>
  );
}
