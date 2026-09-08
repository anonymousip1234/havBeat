import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Construction, Pencil } from "lucide-react";

import { PageHeader } from "@/components/layout/PageHeader";
import { GoalAnalysisSection } from "@/components/features/goal-analysis/GoalAnalysisSection";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { getGoal, listActions } from "@/lib/api/goals";
import { isApiError } from "@/lib/api/errors";
import { formatShortDate } from "@/lib/utils/dates";

export const dynamic = "force-dynamic";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ goalId: string }>;
}): Promise<Metadata> {
  const { goalId } = await params;
  try {
    const goal = await getGoal(goalId);
    return { title: goal.title };
  } catch {
    return { title: "Goal" };
  }
}

/**
 * Goal detail.
 *
 * Real data where it is cheap and already modelled — the goal itself and its actions. The parts
 * that need screens of their own (score history, per-action logging, insight generation) are
 * marked coming soon rather than mocked.
 */
export default async function GoalDetailPage({
  params,
  searchParams,
}: {
  params: Promise<{ goalId: string }>;
  searchParams: Promise<{ updated?: string }>;
}) {
  const { goalId } = await params;
  const { updated } = await searchParams;

  try {
    const [goal, actions] = await Promise.all([getGoal(goalId), listActions({ goalId })]);

    return (
      <div className="mx-auto max-w-4xl px-5 py-8">
        <PageHeader
          eyebrow="Goal"
          title={goal.title}
          description={goal.description ?? undefined}
          action={
            <Button variant="outline" asChild>
              <Link href={`/goals/${goal.id}/edit`}>
                <Pencil /> Edit
              </Link>
            </Button>
          }
        />

        {updated === "1" ? <Alert className="mb-5">Goal updated.</Alert> : null}

        <div className="grid gap-5 md:grid-cols-3">
          <Card className="md:col-span-1">
            <CardHeader>
              <CardTitle as="h2">Facts</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              <div className="flex items-center justify-between gap-3">
                <span className="text-muted-foreground">Status</span>
                <Badge variant={goal.status}>{goal.status}</Badge>
              </div>
              <div className="flex items-center justify-between gap-3">
                <span className="text-muted-foreground">Started</span>
                <span className="font-medium">{formatShortDate(goal.start_date)}</span>
              </div>
              <div className="flex items-center justify-between gap-3">
                <span className="text-muted-foreground">Target</span>
                <span className="font-medium">{formatShortDate(goal.target_date)}</span>
              </div>
              <div className="flex items-center justify-between gap-3">
                <span className="text-muted-foreground">Actions</span>
                <span className="font-medium">{actions.meta.total}</span>
              </div>
            </CardContent>
          </Card>

          <Card className="md:col-span-2">
            <CardHeader>
              <CardTitle as="h2">Actions under this goal</CardTitle>
            </CardHeader>
            <CardContent>
              {actions.items.length === 0 ? (
                <EmptyState
                  title="No actions yet"
                  description="Until this goal has at least one daily action, it has nothing to score — which is why it shows no percentage rather than 0%."
                />
              ) : (
                <ul className="space-y-2">
                  {actions.items.map((action) => (
                    <li
                      key={action.id}
                      className="flex items-center justify-between gap-3 rounded-md border border-border/60 px-3 py-2.5"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium">{action.title}</p>
                        <p className="text-xs text-muted-foreground">
                          weight {Number(action.weight)}
                          {action.target_quantity
                            ? ` · ${Number(action.target_quantity)}${action.unit ? ` ${action.unit}` : ""}`
                            : " · done / not done"}
                          {action.is_active ? "" : " · paused"}
                        </p>
                      </div>
                      <span className="shrink-0 text-xs text-muted-foreground">
                        from {formatShortDate(action.start_date)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>

        <div className="mt-5">
          <GoalAnalysisSection goalId={goal.id} />
        </div>

        <div className="mt-5 rounded-lg border border-dashed border-border p-6">
          <div className="flex items-center gap-3">
            <Construction className="h-5 w-5 text-warn" />
            <p className="text-base font-medium">Coming soon on this page</p>
          </div>
          <ul className="mt-3 space-y-1.5 text-sm text-muted-foreground">
            <li>Adding and pausing actions, including weights and quantified targets.</li>
            <li>Rule-based insights generated for this goal, with the evidence behind each.</li>
            <li>AI-generated explanations of the trends above, grounded in this same evidence.</li>
          </ul>
        </div>
      </div>
    );
  } catch (error) {
    if (isApiError(error) && error.status === 404) notFound();
    throw error;
  }
}
