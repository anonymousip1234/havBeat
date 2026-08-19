import { cookies } from "next/headers";
import type { NextResponse } from "next/server";

import type { TokenPair } from "@/lib/api/types";

import { ACCESS_TOKEN_COOKIE, AUTH_ROUTE_PATH, REFRESH_TOKEN_COOKIE, SESSION_FLAG_COOKIE } from "./constants";

/**
 * Mirrors the API's own default `JWT_REFRESH_TTL` (30 days — see
 * `docs/environment-variables.md`). The cookie's lifetime doesn't need to match the
 * server-side token's exactly: if it undershoots, the user is simply asked to log in a
 * little earlier than the token would otherwise force; the API is the real authority either
 * way.
 */
const REFRESH_TOKEN_MAX_AGE_SECONDS = 60 * 60 * 24 * 30;

interface CookieWriter {
  set(name: string, value: string, options: Record<string, unknown>): void;
}

function baseOptions() {
  return {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax" as const,
    domain: process.env.AUTH_COOKIE_DOMAIN || undefined,
  };
}

function writeAuthCookies(writer: CookieWriter, tokens: TokenPair): void {
  writer.set(ACCESS_TOKEN_COOKIE, tokens.access_token, {
    ...baseOptions(),
    path: "/",
    maxAge: tokens.expires_in,
  });
  writer.set(REFRESH_TOKEN_COOKIE, tokens.refresh_token, {
    ...baseOptions(),
    path: AUTH_ROUTE_PATH,
    maxAge: REFRESH_TOKEN_MAX_AGE_SECONDS,
  });
  writer.set(SESSION_FLAG_COOKIE, "1", {
    ...baseOptions(),
    path: "/",
    maxAge: REFRESH_TOKEN_MAX_AGE_SECONDS,
  });
}

function clearCookies(writer: CookieWriter): void {
  writer.set(ACCESS_TOKEN_COOKIE, "", { ...baseOptions(), path: "/", maxAge: 0 });
  writer.set(REFRESH_TOKEN_COOKIE, "", { ...baseOptions(), path: AUTH_ROUTE_PATH, maxAge: 0 });
  writer.set(SESSION_FLAG_COOKIE, "", { ...baseOptions(), path: "/", maxAge: 0 });
}

/** For route handlers building a `NextResponse` directly (login/register/refresh). */
export function setAuthCookies(response: NextResponse, tokens: TokenPair): NextResponse {
  writeAuthCookies(response.cookies, tokens);
  return response;
}

export function clearAuthCookies(response: NextResponse): NextResponse {
  clearCookies(response.cookies);
  return response;
}

/**
 * For Server Actions, which have no `NextResponse` to attach cookies to — they mutate the
 * request's cookie jar directly via `next/headers`. Only callable from a Server Action or
 * Route Handler; `next/headers` throws if a plain Server Component render calls `.set()`.
 */
export async function applyAuthCookies(tokens: TokenPair): Promise<void> {
  const store = await cookies();
  writeAuthCookies(store, tokens);
}
