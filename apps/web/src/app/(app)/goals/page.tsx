import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { HydrationBoundary, dehydrate } from "@tanstack/react-query";
import { Plus } from "lucide-react";

import { GoalsView } from "@/components/features/goals/GoalsView";
import { PageHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { queryKeys } from "@/hooks/queries/keys";
import { listGoals } from "@/lib/api/goals";
import { createServerQueryClient } from "@/lib/query/server";

export const metadata: Metadata = { title: "Goals" };
export const dynamic = "force-dynamic";

export default async function GoalsPage() {
  // Prefetch the default filter only: it is the one the page opens on, so it is a clean win.
  // Other filters load on demand through the same hook.
  const queryClient = createServerQueryClient();
  await queryClient.prefetchQuery({
    queryKey: queryKeys.goals.list("active"),
    queryFn: () => listGoals({ status: "active" }),
  });

  return (
    <div className="mx-auto max-w-4xl px-5 py-8">
      <PageHeader
        eyebrow="Direction"
        title="Goals"
        description="Each goal is scored from the daily actions beneath it — nothing here is scored by intention alone."
        action={
          <Button variant="momentum" asChild>
            <Link href="/goals/new">
              <Plus /> New goal
            </Link>
          </Button>
        }
      />

      <HydrationBoundary state={dehydrate(queryClient)}>
        <Suspense fallback={<Skeleton className="h-40 w-full" />}>
          <GoalsView />
        </Suspense>
      </HydrationBoundary>
    </div>
  );
}
