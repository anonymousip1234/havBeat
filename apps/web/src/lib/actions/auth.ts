"use server";

import { redirect } from "next/navigation";

import {
  confirmPasswordReset,
  loginUser,
  registerUser,
  requestPasswordReset,
  resendVerification,
  verifyEmail,
} from "@/lib/api/auth";
import { isApiError } from "@/lib/api/errors";
import { applyAuthCookies } from "@/lib/auth/cookies";

import { composeErrorMessage, fieldErrorsFromDetails, type FormState } from "./types";

// Field names each form renders a `<FieldError>` for — see composeErrorMessage's doc.
const LOGIN_FIELDS = ["email", "password"] as const;
const REGISTER_FIELDS = ["display_name", "email", "password"] as const;
const FORGOT_PASSWORD_FIELDS = ["email"] as const;
const RESET_PASSWORD_FIELDS = ["new_password"] as const;
const RESEND_VERIFICATION_FIELDS = ["email"] as const;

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

export async function forgotPasswordAction(
  _prev: FormState,
  formData: FormData,
): Promise<FormState> {
  const email = String(formData.get("email") ?? "");

  try {
    const { message } = await requestPasswordReset(email);
    // The message itself is the generic, enumeration-safe copy the API always returns —
    // never branch on whether the address actually exists.
    return { status: "success", message };
  } catch (error) {
    if (isApiError(error)) {
      const fieldErrors = fieldErrorsFromDetails(error.details);
      return {
        status: "error",
        message: composeErrorMessage(error.message, fieldErrors, FORGOT_PASSWORD_FIELDS),
        correlationId: error.correlationId,
        fieldErrors,
      };
    }
    return { status: "error", message: "Something went wrong. Please try again." };
  }
}

export async function resetPasswordAction(
  _prev: FormState,
  formData: FormData,
): Promise<FormState> {
  const token = String(formData.get("token") ?? "");
  const newPassword = String(formData.get("new_password") ?? "");

  if (!token) {
    return { status: "error", message: "This reset link is missing its token." };
  }

  try {
    const { message } = await confirmPasswordReset(token, newPassword);
    return { status: "success", message };
  } catch (error) {
    if (isApiError(error)) {
      const fieldErrors = fieldErrorsFromDetails(error.details);
      // A 422 here means an invalid/expired/used token *or* a weak password — the API
      // deliberately does not distinguish the token cases from each other, so neither
      // does this form; a field-level password error still renders under the field.
      return {
        status: "error",
        message: composeErrorMessage(error.message, fieldErrors, RESET_PASSWORD_FIELDS),
        correlationId: error.correlationId,
        fieldErrors,
      };
    }
    return { status: "error", message: "Something went wrong. Please try again." };
  }
}

export async function verifyEmailAction(
  _prev: FormState,
  formData: FormData,
): Promise<FormState> {
  const token = String(formData.get("token") ?? "");

  if (!token) {
    return { status: "error", message: "This verification link is missing its token." };
  }

  try {
    const { message } = await verifyEmail(token);
    return { status: "success", message };
  } catch (error) {
    if (isApiError(error)) {
      return {
        status: "error",
        message: error.message,
        correlationId: error.correlationId,
      };
    }
    return { status: "error", message: "Something went wrong. Please try again." };
  }
}

export async function resendVerificationAction(
  _prev: FormState,
  formData: FormData,
): Promise<FormState> {
  const email = String(formData.get("email") ?? "");

  try {
    const { message } = await resendVerification(email);
    return { status: "success", message };
  } catch (error) {
    if (isApiError(error)) {
      const fieldErrors = fieldErrorsFromDetails(error.details);
      return {
        status: "error",
        message: composeErrorMessage(error.message, fieldErrors, RESEND_VERIFICATION_FIELDS),
        correlationId: error.correlationId,
        fieldErrors,
      };
    }
    return { status: "error", message: "Something went wrong. Please try again." };
  }
}
