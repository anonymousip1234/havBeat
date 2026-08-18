"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { LogOut, Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";

import { Button } from "@/components/ui/button";

/**
 * Top bar: who you are, light/dark, and sign out.
 *
 * Sign-out posts to our own route handler (the only place the path-scoped refresh cookie is
 * sent), clears the query cache so no personal data lingers in memory, then navigates.
 */
export function TopBar({
  displayName,
  email,
  timezone,
}: {
  displayName: string;
  email: string;
  timezone: string;
}) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { resolvedTheme, setTheme } = useTheme();
  const [signingOut, setSigningOut] = useState(false);

  async function signOut() {
    setSigningOut(true);
    try {
      await fetch("/api/auth/logout", { method: "POST" });
    } finally {
      queryClient.clear();
      router.replace("/login");
      router.refresh();
    }
  }

  return (
    <header className="sticky top-0 z-20 flex h-16 items-center justify-between gap-4 border-b border-border/60 bg-background/80 px-5 backdrop-blur">
      <div className="min-w-0">
        <p className="truncate text-sm font-medium">{displayName}</p>
        <p className="truncate text-xs text-muted-foreground">
          {email} · days counted in {timezone}
        </p>
      </div>

      <div className="flex items-center gap-1">
        <Button
          variant="ghost"
          size="icon"
          aria-label="Toggle colour theme"
          onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
        >
          <Sun className="hidden dark:block" />
          <Moon className="block dark:hidden" />
        </Button>
        <Button variant="ghost" size="sm" onClick={signOut} disabled={signingOut}>
          <LogOut />
          <span className="hidden sm:inline">{signingOut ? "Signing out…" : "Sign out"}</span>
        </Button>
      </div>
    </header>
  );
}
