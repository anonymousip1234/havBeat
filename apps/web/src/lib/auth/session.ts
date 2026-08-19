import { cookies } from "next/headers";

import { ACCESS_TOKEN_COOKIE, SESSION_FLAG_COOKIE } from "./constants";

/**
 * Cheap, cookie-presence-only session check — no crypto, no network call.
 *
 * This is deliberately *not* verification. It exists so the BFF routes and the authenticated
 * layout can fail fast (401 / redirect) without a wasted round trip when there is plainly no
 * session, while leaving the real check — `GET /auth/me` — to actually confirm the token is
 * still valid. See `middleware.ts` for the matching route-gate rationale.
 */
export async function hasSessionMaterial(): Promise<boolean> {
  const store = await cookies();
  return store.has(SESSION_FLAG_COOKIE) || store.has(ACCESS_TOKEN_COOKIE);
}
