import { NextResponse } from "next/server";

import { isApiError } from "@/lib/api/errors";
import type { AuthResponse } from "@/lib/api/auth";
import { setAuthCookies } from "@/lib/auth/cookies";

/**
 * Shared plumbing for the auth route handlers.
 *
 * These handlers are the *only* place tokens exist in this app's HTTP surface, and they never
 * put a token in a response body that the browser can read: the pair goes straight into
 * httpOnly cookies and the body carries just the user.
 */

export function authSuccess(auth: AuthResponse): NextResponse {
  const response = NextResponse.json({ user: auth.user }, { status: 200 });
  return setAuthCookies(response, auth.tokens);
}

export function errorResponse(error: unknown, fallbackStatus = 500): NextResponse {
  if (isApiError(error)) {
    return NextResponse.json(
      {
        error: {
          code: error.code,
          message: error.message,
          correlation_id: error.correlationId,
          details: error.details,
        },
      },
      { status: error.status },
    );
  }
  return NextResponse.json(
    { error: { code: "internal_error", message: "Something went wrong.", correlation_id: null } },
    { status: fallbackStatus },
  );
}

export async function readJson<T>(request: Request): Promise<T | null> {
  try {
    return (await request.json()) as T;
  } catch {
    return null;
  }
}

export const badRequest = () =>
  NextResponse.json(
    { error: { code: "validation_error", message: "Invalid request body.", correlation_id: null } },
    { status: 400 },
  );
