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
