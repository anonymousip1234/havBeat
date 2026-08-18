import type { Metadata } from "next";

import { GoalForm } from "@/components/features/goals/GoalForm";
import { PageHeader } from "@/components/layout/PageHeader";
import { createGoalAction } from "@/lib/actions/goals";
import { getCurrentUser } from "@/lib/api/auth";
import { todayInTimezone } from "@/lib/utils/dates";

export const metadata: Metadata = { title: "New goal" };
export const dynamic = "force-dynamic";

export default async function NewGoalPage() {
  // Default the start date to *the user's* today, not the server's.
  const user = await getCurrentUser();

  return (
    <div className="mx-auto max-w-2xl px-5 py-8">
      <PageHeader
        eyebrow="New goal"
        title="Name the direction"
        description="Keep it small enough to repeat. You will attach the daily actions that score it next."
      />
      <GoalForm action={createGoalAction} defaultStartDate={todayInTimezone(user.timezone)} />
    </div>
  );
}
