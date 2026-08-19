"use server";

import { createActionLog } from "@/lib/api/action-logs";
import { isApiError } from "@/lib/api/errors";
import type { ActionLogStatus, ActionLogWithMetric } from "@/lib/api/types";

import { fieldErrorsFromDetails, type FormState } from "./types";

export interface LogActionStepState extends FormState {
  data?: ActionLogWithMetric;
}

/**
 * The one Server Action every check-in control submits through — same shape as every
 * other form in this app (`@/lib/actions/{auth,goals,onboarding}.ts`).
 *
 * `idempotency_key` is a client-generated value the caller must keep stable across
 * retries of the same submission (see `ActionCheckInRow`, which rotates it only after a
 * successful write) — that is what makes a dropped connection unable to double-log a
 * day, per `POST /action-logs`'s contract.
 */
export async function logActionAction(
  _prev: LogActionStepState,
  formData: FormData,
): Promise<LogActionStepState> {
  const actionId = String(formData.get("action_id") ?? "").trim();
  const status = String(formData.get("status") ?? "").trim() as ActionLogStatus;
  const idempotencyKey = String(formData.get("idempotency_key") ?? "").trim();

  if (!actionId || !status) {
    return { status: "error", message: "Something went wrong. Please try again." };
  }
  if (!idempotencyKey) {
    return { status: "error", message: "Something went wrong. Please reload and try again." };
  }

  // Quantity only ever means anything for a partial log — the service rejects a
  // quantity on any other status for a binary (non-quantified) action, so it is never
  // sent otherwise.
  const rawQuantity = status === "partial" ? String(formData.get("quantity") ?? "").trim() : "";
  if (status === "partial" && !rawQuantity) {
    return {
      status: "error",
      message: "Enter how much you completed to log a partial day.",
      fieldErrors: { quantity: "Required for a partial log." },
    };
  }

  try {
    const data = await createActionLog(
      { action_id: actionId, status, quantity: rawQuantity || null, note: null },
      idempotencyKey,
    );
    return { status: "success", data };
  } catch (error) {
    if (isApiError(error)) {
      return {
        status: "error",
        message: error.message,
        correlationId: error.correlationId,
        fieldErrors: fieldErrorsFromDetails(error.details),
      };
    }
    return {
      status: "error",
      message: "Something went wrong. Please check your connection and try again.",
    };
  }
}
