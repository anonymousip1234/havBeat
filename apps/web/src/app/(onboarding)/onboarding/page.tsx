import type { Metadata } from "next";

import { OnboardingExperience } from "@/components/features/onboarding/OnboardingExperience";
import { BrandMark } from "@/components/layout/BrandMark";
import { getCurrentUser } from "@/lib/api/auth";
import { getGoal, listActions } from "@/lib/api/goals";
import { startOnboarding } from "@/lib/api/onboarding";
import type { Action, Goal } from "@/lib/api/types";

export const metadata: Metadata = { title: "Welcome" };
export const dynamic = "force-dynamic";

/**
 * Server Component: resolves real, authoritative state before anything renders, so the
 * client-side wizard (`OnboardingExperience`) never has to mock or guess its starting
 * point. `startOnboarding` is the idempotent get-or-create — safe to call on every
 * visit, and what makes this page resumable after a refresh or a lost connection.
 *
 * If the profile already has a primary goal, its goal and actions are fetched too
 * (through the same `@/lib/api/goals` functions every other page uses) so a user who
 * reaches Stage 5 and reloads lands exactly back where they were, with real data.
 */
export default async function OnboardingPage() {
  const [state, user] = await Promise.all([startOnboarding(), getCurrentUser()]);

  let goal: Goal | null = null;
  let actions: Action[] = [];

  if (state.primary_goal_id) {
    goal = await getGoal(state.primary_goal_id);
    const page = await listActions({ goalId: state.primary_goal_id, limit: 20 });
    actions = page.items;
  }

  return (
    <div className="relative mx-auto flex min-h-screen w-full max-w-xl flex-col justify-center px-5 py-16">
      {/* The wizard has no separate "page" per step — one route, one document — so this is
          the one page-level heading, present once regardless of which step is active. It
          names what the flow is for (onboarding/profile setup) without duplicating any
          specific step's own <h2> title (see StepShell). Visually hidden: the brand mark +
          wordmark directly below already communicates the page to sighted users, and an
          additional visible heading here would duplicate that without adding anything. */}
      <h1 className="sr-only">Set up your Future You</h1>
      <div className="aurora opacity-60" aria-hidden />
      <div className="relative">
        <div className="mb-10 flex items-center justify-center gap-2">
          <BrandMark />
          <span className="text-lg font-semibold tracking-tight">havBeat</span>
        </div>
        <OnboardingExperience
          initialState={state}
          initialGoal={goal}
          initialActions={actions}
          timezone={user.timezone}
        />
      </div>
    </div>
  );
}
