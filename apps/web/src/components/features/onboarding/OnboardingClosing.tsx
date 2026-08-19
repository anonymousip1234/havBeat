"use client";

import * as React from "react";
import Link from "next/link";
import { Loader2, PartyPopper, RotateCcw } from "lucide-react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { completeOnboardingAction } from "@/lib/actions/onboarding";
import type { Action, Goal, OnboardingState } from "@/lib/api/types";

/**
 * What the user sees once the goal and its actions both exist.
 *
 * This is also where onboarding actually finishes: it calls `POST /onboarding/complete`
 * itself (not the actions step) so that "the goal and actions are visibly here" and
 * "the server marked this done" are the same moment, not two things that can drift
 * apart. The API re-verifies both actually exist before agreeing (see
 * `OnboardingService.complete`), so nothing here can mark completion that is not true.
 *
 * If completion fails (a dropped connection, a transient 5xx), the goal and actions
 * that already exist are entirely unaffected — this only retries the one remaining
 * call, and shows exactly that rather than a generic error.
 */
export function OnboardingClosing({
  goal,
  actions,
  alreadyCompleted,
  onCompleted,
}: {
  goal: Goal;
  actions: Action[];
  alreadyCompleted: boolean;
  onCompleted: (state: OnboardingState) => void;
}) {
  const [status, setStatus] = React.useState<"pending" | "error" | "done">(
    alreadyCompleted ? "done" : "pending",
  );
  const [error, setError] = React.useState<{
    message: string;
    correlationId?: string | null;
  } | null>(null);

  const attempt = React.useCallback(async () => {
    setStatus("pending");
    setError(null);
    const result = await completeOnboardingAction();
    if (result.status === "success" && result.data) {
      setStatus("done");
      onCompleted(result.data);
    } else {
      setStatus("error");
      setError({
        message: result.message ?? "Something went wrong.",
        correlationId: result.correlationId,
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  React.useEffect(() => {
    if (!alreadyCompleted) void attempt();
    // Fires once, when this screen first appears with a goal and its actions ready —
    // not on every re-render, and never again once `status` leaves "pending".
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="animate-rise-in text-center" role="status">
      <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-gradient-future text-white">
        <PartyPopper className="h-6 w-6" aria-hidden />
      </div>
      <h2 className="mt-5 text-2xl font-semibold tracking-tight sm:text-3xl">
        Your Future YOU starts today. 🚀
      </h2>
      <p className="mx-auto mt-2.5 max-w-md text-sm text-muted-foreground">
        You&apos;ve turned your intention into a real goal with {actions.length} action
        {actions.length === 1 ? "" : "s"} attached. You don&apos;t need to change your whole life
        tomorrow — you just need to take the right action today.
      </p>

      <div className="mx-auto mt-7 max-w-sm space-y-4 rounded-lg border border-border/70 bg-card p-5 text-left">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.14em] text-muted-foreground">
            Your goal
          </p>
          <p className="mt-1 font-medium">{goal.title}</p>
        </div>
        <div className="hairline h-px" />
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.14em] text-muted-foreground">
            Your actions
          </p>
          <ul className="mt-1 space-y-0.5">
            {actions.map((action) => (
              <li key={action.id} className="flex items-baseline justify-between gap-3 text-sm">
                <span className="text-foreground">{action.title}</span>
                <span className="shrink-0 text-xs text-muted-foreground">Daily</span>
              </li>
            ))}
          </ul>
        </div>
      </div>

      {status === "error" && error ? (
        <Alert variant="destructive" className="mx-auto mt-6 max-w-sm text-left">
          {error.message}
          {error.correlationId ? (
            <span className="mt-1 block text-xs opacity-70">Reference {error.correlationId}</span>
          ) : null}
          <Button variant="outline" size="sm" className="mt-3" onClick={() => void attempt()}>
            <RotateCcw className="h-4 w-4" /> Try again
          </Button>
        </Alert>
      ) : null}

      {status === "pending" ? (
        // A real Link cannot be natively "disabled" (an <a> stays navigable regardless
        // of the attribute) — rendered as a plain Button instead of asChild-wrapping a
        // Link, so there is no illusion of a disabled control that still navigates.
        <Button variant="momentum" size="lg" className="mt-8" disabled aria-busy="true">
          <Loader2 className="h-4 w-4 animate-spin" /> Finishing setup…
        </Button>
      ) : (
        <Button variant="momentum" size="lg" className="mt-8" asChild>
          <Link href="/dashboard">Start My havBeat →</Link>
        </Button>
      )}
    </div>
  );
}
