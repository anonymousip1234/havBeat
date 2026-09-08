import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import type { TodaySnapshot } from "@/lib/api/types";
import { formatMomentum, formatPercent } from "@/lib/utils/score";

/**
 * "How am I doing today?" — Daily Momentum (DAS) and Daily Achievement (completion
 * rate), for the goal's current local day.
 */
export function TodayCard({ today }: { today: TodaySnapshot }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Today</CardTitle>
      </CardHeader>
      <CardContent>
        {!today.has_data ? (
          <EmptyState
            title="No actions were eligible today yet"
            description="Momentum and achievement appear once this goal has at least one scheduled action."
          />
        ) : (
          <div className="grid grid-cols-2 gap-4">
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Momentum
              </p>
              <p
                className="mt-1 text-3xl font-semibold tabular-nums"
                aria-label={`Daily momentum ${formatMomentum(today.momentum)}`}
              >
                {formatMomentum(today.momentum)}
              </p>
            </div>
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Achievement
              </p>
              <p
                className="mt-1 text-3xl font-semibold tabular-nums"
                aria-label={`Daily achievement ${formatPercent(today.achievement)}`}
              >
                {formatPercent(today.achievement)}
              </p>
            </div>
          </div>
        )}
        {today.has_data && today.eligible_action_count !== null ? (
          <p className="mt-3 text-xs text-muted-foreground">
            {today.completed_action_count} of {today.eligible_action_count} action
            {today.eligible_action_count === 1 ? "" : "s"} completed
            {today.missed_action_count ? `, ${today.missed_action_count} missed` : ""} so far.
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}
