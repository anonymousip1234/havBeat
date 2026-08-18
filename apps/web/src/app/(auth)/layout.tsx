import Link from "next/link";

import { BrandMark } from "@/components/layout/BrandMark";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="relative grid min-h-screen lg:grid-cols-[1.1fr_1fr]">
      {/* Narrative side — keeps the promise visible while signing in. */}
      <aside className="relative hidden overflow-hidden border-r border-border/60 p-12 lg:flex lg:flex-col lg:justify-between">
        <div className="aurora animate-breathe" />
        <Link href="/" className="relative z-10 flex items-center gap-2">
          <BrandMark />
          <span className="text-lg font-semibold tracking-tight">havBeat</span>
        </Link>
        <div className="relative z-10 max-w-md">
          <h2 className="text-4xl font-semibold leading-tight tracking-tight">
            Create Your <span className="text-gradient-future">Future YOU</span>
          </h2>
          <p className="mt-4 text-muted-foreground">
            Today&apos;s you → actions → patterns → insights → future you. Nothing in that chain is
            guessed on your behalf.
          </p>
        </div>
        <p className="relative z-10 text-xs text-muted-foreground">
          Your data stays yours. The assistant can read it, and can never change it without you
          confirming.
        </p>
      </aside>

      <main className="flex items-center justify-center px-6 py-16">
        <div className="w-full max-w-sm">
          <Link href="/" className="mb-8 flex items-center gap-2 lg:hidden">
            <BrandMark />
            <span className="text-lg font-semibold tracking-tight">havBeat</span>
          </Link>
          {children}
        </div>
      </main>
    </div>
  );
}
