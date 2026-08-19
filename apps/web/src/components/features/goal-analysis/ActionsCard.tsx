import type { ReactNode } from "react";
import { TrendingDown, TrendingUp } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import type { ActionCompletion, ActionsSummary } from "@/lib/api/types";
import { formatPercent, trendLabel } from "@/lib/utils/score";

/**
 * "Which actions am I doing well?" / "Where am I struggling?" — the strongest and
 * weakest action this week, and every action's own completion rate and trend.
 *
 * Ranking and strongest/weakest are the backend's deterministic ranking
 * (`strongest_action`/`weakest_action`) — this component never re-sorts or re-derives
 * "best"/"worst" itself, so the UI can never disagree with the API about who is winning.
 */
export function ActionsCard({ actions }: { actions: ActionsSummary }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Actions</CardTitle>
      </CardHeader>
      <CardContent className="space-y-5">
        {actions.items.length === 0 ? (
          <EmptyState
            title="No actions to analyse yet"
            description="Once this goal has at least one scheduled action with a recorded day, its strongest and weakest actions will appear here."
          />
        ) : (
          <>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Highlight
                icon={<TrendingUp className="h-4 w-4" aria-hidden />}
                label="Strongest action"
                action={actions.strongest}
                tone="growth"
              />
              <Highlight
                icon={<TrendingDown className="h-4 w-4" aria-hidden />}
                label="Weakest action"
                action={actions.weakest}
                tone="warn"
              />
            </div>

            <ul className="divide-y divide-border/60">
              {actions.items.map((action) => (
                <li
                  key={action.action_id}
                  className="flex items-center justify-between gap-3 py-2.5"
                >
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">{action.title}</p>
                    <p className="text-xs text-muted-foreground">
                      {action.completed_count}/{action.eligible_count} completed
                      {action.missed_count ? ` · ${action.missed_count} missed` : ""}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-3">
                    <span
                      className="text-xs font-medium text-muted-foreground"
                      title={trendLabel(action.classification)}
                    >
                      {trendLabel(action.classification)}
                    </span>
                    <span className="text-sm font-semibold tabular-nums">
                      {formatPercent(action.completion_rate)}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          </>
        )}
      </CardContent>
    </Card>
  );
}

function Highlight({
  icon,
  label,
  action,
  tone,
}: {
  icon: ReactNode;
  label: string;
  action: ActionCompletion | null;
  tone: "growth" | "warn";
}) {
  const toneClass = tone === "growth" ? "text-growth" : "text-warn";
  return (
    <div className="rounded-md border border-border/60 p-3">
      <p className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
        {icon}
        {label}
      </p>
      {action ? (
        <>
          <p className="mt-1 truncate text-sm font-medium">{action.title}</p>
          <p className={`text-lg font-semibold tabular-nums ${toneClass}`}>
            {formatPercent(action.completion_rate)}
          </p>
        </>
      ) : (
        <p className="mt-1 text-sm text-muted-foreground">Not enough data yet.</p>
      )}
    </div>
  );
}
