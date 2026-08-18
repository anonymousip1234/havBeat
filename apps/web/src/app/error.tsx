"use client";

import * as React from "react";

import { Button } from "@/components/ui/button";

export default function AppError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  React.useEffect(() => {
    // Client-side visibility only; the server already logged this with a correlation id.
    console.error("route_error", error.digest ?? error.message);
  }, [error]);

  return (
    <main className="mx-auto flex min-h-[70vh] max-w-lg flex-col items-center justify-center gap-4 px-6 text-center">
      <p className="text-xs font-semibold uppercase tracking-[0.2em] text-momentum">
        Something interrupted this
      </p>
      <h1 className="text-2xl font-semibold">We could not finish loading this page.</h1>
      <p className="text-sm text-muted-foreground">
        Nothing you have recorded is affected. Try again, and if it keeps happening the
        reference below helps us trace it.
      </p>
      {error.digest ? (
        <code className="rounded bg-muted px-2 py-1 text-xs text-muted-foreground">
          {error.digest}
        </code>
      ) : null}
      <div className="flex gap-3 pt-2">
        <Button onClick={reset}>Try again</Button>
        <Button variant="outline" asChild>
          <a href="/dashboard">Back to dashboard</a>
        </Button>
      </div>
    </main>
  );
}
