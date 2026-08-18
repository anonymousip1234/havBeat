import { redirect } from "next/navigation";

import { AppShell } from "@/components/layout/AppShell";
import { getCurrentUser } from "@/lib/api/auth";
import { isApiError } from "@/lib/api/errors";
import { LOGIN_PATH } from "@/lib/auth/constants";
import { hasSessionMaterial } from "@/lib/auth/session";

/**
 * Session boundary for every authenticated page.
 *
 * The middleware only looked at cookie presence. Here we make one real call — `GET /auth/me` —
 * which is the actual verification: it either succeeds (optionally after a silent refresh
 * inside the API client) or it 401s, and a 401 means the session is genuinely gone.
 */
export default async function AuthenticatedLayout({ children }: { children: React.ReactNode }) {
  if (!(await hasSessionMaterial())) redirect(LOGIN_PATH);

  try {
    const user = await getCurrentUser();
    return (
      <AppShell
        displayName={user.display_name?.trim() || user.email.split("@")[0] || "You"}
        email={user.email}
        timezone={user.timezone}
      >
        {children}
      </AppShell>
    );
  } catch (error) {
    if (isApiError(error) && error.isUnauthorized) redirect(LOGIN_PATH);
    throw error;
  }
}
