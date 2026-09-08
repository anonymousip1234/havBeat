"use client";

import { useEffect, useState } from "react";
import { CloudOff, RefreshCw, Sparkles } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import type { AssistantBriefing } from "@/lib/api/types";

/** How long a turn stays silently loading before the long-wait message appears. */
const LONG_WAIT_MS = 5_000;

/**
 * The assistant's read of your data.
 *
 * Hard requirement: this panel must be able to fail on its own. The API returns 503
 * `ai_unavailable` when the assistant cannot produce a safe, citation-checked answer, and
 * guarantees a failed turn changed nothing. So an error here renders an "unavailable" state
 * *inside this card* — it never throws, never bubbles to a route error boundary, and the rest
 * of the dashboard is not told about it.
 *
 * Facts and interpretations are shown separately because the backend separates them: every
 * interpretation cites at least one retrieved fact, and flattening them into one paragraph
 * would throw that distinction away.
 *
 * A real turn commonly takes 15–25s (no backend change in this phase — see
 * docs/infrastructure/terraform.md's AI_REQUEST_TIMEOUT_SECONDS). A silent skeleton for that
 * whole span reads as broken, so a one-shot `setTimeout` — not an interval, no polling, no
 * fabricated progress — reveals a small "still working" line alongside the skeleton once
 * `LONG_WAIT_MS` has passed. It never fires if the turn finishes first, and disappears the
 * instant loading ends either way, success or failure.
 */
export function AiInsightPanel({
  briefing,
  isLoading = false,
  isUnavailable = false,
  errorMessage = null,
  onRetry,
}: {
  briefing: AssistantBriefing | null;
  isLoading?: boolean;
  /** True when the assistant failed closed (503 / timeout) rather than erroring generically. */
  isUnavailable?: boolean;
  errorMessage?: string | null;
  onRetry?: () => void;
}) {
  const failed = isUnavailable || Boolean(errorMessage);
  const [showLongWait, setShowLongWait] = useState(false);

  useEffect(() => {
    if (!isLoading) {
      setShowLongWait(false);
      return;
    }
    const timer = setTimeout(() => setShowLongWait(true), LONG_WAIT_MS);
    return () => clearTimeout(timer);
  }, [isLoading]);

  return (
    <Card
      data-testid="ai-insight-panel"
      className="relative overflow-hidden border-future/25 bg-future/[0.03]"
    >
      <CardHeader className="flex-row items-center justify-between space-y-0">
        <CardTitle as="h2" className="flex items-center gap-2 text-future">
          <Sparkles className="h-3.5 w-3.5" /> Assistant
        </CardTitle>
        {briefing && !failed ? (
          <span className="text-xs text-muted-foreground">
            {briefing.tool_calls.length} data {briefing.tool_calls.length === 1 ? "read" : "reads"}
          </span>
        ) : null}
      </CardHeader>

      <CardContent>
        {isLoading ? (
          <div className="space-y-2">
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-11/12" />
            <Skeleton className="h-4 w-3/5" />
            {showLongWait ? (
              <p role="status" className="pt-1 text-xs text-muted-foreground">
                Still working — this can take a little while.
              </p>
            ) : null}
          </div>
        ) : failed ? (
          <div className="space-y-3">
            <p className="flex items-center gap-2 text-sm font-medium">
              <CloudOff className="h-4 w-4 text-muted-foreground" />
              The assistant is unavailable right now.
            </p>
            <p className="text-sm text-muted-foreground">
              Nothing you have recorded is affected, and no interpretation was saved. Everything
              else on this page is up to date.
            </p>
            {onRetry ? (
              <Button size="sm" variant="outline" onClick={onRetry}>
                <RefreshCw /> Ask again
              </Button>
            ) : null}
          </div>
        ) : !briefing ? (
          <p className="text-sm text-muted-foreground">
            The assistant has nothing to say yet — it needs a few logged days to read from.
          </p>
        ) : (
          <div className="space-y-4">
            <p className="text-sm leading-relaxed">{briefing.answer}</p>

            {briefing.facts.length > 0 ? (
              <div>
                <p className="mb-1.5 text-[0.65rem] font-semibold uppercase tracking-[0.16em] text-muted-foreground">
                  From your data
                </p>
                <ul className="space-y-1">
                  {briefing.facts.slice(0, 4).map((fact) => (
                    <li key={fact.id} className="text-sm text-muted-foreground">
                      <span className="text-foreground">{fact.statement}</span>
                      {fact.source ? (
                        <span className="ml-1 text-xs opacity-70">({fact.source})</span>
                      ) : null}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {briefing.interpretations.length > 0 ? (
              <div>
                <p className="mb-1.5 text-[0.65rem] font-semibold uppercase tracking-[0.16em] text-muted-foreground">
                  Interpretation
                </p>
                <ul className="space-y-1">
                  {briefing.interpretations.slice(0, 3).map((item) => (
                    <li key={item.statement} className="text-sm">
                      {item.statement}
                      <span className="ml-1 text-xs text-muted-foreground">
                        [{item.fact_ids.join(", ")}
                        {item.confidence ? ` · ${item.confidence} confidence` : ""}]
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {briefing.suggestions.length > 0 ? (
              <div>
                <p className="mb-1.5 text-[0.65rem] font-semibold uppercase tracking-[0.16em] text-muted-foreground">
                  Suggested
                </p>
                <ul className="space-y-1">
                  {briefing.suggestions.slice(0, 3).map((item) => (
                    <li key={item.statement} className="text-sm">
                      {item.statement}
                      {item.rationale ? (
                        <span className="block text-xs text-muted-foreground">
                          {item.rationale}
                        </span>
                      ) : null}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
