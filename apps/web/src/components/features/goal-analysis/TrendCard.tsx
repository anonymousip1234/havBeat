import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { TrendSection } from "@/lib/api/types";
import { formatPercent } from "@/lib/utils/score";

import { TrendBadge } from "./TrendBadge";

/**
 * "Am I becoming better?" — the month's Week 1-4 achievement figures side by side, and
 * the percentage-point change between the last week shown and Week 1.
 */
export function TrendCard({ trend }: { trend: TrendSection }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Trend</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {trend.weeks.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No weeks have been scored yet this month.
          </p>
        ) : (
          <ul className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {trend.weeks.map((week) => (
              <li
                key={week.week_start}
                className="rounded-md border border-border/60 px-3 py-2.5 text-center"
              >
                <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                  {week.label}
                </p>
                <p className="mt-1 text-lg font-semibold tabular-nums">
                  {formatPercent(week.achievement)}
                </p>
              </li>
            ))}
          </ul>
        )}

        {trend.change ? (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted-foreground">
              Compared with {trend.weeks[0]?.label ?? "Week 1"}:
            </span>
            <TrendBadge trend={trend.change} />
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">
            Not enough weeks are available yet to show a trend.
          </p>
        )}
      </CardContent>
    </Card>
  );
}
