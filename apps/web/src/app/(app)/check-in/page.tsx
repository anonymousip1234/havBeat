import type { Metadata } from "next";
import { HydrationBoundary, dehydrate } from "@tanstack/react-query";

import { CheckInView } from "@/components/features/check-in/CheckInView";
import { PageHeader } from "@/components/layout/PageHeader";
import { PanelBoundary } from "@/components/ui/panel-boundary";
import { getCurrentUser } from "@/lib/api/auth";
import { getToday } from "@/lib/api/goals";
import { createServerQueryClient } from "@/lib/query/server";
import { queryKeys } from "@/hooks/queries/keys";
import { todayInTimezone } from "@/lib/utils/dates";

export const metadata: Metadata = { title: "Daily check-in" };
export const dynamic = "force-dynamic";

/**
 * The daily check-in — where onboarding's "Start My havBeat" actually leads, by way of
 * the dashboard's "Open daily check-in" link.
 *
 * This is not a separate check-in system: it reads the same `today` data the dashboard
 * reads (prefetched here exactly like `DashboardPage` does, for the same fast-first-paint
 * reason) and writes through the same `POST /action-logs` every other caller uses. See
 * `CheckInView` for the client-side orchestration.
 */
export default async function CheckInPage() {
  const user = await getCurrentUser();
  const localDate = todayInTimezone(user.timezone);

  const queryClient = createServerQueryClient();
  await queryClient.prefetchQuery({
    queryKey: queryKeys.today,
    queryFn: () => getToday(localDate),
  });

  const firstName = user.display_name?.trim().split(" ")[0];

  return (
    <div className="mx-auto max-w-3xl px-5 py-8">
      <PageHeader
        eyebrow="Today"
        title={
          firstName
            ? `How did you show up for your Future YOU today, ${firstName}?`
            : "How did you show up for your Future YOU today?"
        }
        description="Log today's actions below — it takes under a minute, and your real score updates the moment you do."
      />
      <HydrationBoundary state={dehydrate(queryClient)}>
        <PanelBoundary label="Daily check-in">
          <CheckInView />
        </PanelBoundary>
      </HydrationBoundary>
    </div>
  );
}
