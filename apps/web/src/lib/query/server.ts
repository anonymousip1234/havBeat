import { QueryClient } from "@tanstack/react-query";

/**
 * One `QueryClient` per server render, used only to prefetch + `dehydrate()` into a
 * `<HydrationBoundary>`. Never shared across requests — a module-level singleton here would
 * leak one user's prefetched data into another's response.
 */
export function createServerQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { staleTime: 30_000 },
    },
  });
}
