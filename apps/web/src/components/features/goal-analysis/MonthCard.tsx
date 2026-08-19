import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { MonthSnapshot } from "@/lib/api/types";
import { formatShortDate } from "@/lib/utils/dates";
import { formatMomentum, formatPercent, parseScore } from "@/lib/utils/score";

/**
 * "How consistent am I?" (this month) — Achievement, Net Action Score, and a compact
 * week-by-week strip so a month-long pattern is visible at a glance without duplicating
 * the dedicated Week 1-4 trend panel below.
 */
export function MonthCard({ month }: { month: MonthSnapshot }) {
  return (
    <Card>
      <CardHeader className="flex-row items-baseline justify-between space-y-0">
        <CardTitle>This month</CardTitle>
        <span className="text-xs text-muted-foreground">
          {formatShortDate(month.period_start)} – {formatShortDate(month.period_end)}
        </span>
      </CardHeader>
      <CardContent className="space-y-4">
        {!month.has_data ? (
          <p className="text-sm text-muted-foreground">
            No eligible actions have been scored yet this month.
          </p>
        ) : (
          <div className="grid grid-cols-2 gap-4">
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Achievement
              </p>
              <p className="mt-1 text-2xl font-semibold tabular-nums">
                {formatPercent(month.achievement)}
              </p>
            </div>
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Net action score
              </p>
              <p className="mt-1 text-2xl font-semibold tabular-nums">
                {formatMomentum(month.net_action_score)}
              </p>
            </div>
          </div>
        )}

        {month.weeks.length > 0 ? (
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
              Weekly trend
            </p>
            <ul className="mt-2 flex items-end gap-2" aria-label="Weekly achievement this month">
              {month.weeks.map((week) => {
                const ratio = parseScore(week.achievement);
                const heightPercent = ratio === null ? 4 : Math.max(6, Math.round(ratio * 100));
                return (
                  <li key={week.week_start} className="flex flex-1 flex-col items-center gap-1">
                    <div
                      className="flex h-16 w-full items-end rounded-sm bg-muted"
                      role="img"
                      aria-label={`${week.label}: ${formatPercent(week.achievement)}`}
                    >
                      <div
                        className={ratio === null ? "w-full rounded-sm bg-border" : "w-full rounded-sm bg-momentum"}
                        style={{ height: `${heightPercent}%` }}
                      />
                    </div>
                    <span className="text-[11px] text-muted-foreground">{week.label}</span>
                  </li>
                );
              })}
            </ul>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
