import { apiFetch } from "./client";
import type { ActionLogStatus, ActionLogWithMetric } from "./types";

export interface ActionLogCreateInput {
  action_id: string;
  status: ActionLogStatus;
  /** Required (and only meaningful) when `status` is `"partial"`. */
  quantity?: string | null;
  note?: string | null;
  /** Backfill hint only — the server always computes the authoritative value. */
  local_date?: string | null;
}

/**
 * Record (or correct) one action's outcome for one local day.
 *
 * This is the *only* place a log is written — the check-in UI, the dashboard, and any
 * future caller all funnel through this one function, which is exactly what keeps the
 * REST path and any future AI tool path validated by the same rules. `idempotencyKey`
 * must be stable across retries of the same logical write (see `@/lib/actions/action-logs`
 * for how the UI generates and rotates it) so a dropped connection can never double-log
 * a day.
 */
export async function createActionLog(
  input: ActionLogCreateInput,
  idempotencyKey: string,
): Promise<ActionLogWithMetric> {
  return apiFetch<ActionLogWithMetric>("/action-logs", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(input),
  });
}
