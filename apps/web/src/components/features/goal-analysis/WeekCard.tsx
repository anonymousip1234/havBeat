import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { WeekSnapshot } from "@/lib/api/types";
import { formatShortDate } from "@/lib/utils/dates";
import { formatMomentum, formatPercent } from "@/lib/utils/score";

import { TrendBadge } from "./TrendBadge";

/** "How consistent am I?" / "Am I improving?" — this ISO week's Achievement, Net
 * Action Score, and trend against the immediately preceding week. */
export function WeekCard({ week }: { week: WeekSnapshot }) {
  return (
    <Card>
      <CardHeader className="flex-row items-baseline justify-between space-y-0">
        <CardTitle>This week</CardTitle>
        <span className="text-xs text-muted-foreground">
          {formatShortDate(week.week_start)} – {formatShortDate(week.week_end)}
        </span>
      </CardHeader>
      <CardContent className="space-y-4">
        {!week.has_data ? (
          <p className="text-sm text-muted-foreground">
            No eligible actions have been scored yet this week.
          </p>
        ) : (
          <div className="grid grid-cols-2 gap-4">
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Achievement
              </p>
              <p className="mt-1 text-2xl font-semibold tabular-nums">
                {formatPercent(week.achievement)}
              </p>
            </div>
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Net action score
              </p>
              <p className="mt-1 text-2xl font-semibold tabular-nums">
                {formatMomentum(week.net_action_score)}
              </p>
            </div>
          </div>
        )}
        <TrendBadge trend={week.trend} />
      </CardContent>
    </Card>
  );
}
