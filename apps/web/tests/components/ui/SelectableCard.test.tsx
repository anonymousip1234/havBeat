import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { SelectableCard } from "@/components/ui/selectable-card";

describe("SelectableCard", () => {
  it("renders a real native radio input with the label as its accessible name", () => {
    render(
      <SelectableCard name="fruit" value="apple" checked={false} onChange={vi.fn()}>
        Apple
      </SelectableCard>,
    );

    const radio = screen.getByRole("radio", { name: "Apple" });
    expect(radio).toHaveAttribute("type", "radio");
    expect(radio).toHaveAttribute("name", "fruit");
    expect(radio).toHaveAttribute("value", "apple");
  });

  it("reflects the checked state on the underlying input", () => {
    render(
      <SelectableCard name="fruit" value="apple" checked onChange={vi.fn()}>
        Apple
      </SelectableCard>,
    );
    expect(screen.getByRole("radio", { name: "Apple" })).toBeChecked();
  });

  it("calls onChange with the option's value when clicked", async () => {
    const onChange = vi.fn();
    render(
      <SelectableCard name="fruit" value="apple" checked={false} onChange={onChange}>
        Apple
      </SelectableCard>,
    );

    await userEvent.click(screen.getByText("Apple"));
    expect(onChange).toHaveBeenCalledWith("apple");
  });

  it("is keyboard-selectable — Tab reaches it and Space selects it", async () => {
    const onChange = vi.fn();
    render(
      <SelectableCard name="fruit" value="apple" checked={false} onChange={onChange}>
        Apple
      </SelectableCard>,
    );

    await userEvent.tab();
    expect(screen.getByRole("radio", { name: "Apple" })).toHaveFocus();

    await userEvent.keyboard(" ");
    expect(onChange).toHaveBeenCalledWith("apple");
  });

  it("marks the input required when asked to", () => {
    render(
      <SelectableCard name="fruit" value="apple" checked={false} onChange={vi.fn()} required>
        Apple
      </SelectableCard>,
    );
    expect(screen.getByRole("radio", { name: "Apple" })).toBeRequired();
  });
});
