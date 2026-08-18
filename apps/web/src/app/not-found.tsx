import Link from "next/link";

import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <main className="relative mx-auto flex min-h-[70vh] max-w-lg flex-col items-center justify-center gap-4 px-6 text-center">
      <div className="aurora animate-breathe" />
      <p className="text-xs font-semibold uppercase tracking-[0.2em] text-momentum">404</p>
      <h1 className="text-2xl font-semibold">This page is not part of your path.</h1>
      <p className="text-sm text-muted-foreground">
        The link may be stale, or the thing it pointed to belongs to another account.
      </p>
      <div className="flex gap-3 pt-2">
        <Button asChild>
          <Link href="/dashboard">Go to dashboard</Link>
        </Button>
        <Button variant="outline" asChild>
          <Link href="/">Landing page</Link>
        </Button>
      </div>
    </main>
  );
}
