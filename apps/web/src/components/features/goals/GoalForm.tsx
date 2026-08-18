"use client";

import { useActionState } from "react";
import Link from "next/link";

import { SubmitButton } from "@/components/features/auth/SubmitButton";
import { FieldError } from "@/components/features/auth/FieldError";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { idleFormState, type FormState } from "@/lib/actions/types";
import type { Goal } from "@/lib/api/types";

export type GoalFormAction = (state: FormState, formData: FormData) => Promise<FormState>;

/**
 * Create/edit a goal. Presentational — the Server Action comes in as a prop.
 *
 * In edit mode `start_date` is rendered read-only, because the API refuses to change it: moving
 * it would retroactively alter which days the goal's actions were eligible on and silently
 * rewrite stored scores. Showing it as an editable field you cannot save would be a lie.
 */
export function GoalForm({
  action,
  goal,
  defaultStartDate,
}: {
  action: GoalFormAction;
  goal?: Goal;
  defaultStartDate?: string;
}) {
  const [state, formAction] = useActionState(action, idleFormState);
  const isEdit = Boolean(goal);

  return (
    <form action={formAction} className="space-y-6" noValidate>
      {goal ? <input type="hidden" name="goal_id" value={goal.id} /> : null}

      {state.status === "error" && state.message ? (
        <Alert variant="destructive">
          {state.message}
          {state.correlationId ? (
            <span className="mt-1 block text-xs opacity-70">Reference {state.correlationId}</span>
          ) : null}
        </Alert>
      ) : null}

      <div className="space-y-2">
        <Label htmlFor="title">Title</Label>
        <Input
          id="title"
          name="title"
          defaultValue={goal?.title ?? ""}
          placeholder="Read every day"
          required
          maxLength={200}
        />
        <FieldError id="title-error" message={state.fieldErrors?.title} />
      </div>

      <div className="space-y-2">
        <Label htmlFor="description">Why it matters (optional)</Label>
        <Textarea
          id="description"
          name="description"
          defaultValue={goal?.description ?? ""}
          maxLength={4000}
          placeholder="What changes about you if this becomes normal?"
        />
        <FieldError id="description-error" message={state.fieldErrors?.description} />
      </div>

      <div className="grid gap-5 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="start_date">Start date</Label>
          <Input
            id="start_date"
            name="start_date"
            type="date"
            defaultValue={goal?.start_date ?? defaultStartDate}
            required={!isEdit}
            readOnly={isEdit}
            disabled={isEdit}
            aria-describedby={isEdit ? "start-date-note" : undefined}
          />
          {isEdit ? (
            <p id="start-date-note" className="text-xs text-muted-foreground">
              Fixed once set — changing it would rewrite which days already counted.
            </p>
          ) : null}
          <FieldError id="start_date-error" message={state.fieldErrors?.start_date} />
        </div>

        <div className="space-y-2">
          <Label htmlFor="target_date">Target date (optional)</Label>
          <Input
            id="target_date"
            name="target_date"
            type="date"
            defaultValue={goal?.target_date ?? ""}
          />
          <FieldError id="target_date-error" message={state.fieldErrors?.target_date} />
        </div>
      </div>

      <div className="space-y-2 sm:max-w-xs">
        <Label htmlFor="status">Status</Label>
        <Select id="status" name="status" defaultValue={goal?.status ?? "active"}>
          <option value="active">Active — counting from its start date</option>
          <option value="paused">Paused — keep the history, stop expecting days</option>
          <option value="achieved">Achieved</option>
          <option value="archived">Archived</option>
        </Select>
        <FieldError id="status-error" message={state.fieldErrors?.status} />
      </div>

      <div className="flex items-center gap-3 pt-2">
        <SubmitButton variant="momentum" pendingLabel="Saving…">
          {isEdit ? "Save changes" : "Create goal"}
        </SubmitButton>
        <Button variant="ghost" asChild>
          <Link href={goal ? `/goals/${goal.id}` : "/goals"}>Cancel</Link>
        </Button>
      </div>
    </form>
  );
}
