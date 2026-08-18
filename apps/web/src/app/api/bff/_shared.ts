import { NextResponse } from "next/server";

import { isApiError } from "@/lib/api/errors";
import { hasSessionMaterial } from "@/lib/auth/session";

/**
 * The read side of the BFF.
 *
 * TanStack Query owns loading/error/refetch state in the browser, which means the browser
 * needs an endpoint to call — but it must not be FastAPI directly, because then it would need
 * the token. These handlers are that seam: same-origin, cookie-authenticated, thin.
 *
 * Errors are re-emitted in the API's own envelope so one `ApiError` type works on both sides.
 */

export function bffError(error: unknown): NextResponse {
  if (isApiError(error)) {
    return NextResponse.json(
      {
        error: {
          code: error.code,
          message: error.message,
          correlation_id: error.correlationId,
        },
      },
      { status: error.status },
    );
  }
  return NextResponse.json(
    { error: { code: "internal_error", message: "Something went wrong.", correlation_id: null } },
    { status: 500 },
  );
}

export async function requireSession(): Promise<NextResponse | null> {
  if (await hasSessionMaterial()) return null;
  return NextResponse.json(
    { error: { code: "unauthorized", message: "Sign in to continue.", correlation_id: null } },
    { status: 401 },
  );
}
