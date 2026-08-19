import type { Metadata } from "next";
import { Construction } from "lucide-react";

import { PreferencesEditor } from "@/components/features/settings/PreferencesEditor";
import { PageHeader } from "@/components/layout/PageHeader";
import { getCurrentUser } from "@/lib/api/auth";
import { startOnboarding } from "@/lib/api/onboarding";

export const metadata: Metadata = { title: "Settings" };
export const dynamic = "force-dynamic";

/**
 * Settings.
 *
 * `startOnboarding` — the same idempotent get-or-create every onboarding step already
 * relies on — is what makes the personalization card work here even for a user who
 * never finished (or never started) the onboarding wizard: there is no separate "has
 * this user got a preferences row yet" question to answer, just the one profile every
 * other onboarding write already get-or-creates.
 *
 * Account fields (display name, timezone, password) are a later phase; only
 * personalization is real here.
 */
export default async function SettingsPage() {
  const [state, user] = await Promise.all([startOnboarding(), getCurrentUser()]);

  return (
    <div className="mx-auto max-w-3xl px-5 py-8">
      <PageHeader
        eyebrow="Account"
        title="Settings"
        description="Your display name, timezone, and password — plus how havBeat personalizes your daily check-in."
      />

      <div className="space-y-5">
        <PreferencesEditor initialState={state} timezone={user.timezone} />

        <div className="rounded-lg border border-dashed border-border p-8">
          <div className="flex items-center gap-3">
            <Construction className="h-5 w-5 text-warn" aria-hidden />
            <p className="text-base font-medium">Account settings — coming soon</p>
          </div>
          <p className="mt-2 text-sm text-muted-foreground">
            Display name, timezone, and password changes are not built yet. Nothing is being
            hidden from you — there is simply nothing here to show.
          </p>
        </div>
      </div>
    </div>
  );
}
