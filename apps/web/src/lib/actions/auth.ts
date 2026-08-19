"use server";

import { redirect } from "next/navigation";

import { loginUser, registerUser } from "@/lib/api/auth";
import { isApiError } from "@/lib/api/errors";
import { applyAuthCookies } from "@/lib/auth/cookies";

import { fieldErrorsFromDetails, type FormState } from "./types";

export async function loginAction(_prev: FormState, formData: FormData): Promise<FormState> {
  const email = String(formData.get("email") ?? "");
  const password = String(formData.get("password") ?? "");
  const redirectTo = String(formData.get("redirect") ?? "").trim() || "/dashboard";

  try {
    const auth = await loginUser({ email, password });
    await applyAuthCookies(auth.tokens);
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

  // Outside the try/catch: redirect() throws internally by design, and must not be caught.
  redirect(redirectTo);
}

export async function registerAction(_prev: FormState, formData: FormData): Promise<FormState> {
  const email = String(formData.get("email") ?? "");
  const password = String(formData.get("password") ?? "");
  const displayName = String(formData.get("display_name") ?? "").trim();
  const timezone = String(formData.get("timezone") ?? "").trim() || "UTC";

  try {
    const auth = await registerUser({
      email,
      password,
      display_name: displayName ? displayName : null,
      timezone,
    });
    await applyAuthCookies(auth.tokens);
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

  redirect("/onboarding");
}
