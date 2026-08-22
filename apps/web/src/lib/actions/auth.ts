"use server";

import { redirect } from "next/navigation";

import { loginUser, registerUser } from "@/lib/api/auth";
import { isApiError } from "@/lib/api/errors";
import { applyAuthCookies } from "@/lib/auth/cookies";

import { composeErrorMessage, fieldErrorsFromDetails, type FormState } from "./types";

// Field names each form renders a `<FieldError>` for — see composeErrorMessage's doc.
const LOGIN_FIELDS = ["email", "password"] as const;
const REGISTER_FIELDS = ["display_name", "email", "password"] as const;

export async function loginAction(_prev: FormState, formData: FormData): Promise<FormState> {
  const email = String(formData.get("email") ?? "");
  const password = String(formData.get("password") ?? "");
  const redirectTo = String(formData.get("redirect") ?? "").trim() || "/dashboard";

  try {
    const auth = await loginUser({ email, password });
    await applyAuthCookies(auth.tokens);
  } catch (error) {
    if (isApiError(error)) {
      const fieldErrors = fieldErrorsFromDetails(error.details);
      return {
        status: "error",
        message: composeErrorMessage(error.message, fieldErrors, LOGIN_FIELDS),
        correlationId: error.correlationId,
        fieldErrors,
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
      const fieldErrors = fieldErrorsFromDetails(error.details);
      return {
        status: "error",
        message: composeErrorMessage(error.message, fieldErrors, REGISTER_FIELDS),
        correlationId: error.correlationId,
        fieldErrors,
      };
    }
    return { status: "error", message: "Something went wrong. Please try again." };
  }

  redirect("/onboarding");
}
