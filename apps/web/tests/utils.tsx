import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, type RenderOptions } from "@testing-library/react";

/** A query client with retries off, so an intentional failure fails once and immediately. */
export function makeTestQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0, staleTime: 0 },
    },
  });
}

export function renderWithQuery(
  ui: ReactNode,
  options: RenderOptions & { queryClient?: QueryClient } = {},
) {
  const { queryClient = makeTestQueryClient(), ...renderOptions } = options;
  return {
    queryClient,
    ...render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>, renderOptions),
  };
}
