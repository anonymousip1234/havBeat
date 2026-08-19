import { cookies } from "next/headers";

import { ACCESS_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE } from "@/lib/auth/constants";
import { applyAuthCookies } from "@/lib/auth/cookies";

import { ApiError } from "./errors";
import type { AuthResponse } from "./types";

/**
 * Server-side, authenticated FastAPI client.
 *
 * Every function in `@/lib/api/{auth,goals,metrics,assistant}.ts` goes through this — it is
 * the one place a bearer token is attached, and the one place a 401 is turned into a silent
 * refresh-or-clear (see `middleware.ts`'s comment on why the middleware itself cannot be the
 * real security boundary: it only checks cookie presence, this is what actually re-verifies).
 */

const API_ROOT = `${process.env.API_BASE_URL ?? "http://127.0.0.1:8000"}/api/v1`;

interface BackendErrorEnvelope {
  error: {
    code: string;
    message: string;
    correlation_id: string | null;
    details?: unknown;
  };
}

async function parseErrorBody(response: Response): Promise<BackendErrorEnvelope["error"]> {
  try {
    const body = (await response.json()) as Partial<BackendErrorEnvelope>;
    if (body.error) return body.error;
  } catch {
    // Not JSON — e.g. a proxy/gateway error page. Fall through to a generic envelope.
  }
  return {
    code: "http_error",
    message: response.statusText || "Request failed.",
    correlation_id: null,
  };
}

async function rawRequest(
  path: string,
  init: RequestInit,
  accessToken: string | null,
): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("Content-Type", "application/json");
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  return fetch(`${API_ROOT}${path}`, { ...init, headers, cache: "no-store" });
}

/**
 * Exactly one silent refresh-and-retry on a 401.
 *
 * Persisting the rotated refresh token only works when this call originated from a Server
 * Action or Route Handler — `next/headers` throws if a plain Server Component render tries
 * to mutate cookies, since most `@/lib/api/*` calls happen directly inside page/layout
 * components. That failure is swallowed on purpose rather than propagated: the retried
 * request still succeeds for *this* response using the new access token held in memory, and
 * the worst case is that the browser's refresh-token cookie goes stale a little early (the
 * API's reuse-detection then forces one extra login) — never a broken page.
 */
async function refreshAndRetry(path: string, init: RequestInit): Promise<Response | null> {
  const store = await cookies();
  const refreshToken = store.get(REFRESH_TOKEN_COOKIE)?.value;
  if (!refreshToken) return null;

  const refreshResponse = await rawRequest(
    "/auth/refresh",
    { method: "POST", body: JSON.stringify({ refresh_token: refreshToken }) },
    null,
  );
  if (!refreshResponse.ok) return null;

  const auth = (await refreshResponse.json()) as AuthResponse;

  try {
    await applyAuthCookies(auth.tokens);
  } catch {
    // See doc comment above: not in a mutable cookie context. Non-fatal.
  }

  return rawRequest(path, init, auth.tokens.access_token);
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit & { skipAuthRetry?: boolean } = {},
): Promise<T> {
  const { skipAuthRetry, ...requestInit } = init;
  const store = await cookies();
  const accessToken = store.get(ACCESS_TOKEN_COOKIE)?.value ?? null;

  let response = await rawRequest(path, requestInit, accessToken);

  // Never recurse into refreshing the refresh call itself.
  if (response.status === 401 && !skipAuthRetry && path !== "/auth/refresh") {
    const retried = await refreshAndRetry(path, requestInit);
    if (retried) response = retried;
  }

  if (response.status === 204) return undefined as T;

  if (!response.ok) {
    const error = await parseErrorBody(response);
    throw new ApiError({
      status: response.status,
      code: error.code,
      message: error.message,
      correlationId: error.correlation_id,
      details: error.details,
    });
  }

  return (await response.json()) as T;
}
