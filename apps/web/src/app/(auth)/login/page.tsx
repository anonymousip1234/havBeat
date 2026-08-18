import type { Metadata } from "next";
import Link from "next/link";

import { LoginForm } from "@/components/features/auth/LoginForm";
import { loginAction } from "@/lib/actions/auth";

export const metadata: Metadata = { title: "Sign in" };

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ redirect?: string }>;
}) {
  const { redirect } = await searchParams;

  return (
    <div>
      <h1 className="text-2xl font-semibold tracking-tight">Welcome back</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        Pick up where your evidence left off.
      </p>

      <div className="mt-8">
        <LoginForm action={loginAction} redirectTo={redirect} />
      </div>

      <p className="mt-6 text-sm text-muted-foreground">
        No account yet?{" "}
        <Link href="/register" className="font-medium text-momentum hover:underline">
          Start with one goal
        </Link>
      </p>
    </div>
  );
}
