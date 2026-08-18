import type { Metadata } from "next";
import Link from "next/link";

import { PageHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";

export const metadata: Metadata = { title: "Welcome" };

/**
 * Onboarding is a stub, but it is the screen a brand-new account lands on, so it does one real
 * thing: point at the single next step. No invented setup wizard, no fake progress bar.
 */
export default function OnboardingPage() {
  return (
    <div className="relative">
      <div className="aurora opacity-70" />
      <div className="relative mx-auto max-w-2xl px-5 py-12">
        <PageHeader
          eyebrow="Welcome to havBeat"
          title="Your record starts empty. That is correct."
          description="There is nothing to show you yet because you have not done anything yet — and havBeat will not pretend otherwise."
        />

        <div className="rounded-lg border border-dashed border-border p-8">
          <p className="text-base font-medium">Guided onboarding: coming soon</p>
          <p className="mt-2 text-sm text-muted-foreground">
            The full walkthrough (goal → actions → first check-in) is not built yet. Until then,
            the first step is the same one it will be afterwards.
          </p>
          <div className="mt-7 flex flex-wrap gap-3">
            <Button variant="momentum" asChild>
              <Link href="/goals/new">Create your first goal</Link>
            </Button>
            <Button variant="outline" asChild>
              <Link href="/dashboard">Go to dashboard</Link>
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
