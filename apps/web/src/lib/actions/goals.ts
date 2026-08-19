"use server";

import { redirect } from "next/navigation";

import { createGoal, updateGoal } from "@/lib/api/goals";
import { isApiError } from "@/lib/api/errors";
import type { GoalStatus } from "@/lib/api/types";

import { fieldErrorsFromDetails, type FormState } from "./types";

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
      return {
        status: "error",
        message: error.message,
        correlationId: error.correlationId,
        fieldErrors: fieldErrorsFromDetails(error.details),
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
      return {
        status: "error",
        message: error.message,
        correlationId: error.correlationId,
        fieldErrors: fieldErrorsFromDetails(error.details),
      };
    }
    return { status: "error", message: "Something went wrong. Please try again." };
  }

  redirect(`/goals/${goalId}?updated=1`);
}
