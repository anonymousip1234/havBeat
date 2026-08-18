import { NextResponse, type NextRequest } from "next/server";

import {
  ACCESS_TOKEN_COOKIE,
  LOGIN_PATH,
  SESSION_FLAG_COOKIE,
  isProtectedPath,
} from "@/lib/auth/constants";

/**
 * Route gate for the authenticated route group.
 *
 * Deliberately lightweight: presence of session cookies only. It does no crypto and makes no
 * network call, because the middleware runs on every navigation and cannot be the security
 * boundary anyway — the API validates the token on every request, and `lib/api/client.ts`
 * turns a hard 401 into a refresh-or-clear. This is UX routing, not authorisation.
 */
export function middleware(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  if (!isProtectedPath(pathname)) return NextResponse.next();

  const hasSession =
    request.cookies.has(SESSION_FLAG_COOKIE) || request.cookies.has(ACCESS_TOKEN_COOKIE);
  if (hasSession) return NextResponse.next();

  const loginUrl = new URL(LOGIN_PATH, request.url);
  loginUrl.searchParams.set("redirect", `${pathname}${search}`);
  return NextResponse.redirect(loginUrl);
}

export const config = {
  matcher: [
    "/dashboard/:path*",
    "/goals/:path*",
    "/onboarding/:path*",
    "/check-in/:path*",
    "/reflection/:path*",
    "/insights/:path*",
    "/analytics/:path*",
    "/assistant/:path*",
    "/settings/:path*",
  ],
};
