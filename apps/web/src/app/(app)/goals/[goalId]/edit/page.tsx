import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { GoalForm } from "@/components/features/goals/GoalForm";
import { PageHeader } from "@/components/layout/PageHeader";
import { updateGoalAction } from "@/lib/actions/goals";
import { getGoal } from "@/lib/api/goals";
import { isApiError } from "@/lib/api/errors";

export const metadata: Metadata = { title: "Edit goal" };
export const dynamic = "force-dynamic";

export default async function EditGoalPage({ params }: { params: Promise<{ goalId: string }> }) {
  const { goalId } = await params;

  try {
    const goal = await getGoal(goalId);
    return (
      <div className="mx-auto max-w-2xl px-5 py-8">
        <PageHeader eyebrow="Edit goal" title={goal.title} />
        <GoalForm action={updateGoalAction} goal={goal} />
      </div>
    );
  } catch (error) {
    // The API answers "belongs to someone else" with 404 on purpose, so both cases land here.
    if (isApiError(error) && error.status === 404) notFound();
    throw error;
  }
}
