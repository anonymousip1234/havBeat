import { apiFetch } from "./client";
import type { AuthResponse, UserRead } from "./types";

export type { AuthResponse } from "./types";

export interface RegisterInput {
  email: string;
  password: string;
  display_name: string | null;
  timezone: string;
}

export interface LoginInput {
  email: string;
  password: string;
}

export interface LogoutInput {
  refresh_token: string | null;
  all_sessions: boolean;
}

/** Registers against FastAPI. Tokens never reach the caller's own response body — see `_shared.ts`. */
export async function registerUser(input: RegisterInput): Promise<AuthResponse> {
  return apiFetch<AuthResponse>("/auth/register", {
    method: "POST",
    body: JSON.stringify(input),
    skipAuthRetry: true,
  });
}

export async function loginUser(input: LoginInput): Promise<AuthResponse> {
  return apiFetch<AuthResponse>("/auth/login", {
    method: "POST",
    body: JSON.stringify(input),
    skipAuthRetry: true,
  });
}

/**
 * Rotates the token pair. Never retried on failure: the API treats a replayed refresh token
 * as possible theft and revokes every session for the account, so one attempt only.
 */
export async function refreshTokens(refreshToken: string): Promise<AuthResponse> {
  return apiFetch<AuthResponse>("/auth/refresh", {
    method: "POST",
    body: JSON.stringify({ refresh_token: refreshToken }),
    skipAuthRetry: true,
  });
}

export async function logoutSession(input: LogoutInput): Promise<void> {
  await apiFetch<void>("/auth/logout", { method: "POST", body: JSON.stringify(input) });
}

/** The real session check: succeeds, silently-refreshes-then-succeeds, or 401s. */
export async function getCurrentUser(): Promise<UserRead> {
  return apiFetch<UserRead>("/auth/me");
}

interface MessageResponse {
  message: string;
}

/**
 * Always resolves — the API answers identically for a real and an unknown email address,
 * on purpose, so there is nothing here for the caller to branch on. See
 * `app/services/auth_service.py`'s `request_password_reset` docstring.
 */
export async function requestPasswordReset(email: string): Promise<MessageResponse> {
  return apiFetch<MessageResponse>("/auth/password-reset/request", {
    method: "POST",
    body: JSON.stringify({ email }),
    skipAuthRetry: true,
  });
}

/** Throws `ApiError` (422) for an invalid, expired, or already-used token — the three are
 * deliberately indistinguishable; see docs/security.md. */
export async function confirmPasswordReset(
  token: string,
  newPassword: string,
): Promise<MessageResponse> {
  return apiFetch<MessageResponse>("/auth/password-reset/confirm", {
    method: "POST",
    body: JSON.stringify({ token, new_password: newPassword }),
    skipAuthRetry: true,
  });
}

/** Throws `ApiError` (422) for an invalid or expired token. Succeeds again, harmlessly,
 * if the exact same token already verified this account. */
export async function verifyEmail(token: string): Promise<MessageResponse> {
  return apiFetch<MessageResponse>("/auth/email-verification/verify", {
    method: "POST",
    body: JSON.stringify({ token }),
    skipAuthRetry: true,
  });
}

/** Same enumeration-safety shape as `requestPasswordReset` — always resolves. */
export async function resendVerification(email: string): Promise<MessageResponse> {
  return apiFetch<MessageResponse>("/auth/email-verification/resend", {
    method: "POST",
    body: JSON.stringify({ email }),
    skipAuthRetry: true,
  });
}
