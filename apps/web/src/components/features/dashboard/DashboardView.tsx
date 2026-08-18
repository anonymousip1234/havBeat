"use client";

import { PanelBoundary } from "@/components/ui/panel-boundary";
import { useDashboardData } from "@/hooks/queries/useDashboardData";

import { AiInsightPanel } from "./AiInsightPanel";
import { MomentumCard } from "./MomentumCard";
import { TodaysActionsList } from "./TodaysActionsList";

/**
 * Dashboard orchestration.
 *
 * Three queries, three boundaries, no shared status. Each panel is handed only its own data and
 * its own failure, which is what makes the AI panel's 503 a local event: the briefing's error
 * never reaches the momentum or today panels, and no combined `isLoading` gates the page.
 */
export function DashboardView() {
  const { today, momentum, briefing } = useDashboardData();

  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <div className="space-y-5 lg:col-span-2">
        <PanelBoundary label="Today's actions">
          <TodaysActionsList
            today={today.data}
            isLoading={today.isLoading}
            errorMessage={today.errorMessage}
            onRetry={today.refetch}
          />
        </PanelBoundary>

        <PanelBoundary label="Momentum">
          <MomentumCard
            summary={momentum.data}
            isLoading={momentum.isLoading}
            errorMessage={momentum.errorMessage}
            onRetry={momentum.refetch}
          />
        </PanelBoundary>
      </div>

      <div className="space-y-5">
        <PanelBoundary label="The assistant">
          <AiInsightPanel
            briefing={briefing.data}
            isLoading={briefing.isLoading}
            isUnavailable={briefing.isUnavailable}
            errorMessage={briefing.errorMessage}
            onRetry={briefing.refetch}
          />
        </PanelBoundary>
      </div>
    </div>
  );
}
