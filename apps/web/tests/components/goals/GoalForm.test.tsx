import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { GoalForm, type GoalFormAction } from "@/components/features/goals/GoalForm";
import type { FormState } from "@/lib/actions/types";
import type { Goal } from "@/lib/api/types";

const baseGoal: Goal = {
  id: "g1",
  user_id: "u1",
  title: "Read every day",
  description: null,
  status: "active",
  start_date: "2026-08-01",
  target_date: null,
  created_at: "2026-08-01T00:00:00Z",
  updated_at: "2026-08-01T00:00:00Z",
};

const noopAction: GoalFormAction = vi.fn(async (): Promise<FormState> => ({ status: "idle" }));

function statusSelect(): HTMLSelectElement {
  return screen.getByLabelText("Status") as HTMLSelectElement;
}

describe("GoalForm — status confirmation", () => {
  it("requires confirmation when selecting Paused", async () => {
    render(<GoalForm action={noopAction} goal={baseGoal} />);

    await userEvent.selectOptions(statusSelect(), "paused");

    expect(screen.getByRole("dialog")).toHaveTextContent("Pause this goal?");
    // Not yet committed — the underlying select still reports the old value.
    expect(statusSelect()).toHaveValue("active");
  });

  it("requires confirmation when selecting Archived", async () => {
    render(<GoalForm action={noopAction} goal={baseGoal} />);

    await userEvent.selectOptions(statusSelect(), "archived");

    expect(screen.getByRole("dialog")).toHaveTextContent("Archive this goal?");
    expect(statusSelect()).toHaveValue("active");
  });

  it("does not require confirmation for Active or Achieved", async () => {
    render(<GoalForm action={noopAction} goal={{ ...baseGoal, status: "paused" }} />);

    await userEvent.selectOptions(statusSelect(), "achieved");

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(statusSelect()).toHaveValue("achieved");
  });

  it("does not open a confirmation for a goal that is already paused when the form is left untouched", () => {
    render(<GoalForm action={noopAction} goal={{ ...baseGoal, status: "paused" }} />);

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(statusSelect()).toHaveValue("paused");
  });

  it("leaves the previous status selected when canceling a pause confirmation", async () => {
    render(<GoalForm action={noopAction} goal={baseGoal} />);

    await userEvent.selectOptions(statusSelect(), "paused");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(statusSelect()).toHaveValue("active");
  });

  it("leaves the previous status selected when canceling an archive confirmation", async () => {
    render(<GoalForm action={noopAction} goal={baseGoal} />);

    await userEvent.selectOptions(statusSelect(), "archived");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(statusSelect()).toHaveValue("active");
  });

  it("commits Paused once the confirmation is accepted", async () => {
    render(<GoalForm action={noopAction} goal={baseGoal} />);

    await userEvent.selectOptions(statusSelect(), "paused");
    await userEvent.click(screen.getByRole("button", { name: "Pause goal" }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(statusSelect()).toHaveValue("paused");
  });

  it("commits Archived once the confirmation is accepted", async () => {
    render(<GoalForm action={noopAction} goal={baseGoal} />);

    await userEvent.selectOptions(statusSelect(), "archived");
    await userEvent.click(screen.getByRole("button", { name: "Archive goal" }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(statusSelect()).toHaveValue("archived");
  });

  it("submits whatever status is actually selected after a canceled confirmation, not the canceled one", async () => {
    const action = vi.fn(async (_state: FormState, formData: FormData): Promise<FormState> => {
      expect(formData.get("status")).toBe("active");
      return { status: "success" };
    });
    render(<GoalForm action={action} goal={{ ...baseGoal, status: "paused" }} />);

    // Attempt to archive, cancel it, then explicitly pick Active — Active never needs
    // confirmation, and this is the value that must actually be submitted.
    await userEvent.selectOptions(statusSelect(), "archived");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.selectOptions(statusSelect(), "active");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));

    expect(action).toHaveBeenCalledOnce();
  });
});

describe("GoalForm — field error accessibility", () => {
  it("associates each field with its error via aria-describedby once the action reports one", async () => {
    const action = vi.fn(
      async (): Promise<FormState> => ({
        status: "error",
        fieldErrors: {
          title: "Title is required.",
          description: "Description is too long.",
          target_date: "Target date must be after the start date.",
          status: "Not a valid status.",
        },
      }),
    );
    render(<GoalForm action={action} goal={baseGoal} />);

    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByText("Title is required.")).toBeInTheDocument();
    expect(screen.getByLabelText("Title")).toHaveAttribute("aria-describedby", "title-error");
    expect(screen.getByLabelText("Why it matters (optional)")).toHaveAttribute(
      "aria-describedby",
      "description-error",
    );
    expect(screen.getByLabelText("Target date (optional)")).toHaveAttribute(
      "aria-describedby",
      "target_date-error",
    );
    expect(screen.getByLabelText("Status")).toHaveAttribute("aria-describedby", "status-error");
  });

  it("leaves aria-describedby unset on fields with no error", () => {
    render(<GoalForm action={noopAction} goal={baseGoal} />);

    expect(screen.getByLabelText("Title")).not.toHaveAttribute("aria-describedby");
    expect(screen.getByLabelText("Why it matters (optional)")).not.toHaveAttribute(
      "aria-describedby",
    );
    expect(screen.getByLabelText("Target date (optional)")).not.toHaveAttribute(
      "aria-describedby",
    );
    expect(screen.getByLabelText("Status")).not.toHaveAttribute("aria-describedby");
  });
});
