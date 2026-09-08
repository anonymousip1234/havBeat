"use client";

import { useActionState, useState } from "react";
import Link from "next/link";

import { SubmitButton } from "@/components/features/auth/SubmitButton";
import { FieldError } from "@/components/features/auth/FieldError";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { FormErrorBanner } from "@/components/ui/form-error-banner";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { idleFormState, type FormState } from "@/lib/actions/types";
import type { Goal, GoalStatus } from "@/lib/api/types";

export type GoalFormAction = (state: FormState, formData: FormData) => Promise<FormState>;

/**
 * Copy for the one confirmation this form needs — entering `paused` or `archived`. Neither
 * transition deletes anything or loses history (confirmed against `goal_service.py`'s
 * `update_goal`: status is a plain field flip, nothing cascades) — the copy says exactly
 * that, never more. `archived` gets the `destructive` button treatment as the more
 * consequential of the two per the UX audit, even though it is just as reversible as pause.
 */
const STATUS_CONFIRMATION: Record<
  "paused" | "archived",
  {
    title: string;
    description: string;
    confirmLabel: string;
    confirmVariant: "default" | "destructive";
  }
> = {
  paused: {
    title: "Pause this goal?",
    description:
      "It'll stop appearing in your daily check-in and won't count as active. Nothing is lost — its full history stays exactly as it is, and you can resume it anytime.",
    confirmLabel: "Pause goal",
    confirmVariant: "default",
  },
  archived: {
    title: "Archive this goal?",
    description:
      "It'll stop appearing in your daily check-in and won't count as active. Nothing is deleted — its full history stays exactly as it is, and you can bring it back anytime by changing its status again.",
    confirmLabel: "Archive goal",
    confirmVariant: "destructive",
  },
};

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

  // The status <select> below is the one field this form controls in React state — every
  // other field stays uncontrolled (defaultValue), unchanged. It has to be controlled here
  // specifically so a transition into "paused"/"archived" can be held back behind a
  // confirmation instead of taking effect immediately: `status` is what actually renders
  // (and submits) as the select's value; `pendingStatus` only ever holds a candidate value
  // awaiting confirmation, never the committed one.
  const [status, setStatus] = useState<GoalStatus>(goal?.status ?? "active");
  const [pendingStatus, setPendingStatus] = useState<"paused" | "archived" | null>(null);

  function handleStatusChange(next: GoalStatus) {
    if (next === "paused" || next === "archived") {
      setPendingStatus(next);
    } else {
      setStatus(next);
    }
  }

  function confirmStatusChange() {
    if (pendingStatus) setStatus(pendingStatus);
    setPendingStatus(null);
  }

  function cancelStatusChange() {
    setPendingStatus(null);
  }

  // Falls back to the "paused" copy while no confirmation is pending — never actually shown
  // (the Dialog stays closed, `open={pendingStatus !== null}`), just keeps the props typed
  // as plain strings instead of allowing `undefined` through to Dialog while it's closed.
  const confirmation = STATUS_CONFIRMATION[pendingStatus ?? "paused"];

  return (
    <form action={formAction} className="space-y-6" noValidate>
      {goal ? <input type="hidden" name="goal_id" value={goal.id} /> : null}

      {state.status === "error" && state.message ? (
        <FormErrorBanner message={state.message} correlationId={state.correlationId} />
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
          aria-describedby={state.fieldErrors?.title ? "title-error" : undefined}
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
          aria-describedby={state.fieldErrors?.description ? "description-error" : undefined}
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
            aria-describedby={state.fieldErrors?.target_date ? "target_date-error" : undefined}
          />
          <FieldError id="target_date-error" message={state.fieldErrors?.target_date} />
        </div>
      </div>

      <div className="space-y-2 sm:max-w-xs">
        <Label htmlFor="status">Status</Label>
        <Select
          id="status"
          name="status"
          value={status}
          onChange={(event) => handleStatusChange(event.target.value as GoalStatus)}
          aria-describedby={state.fieldErrors?.status ? "status-error" : undefined}
        >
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

      <Dialog
        open={pendingStatus !== null}
        onCancel={cancelStatusChange}
        onConfirm={confirmStatusChange}
        title={confirmation.title}
        description={confirmation.description}
        confirmLabel={confirmation.confirmLabel}
        confirmVariant={confirmation.confirmVariant}
      />
    </form>
  );
}
