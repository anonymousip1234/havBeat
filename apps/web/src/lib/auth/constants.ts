/**
 * Cookie names and routing constants shared by the middleware, the auth route handlers, and
 * the session helpers below.
 *
 * Three cookies, three different reasons to exist:
 * - `ACCESS_TOKEN_COOKIE` — the short-lived JWT sent as `Authorization: Bearer`. httpOnly,
 *   path `/`, maxAge matches `TokenPair.expires_in` from the API.
 * - `REFRESH_TOKEN_COOKIE` — the opaque, rotating refresh token. httpOnly and scoped to
 *   `AUTH_ROUTE_PATH` only, so the browser never attaches it to an ordinary page request —
 *   only to our own `/api/auth/*` route handlers, which are the sole place it is read.
 * - `SESSION_FLAG_COOKIE` — a non-secret "you have a session" marker with the refresh
 *   token's long lifetime, path `/`. It exists because the access token cookie alone expires
 *   every 15 minutes; without a longer-lived flag, `middleware.ts`'s cheap presence check
 *   would bounce a still-valid (refreshable) session to `/login` on every access-token expiry.
 */

export const ACCESS_TOKEN_COOKIE = "havbeat_access_token";
export const REFRESH_TOKEN_COOKIE = "havbeat_refresh_token";
export const SESSION_FLAG_COOKIE = "havbeat_session";

/** The only path the refresh token cookie is ever sent to. */
export const AUTH_ROUTE_PATH = "/api/auth";

export const LOGIN_PATH = "/login";

/** Mirrors `middleware.ts`'s `config.matcher` — keep the two in sync. */
const PROTECTED_PREFIXES = [
  "/dashboard",
  "/goals",
  "/onboarding",
  "/check-in",
  "/reflection",
  "/insights",
  "/analytics",
  "/assistant",
  "/settings",
];

export function isProtectedPath(pathname: string): boolean {
  return PROTECTED_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
}
