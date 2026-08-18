import type { Metadata } from "next";
import { HydrationBoundary, dehydrate } from "@tanstack/react-query";

import { DashboardView } from "@/components/features/dashboard/DashboardView";
import { PageHeader } from "@/components/layout/PageHeader";
import { getCurrentUser } from "@/lib/api/auth";
import { getToday } from "@/lib/api/goals";
import { getMetricsSummary } from "@/lib/api/metrics";
import { createServerQueryClient } from "@/lib/query/server";
import { queryKeys } from "@/hooks/queries/keys";
import { formatLongDate, todayInTimezone } from "@/lib/utils/dates";

export const metadata: Metadata = { title: "Dashboard" };
export const dynamic = "force-dynamic";

/**
 * Dashboard.
 *
 * The two cheap, reliable domains (today, momentum) are prefetched on the server so the first
 * paint has real content. The **AI briefing is deliberately not prefetched**: it is the slow,
 * failure-prone call, and putting it on the server render would make the whole page wait for —
 * or fail with — the assistant. It loads client-side, in its own query, in its own boundary.
 */
export default async function DashboardPage() {
  const user = await getCurrentUser();
  const localDate = todayInTimezone(user.timezone);

  const queryClient = createServerQueryClient();
  await Promise.all([
    queryClient.prefetchQuery({
      queryKey: queryKeys.today,
      queryFn: () => getToday(localDate),
    }),
    queryClient.prefetchQuery({
      queryKey: queryKeys.metricsSummary,
      queryFn: () => getMetricsSummary(),
    }),
  ]);

  // No name set: greet without one rather than inventing "there, you".
  const firstName = user.display_name?.trim().split(" ")[0];

  return (
    <div className="relative">
      <div className="aurora opacity-70" />
      <div className="relative mx-auto max-w-6xl px-5 py-8">
        <PageHeader
          eyebrow={formatLongDate(localDate)}
          title={firstName ? `Today's you, ${firstName}` : "Today's you"}
          description="What you do today is the only material the future you is built from."
        />
        <HydrationBoundary state={dehydrate(queryClient)}>
          <DashboardView />
        </HydrationBoundary>
      </div>
    </div>
  );
}
