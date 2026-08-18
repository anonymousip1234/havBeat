import type { Metadata } from "next";
import Link from "next/link";

import { RegisterForm } from "@/components/features/auth/RegisterForm";
import { registerAction } from "@/lib/actions/auth";

export const metadata: Metadata = { title: "Create your account" };

export default function RegisterPage() {
  return (
    <div>
      <h1 className="text-2xl font-semibold tracking-tight">Start your record</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        One account, one honest history of what you actually did.
      </p>

      <div className="mt-8">
        <RegisterForm action={registerAction} />
      </div>

      <p className="mt-6 text-sm text-muted-foreground">
        Already have an account?{" "}
        <Link href="/login" className="font-medium text-momentum hover:underline">
          Sign in
        </Link>
      </p>
    </div>
  );
}
