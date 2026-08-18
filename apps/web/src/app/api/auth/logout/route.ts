import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import { logoutSession } from "@/lib/api/auth";
import { REFRESH_TOKEN_COOKIE } from "@/lib/auth/constants";
import { clearAuthCookies } from "@/lib/auth/cookies";

export const dynamic = "force-dynamic";

/**
 * Revokes the session server-side and clears cookies.
 *
 * Cookie clearing happens whatever the API says: if revocation fails we still must not leave
 * the browser holding a session it believes is live. The API's logout is idempotent.
 */
export async function POST(request: Request) {
  const store = await cookies();
  const refreshToken = store.get(REFRESH_TOKEN_COOKIE)?.value ?? null;

  let allSessions = false;
  try {
    const body = (await request.json()) as { all_sessions?: boolean } | null;
    allSessions = Boolean(body?.all_sessions);
  } catch {
    /* empty body is fine */
  }

  try {
    await logoutSession({ refresh_token: refreshToken, all_sessions: allSessions });
  } catch {
    // Already-expired access token, revoked refresh token, backend down: nothing here changes
    // what we owe the browser.
  }

  return clearAuthCookies(NextResponse.json({ ok: true }, { status: 200 }));
}
