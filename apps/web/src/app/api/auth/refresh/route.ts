import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import { refreshTokens } from "@/lib/api/auth";
import { REFRESH_TOKEN_COOKIE } from "@/lib/auth/constants";
import { clearAuthCookies, setAuthCookies } from "@/lib/auth/cookies";

import { errorResponse } from "../_shared";

export const dynamic = "force-dynamic";

/**
 * Rotates the token pair.
 *
 * The API treats a replayed refresh token as possible theft and revokes **every** session for
 * the account, so this handler must never retry: one attempt, and on failure the cookies are
 * cleared so the user lands on /login rather than looping.
 *
 * The response body contains no tokens — the rotated pair leaves only as httpOnly cookies.
 */
export async function POST() {
  const store = await cookies();
  const refreshToken = store.get(REFRESH_TOKEN_COOKIE)?.value;

  if (!refreshToken) {
    return clearAuthCookies(
      NextResponse.json(
        {
          error: {
            code: "unauthorized",
            message: "No session to refresh.",
            correlation_id: null,
          },
        },
        { status: 401 },
      ),
    );
  }

  try {
    const auth = await refreshTokens(refreshToken);
    const response = NextResponse.json({ user: auth.user }, { status: 200 });
    return setAuthCookies(response, auth.tokens);
  } catch (error) {
    return clearAuthCookies(errorResponse(error, 401));
  }
}
