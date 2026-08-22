"use server";

import { redirect } from "next/navigation";

import { createGoal, updateGoal } from "@/lib/api/goals";
import { isApiError } from "@/lib/api/errors";
import type { GoalStatus } from "@/lib/api/types";

import { composeErrorMessage, fieldErrorsFromDetails, type FormState } from "./types";

// Field names GoalForm renders a `<FieldError>` for (both create and edit modes) — see
// composeErrorMessage's doc.
const GOAL_FIELDS = ["title", "description", "start_date", "target_date", "status"] as const;

function readGoalFields(formData: FormData) {
  return {
    title: String(formData.get("title") ?? "").trim(),
    description: String(formData.get("description") ?? "").trim(),
    targetDate: String(formData.get("target_date") ?? "").trim(),
    status: (String(formData.get("status") ?? "active") as GoalStatus) || "active",
  };
}

export async function createGoalAction(_prev: FormState, formData: FormData): Promise<FormState> {
  const { title, description, targetDate, status } = readGoalFields(formData);
  const startDate = String(formData.get("start_date") ?? "").trim();

  try {
    await createGoal({
      title,
      description: description || null,
      start_date: startDate,
      target_date: targetDate || null,
      status,
    });
  } catch (error) {
    if (isApiError(error)) {
      const fieldErrors = fieldErrorsFromDetails(error.details);
      return {
        status: "error",
        message: composeErrorMessage(error.message, fieldErrors, GOAL_FIELDS),
        correlationId: error.correlationId,
        fieldErrors,
      };
    }
    return { status: "error", message: "Something went wrong. Please try again." };
  }

  // `?created=1` is the signal GoalsView watches for to invalidate the cached list.
  redirect("/goals?created=1");
}

export async function updateGoalAction(_prev: FormState, formData: FormData): Promise<FormState> {
  const goalId = String(formData.get("goal_id") ?? "");
  const { title, description, targetDate, status } = readGoalFields(formData);

  try {
    await updateGoal(goalId, {
      title,
      description: description || null,
      target_date: targetDate || null,
      status,
    });
  } catch (error) {
    if (isApiError(error)) {
      const fieldErrors = fieldErrorsFromDetails(error.details);
      return {
        status: "error",
        message: composeErrorMessage(error.message, fieldErrors, GOAL_FIELDS),
        correlationId: error.correlationId,
        fieldErrors,
      };
    }
    return { status: "error", message: "Something went wrong. Please try again." };
  }

  redirect(`/goals/${goalId}?updated=1`);
}
