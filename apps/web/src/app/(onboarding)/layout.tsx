import { redirect } from "next/navigation";

import { getCurrentUser } from "@/lib/api/auth";
import { isApiError } from "@/lib/api/errors";
import { LOGIN_PATH } from "@/lib/auth/constants";
import { hasSessionMaterial } from "@/lib/auth/session";

/**
 * Minimal authenticated chrome for the guided onboarding flow — no sidebar, no top bar.
 *
 * `(app)/layout.tsx` wraps every other authenticated page in the full `AppShell`
 * (dashboard/goals/insights/etc. nav), which would give a first-run user somewhere to
 * wander off to mid-flow. Onboarding is meant to be a single, focused path with one CTA
 * per screen (see CLAUDE.md's onboarding UX requirements), so it gets its own route
 * group instead of `(app)`'s. This performs the same real session check
 * `(app)/layout.tsx` does — `GET /auth/me`, not just the cookie-presence check
 * `middleware.ts` does — just without the shell around it.
 *
 * `middleware.ts`'s `isProtectedPath` matches on the URL (`/onboarding/...`), not the
 * route group folder, so moving this out of `(app)` does not change what is protected.
 */
export default async function OnboardingLayout({ children }: { children: React.ReactNode }) {
  if (!(await hasSessionMaterial())) redirect(LOGIN_PATH);

  try {
    await getCurrentUser();
  } catch (error) {
    if (isApiError(error) && error.isUnauthorized) redirect(LOGIN_PATH);
    throw error;
  }

  return <div className="min-h-screen bg-background">{children}</div>;
}
