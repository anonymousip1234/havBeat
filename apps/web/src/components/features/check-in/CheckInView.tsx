"use client";

import * as React from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { queryKeys } from "@/hooks/queries/keys";
import { toPanelState, useTodayQuery } from "@/hooks/queries/useDashboardData";
import type { ActionLogWithMetric, TodayActionEntry } from "@/lib/api/types";
import { formatLongDate } from "@/lib/utils/dates";

import { ActionCheckInRow } from "./ActionCheckInRow";
import { CheckInExplainer } from "./CheckInExplainer";
import { TodayScorePanel } from "./TodayScorePanel";

interface LiveScore {
  score: string | null;
  scoringAlgorithmVersion: string;
}

function groupByGoal(entries: TodayActionEntry[]): Array<{ goalId: string; goalTitle: string; entries: TodayActionEntry[] }> {
  const order: string[] = [];
  const byGoal = new Map<string, { goalId: string; goalTitle: string; entries: TodayActionEntry[] }>();
  for (const entry of entries) {
    const existing = byGoal.get(entry.goal_id);
    if (existing) {
      existing.entries.push(entry);
    } else {
      byGoal.set(entry.goal_id, { goalId: entry.goal_id, goalTitle: entry.goal_title, entries: [entry] });
      order.push(entry.goal_id);
    }
  }
  return order.map((goalId) => byGoal.get(goalId)!);
}

/**
 * The real daily check-in — this *is* the "today's actions/check-in" step onboarding's
 * "Start My havBeat" hands off to. It reuses the existing action-log and scoring system
 * end to end: `useTodayQuery` reads the same `/api/bff/today` the dashboard reads, and
 * every write goes through `logActionAction` -> `POST /action-logs`, the one validated
 * write path. Nothing here computes a score itself.
 */
export function CheckInView() {
  const queryClient = useQueryClient();
  const today = toPanelState(useTodayQuery());
  const [liveScores, setLiveScores] = React.useState<Record<string, LiveScore>>({});

  function handleLogged(goalId: string, result: ActionLogWithMetric) {
    setLiveScores((previous) => ({
      ...previous,
      [goalId]: { score: result.daily_score, scoringAlgorithmVersion: result.scoring_algorithm_version },
    }));
    // Today's list (dashboard + this page) and cross-goal momentum both depend on what
    // was just written — refetch rather than hand-patch the cache, since a correction
    // can also change a superseded log elsewhere in the same response.
    void queryClient.invalidateQueries({ queryKey: queryKeys.today });
    void queryClient.invalidateQueries({ queryKey: queryKeys.metricsSummary });
  }

  if (today.isLoading) {
    return (
      <div className="space-y-5">
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  }

  if (today.errorMessage) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-muted-foreground">
          Today&apos;s actions could not be loaded. {today.errorMessage}
        </p>
        <Button size="sm" variant="outline" onClick={today.refetch}>
          <RefreshCw /> Try again
        </Button>
      </div>
    );
  }

  const payload = today.data;
  if (!payload || payload.actions.length === 0) {
    return (
      <EmptyState
        title="Nothing is due today"
        description="Actions appear here once a goal has at least one daily action that has started."
        action={
          <Button size="sm" variant="momentum" asChild>
            <Link href="/goals">Review your goals</Link>
          </Button>
        }
      />
    );
  }

  const groups = groupByGoal(payload.actions);

  return (
    <div className="space-y-5">
      <CheckInExplainer />

      {groups.map((group) => (
        <Card key={group.goalId}>
          <CardHeader className="flex-row items-baseline justify-between space-y-0">
            <CardTitle as="h2">{group.goalTitle}</CardTitle>
            <span className="text-xs text-muted-foreground">{formatLongDate(payload.local_date)}</span>
          </CardHeader>
          <CardContent className="space-y-3">
            <TodayScorePanel
              goalTitle={group.goalTitle}
              liveScore={liveScores[group.goalId] ?? null}
              hasPriorLogToday={group.entries.some((entry) => entry.log !== null)}
            />
            <ul className="space-y-2">
              {group.entries.map(({ action, log }) => (
                <ActionCheckInRow key={action.id} action={action} log={log} onLogged={handleLogged} />
              ))}
            </ul>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}
