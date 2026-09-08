import Link from "next/link";
import { ArrowUpRight } from "lucide-react";

import { GoalProgressRing } from "@/components/features/goals/GoalProgressRing";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import type { GoalWithStats } from "@/lib/api/types";
import { formatShortDate } from "@/lib/utils/dates";

const STATUS_VARIANT = {
  active: "active",
  paused: "paused",
  achieved: "achieved",
  archived: "archived",
} as const;

/** One goal, with the rollups the list endpoint already returns. Presentational. */
export function GoalCard({ goal }: { goal: GoalWithStats }) {
  return (
    <Card className="group relative transition-shadow hover:shadow-md">
      <Link
        href={`/goals/${goal.id}`}
        className="flex items-start gap-4 p-5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
      >
        <GoalProgressRing
          score={goal.latest_daily_score}
          size={56}
          label={`Latest daily score for ${goal.title}`}
        />

        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <h3 className="truncate text-base font-semibold tracking-tight">{goal.title}</h3>
            <Badge variant={STATUS_VARIANT[goal.status]}>{goal.status}</Badge>
          </div>

          {goal.description ? (
            <p className="mt-1 line-clamp-2 text-sm text-muted-foreground">{goal.description}</p>
          ) : null}

          <dl className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted-foreground">
            <div className="flex gap-1">
              <dt>Actions</dt>
              <dd className="font-medium text-foreground">{goal.action_count}</dd>
            </div>
            <div className="flex gap-1">
              <dt>Started</dt>
              <dd className="font-medium text-foreground">{formatShortDate(goal.start_date)}</dd>
            </div>
            {goal.target_date ? (
              <div className="flex gap-1">
                <dt>Target</dt>
                <dd className="font-medium text-foreground">
                  {formatShortDate(goal.target_date)}
                </dd>
              </div>
            ) : null}
            <div className="flex gap-1">
              <dt>Last scored</dt>
              {/* No score date means no eligible day has been scored yet — say that, do not
                  invent a zero. */}
              <dd className="font-medium text-foreground">
                {goal.latest_score_date ? formatShortDate(goal.latest_score_date) : "not yet"}
              </dd>
            </div>
          </dl>
        </div>

        <ArrowUpRight className="h-4 w-4 shrink-0 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100" />
      </Link>
    </Card>
  );
}
