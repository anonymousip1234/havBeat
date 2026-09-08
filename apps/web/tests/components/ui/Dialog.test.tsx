import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { Dialog } from "@/components/ui/dialog";

describe("Dialog", () => {
  it("renders nothing accessible when closed", () => {
    render(
      <Dialog
        open={false}
        onCancel={vi.fn()}
        onConfirm={vi.fn()}
        title="Pause this goal?"
        description="It will stop counting as active."
        confirmLabel="Pause goal"
      />,
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("renders the title and description when open", () => {
    render(
      <Dialog
        open
        onCancel={vi.fn()}
        onConfirm={vi.fn()}
        title="Pause this goal?"
        description="It will stop counting as active."
        confirmLabel="Pause goal"
      />,
    );
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Pause this goal?");
    expect(dialog).toHaveTextContent("It will stop counting as active.");
  });

  it("moves focus into the dialog when it opens", async () => {
    render(
      <Dialog
        open
        onCancel={vi.fn()}
        onConfirm={vi.fn()}
        title="Pause this goal?"
        confirmLabel="Pause goal"
      />,
    );
    await waitFor(() =>
      expect(screen.getByRole("dialog")).toContainElement(document.activeElement as HTMLElement),
    );
  });

  it("calls onCancel and not onConfirm when Cancel is clicked", async () => {
    const onCancel = vi.fn();
    const onConfirm = vi.fn();
    render(
      <Dialog open onCancel={onCancel} onConfirm={onConfirm} title="Pause this goal?" confirmLabel="Pause goal" />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalledOnce();
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("calls onConfirm when the confirm button is clicked", async () => {
    const onConfirm = vi.fn();
    render(
      <Dialog open onCancel={vi.fn()} onConfirm={onConfirm} title="Pause this goal?" confirmLabel="Pause goal" />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Pause goal" }));
    expect(onConfirm).toHaveBeenCalledOnce();
  });

  it("calls onCancel, not onConfirm, when Escape is pressed", async () => {
    const onCancel = vi.fn();
    const onConfirm = vi.fn();
    render(
      <Dialog open onCancel={onCancel} onConfirm={onConfirm} title="Pause this goal?" confirmLabel="Pause goal" />,
    );

    await userEvent.keyboard("{Escape}");
    expect(onCancel).toHaveBeenCalledOnce();
    expect(onConfirm).not.toHaveBeenCalled();
  });
});
