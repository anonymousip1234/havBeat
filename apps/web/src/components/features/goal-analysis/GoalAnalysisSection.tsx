"use client";

import { RefreshCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { PanelBoundary } from "@/components/ui/panel-boundary";
import { Skeleton } from "@/components/ui/skeleton";
import { useGoalAnalysis } from "@/hooks/queries/useGoalAnalysis";

import { ActionsCard } from "./ActionsCard";
import { MonthCard } from "./MonthCard";
import { TodayCard } from "./TodayCard";
import { TrendCard } from "./TrendCard";
import { WeekCard } from "./WeekCard";

/**
 * The Goal Analysis Dashboard — answers "how am I doing today", "how consistent am I",
 * "which actions am I doing well", "where am I struggling", and "am I becoming better"
 * for one goal, from one deterministic backend response (`GET /goals/{id}/dashboard`).
 *
 * Loading and error are handled once, here, for the section as a whole — this is a
 * single query, unlike the home dashboard's independently-loading panels — but every
 * empty/insufficient-data state below that point is each card's own, honest reading of
 * its own slice of the response (see each card's `has_data`/`INSUFFICIENT_DATA`
 * handling). Nothing here ever substitutes a fabricated number for a missing one.
 */
export function GoalAnalysisSection({ goalId }: { goalId: string }) {
  const { data, isLoading, errorMessage, refetch } = useGoalAnalysis(goalId);

  return (
    <PanelBoundary label="Goal analysis">
      <section aria-label="Goal analysis" className="space-y-5">
        {isLoading ? (
          <GoalAnalysisSkeleton />
        ) : errorMessage ? (
          <Card>
            <CardContent className="flex flex-col items-start gap-3 pt-5 text-sm">
              <p className="text-muted-foreground">
                Goal analysis could not be loaded. {errorMessage}
              </p>
              <Button size="sm" variant="outline" onClick={refetch}>
                <RefreshCw /> Try again
              </Button>
            </CardContent>
          </Card>
        ) : data ? (
          <div className="grid gap-5 lg:grid-cols-2">
            <TodayCard today={data.today} />
            <WeekCard week={data.week} />
            <MonthCard month={data.month} />
            <TrendCard trend={data.trend} />
            <div className="lg:col-span-2">
              <ActionsCard actions={data.actions} />
            </div>
          </div>
        ) : null}
      </section>
    </PanelBoundary>
  );
}

function GoalAnalysisSkeleton() {
  return (
    <div className="grid gap-5 lg:grid-cols-2" aria-hidden>
      {Array.from({ length: 4 }).map((_, index) => (
        <Card key={index}>
          <CardHeader>
            <Skeleton className="h-4 w-24" />
          </CardHeader>
          <CardContent className="space-y-3">
            <Skeleton className="h-8 w-32" />
            <Skeleton className="h-4 w-full" />
          </CardContent>
        </Card>
      ))}
      <div className="lg:col-span-2">
        <Card>
          <CardHeader>
            <Skeleton className="h-4 w-24" />
          </CardHeader>
          <CardContent className="space-y-2">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
