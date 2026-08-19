"use client";

import { useActionState, useEffect, useState } from "react";
import { Circle, CircleCheck, CircleSlash, Loader2, MinusCircle } from "lucide-react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { logActionAction, type LogActionStepState } from "@/lib/actions/action-logs";
import type { Action, ActionLog, ActionLogWithMetric } from "@/lib/api/types";

const idle: LogActionStepState = { status: "idle" };

/**
 * One action, logged in one tap (or two, for a quantified partial).
 *
 * Three submit buttons share the same `<form>` and differ only by their `name="status"
 * value="..."` — standard HTML: whichever button was clicked is what ends up in the
 * posted `FormData`, so there is no extra client-side state tracking "which status is
 * selected". `idempotency_key` is generated once per row and only rotated after a
 * *successful* write, so retrying a failed submission (the user clicking the same
 * button again) reuses the same key and can never double-log today.
 */
export function ActionCheckInRow({
  action,
  log,
  onLogged,
}: {
  action: Action;
  log: ActionLog | null;
  onLogged: (goalId: string, result: ActionLogWithMetric) => void;
}) {
  const [state, formAction, isPending] = useActionState(logActionAction, idle);
  const [idempotencyKey, setIdempotencyKey] = useState(() => crypto.randomUUID());
  const [quantity, setQuantity] = useState("");
  const isQuantified = action.target_quantity !== null;

  useEffect(() => {
    if (state.status === "success" && state.data) {
      onLogged(action.goal_id, state.data);
      setIdempotencyKey(crypto.randomUUID());
      setQuantity("");
    }
    // Fires only on a genuine state transition to "success", not on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state]);

  // Once this row has written successfully, prefer that outcome over the (possibly
  // stale, not-yet-refetched) `log` prop for what the status line shows.
  const displayLog = state.status === "success" && state.data ? state.data.log : log;

  return (
    <li className="rounded-md border border-border/60 px-3 py-2.5">
      <div className="flex items-center gap-3">
        <StatusIcon status={displayLog?.status ?? null} />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium">{action.title}</p>
          <p className="truncate text-xs text-muted-foreground">
            {displayLog ? statusLabel(displayLog.status) : "Not recorded yet"}
            {isQuantified
              ? ` · target ${Number(action.target_quantity)}${action.unit ? ` ${action.unit}` : ""}`
              : ""}
          </p>
        </div>
      </div>

      <form action={formAction} className="mt-2.5 flex flex-wrap items-center gap-2">
        <input type="hidden" name="action_id" value={action.id} />
        <input type="hidden" name="idempotency_key" value={idempotencyKey} />

        {isQuantified ? (
          <Input
            type="number"
            name="quantity"
            min="0"
            step="0.001"
            value={quantity}
            onChange={(event) => setQuantity(event.target.value)}
            placeholder={action.unit ? `Amount (${action.unit})` : "Amount"}
            aria-label={`Amount for ${action.title} — only used for a Partial log`}
            className="h-9 w-36"
          />
        ) : null}

        <Button type="submit" name="status" value="completed" size="sm" variant="outline" disabled={isPending}>
          <CircleCheck className="text-growth" /> Completed
        </Button>
        {isQuantified ? (
          <Button type="submit" name="status" value="partial" size="sm" variant="outline" disabled={isPending}>
            <MinusCircle className="text-momentum" /> Partial
          </Button>
        ) : null}
        <Button type="submit" name="status" value="skipped" size="sm" variant="outline" disabled={isPending}>
          <CircleSlash className="text-muted-foreground" /> Skipped
        </Button>
        {isPending ? <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" aria-hidden /> : null}
      </form>

      {state.status === "error" ? (
        <Alert variant="destructive" className="mt-2 text-xs">
          {state.message}
        </Alert>
      ) : null}
    </li>
  );
}

function statusLabel(status: string): string {
  switch (status) {
    case "completed":
      return "Completed";
    case "partial":
      return "Partial";
    case "skipped":
      return "Skipped";
    default:
      return "Recorded";
  }
}

function StatusIcon({ status }: { status: string | null }) {
  const className = "h-5 w-5 shrink-0";
  switch (status) {
    case "completed":
      return <CircleCheck className={`${className} text-growth`} aria-hidden />;
    case "partial":
      return <MinusCircle className={`${className} text-momentum`} aria-hidden />;
    case "skipped":
      return <CircleSlash className={`${className} text-muted-foreground`} aria-hidden />;
    default:
      return <Circle className={`${className} text-muted-foreground/60`} aria-hidden />;
  }
}
