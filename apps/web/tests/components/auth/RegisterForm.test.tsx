import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { RegisterForm } from "@/components/features/auth/RegisterForm";
import type { FormState } from "@/lib/actions/types";

describe("RegisterForm", () => {
  it("submits the entered details to the injected Server Action", async () => {
    const action = vi.fn(
      async (_state: FormState, _formData: FormData): Promise<FormState> => ({ status: "success" }),
    );
    render(<RegisterForm action={action} />);

    await userEvent.type(screen.getByLabelText(/name/i), "Ada Lovelace");
    await userEvent.type(screen.getByLabelText(/email/i), "ada@example.com");
    await userEvent.type(screen.getByLabelText(/password/i), "CorrectHorse1!");
    await userEvent.click(screen.getByRole("button", { name: /create account/i }));

    expect(action).toHaveBeenCalled();
  });

  it("associates the name and email fields with their errors via aria-describedby", async () => {
    const action = vi.fn(
      async (): Promise<FormState> => ({
        status: "error",
        fieldErrors: {
          display_name: "Name is too long.",
          email: "That email is already registered.",
        },
      }),
    );
    render(<RegisterForm action={action} />);

    await userEvent.click(screen.getByRole("button", { name: /create account/i }));

    expect(await screen.findByText("Name is too long.")).toBeInTheDocument();
    expect(screen.getByLabelText(/name/i)).toHaveAttribute(
      "aria-describedby",
      "display_name-error",
    );
    expect(screen.getByLabelText(/email/i)).toHaveAttribute("aria-describedby", "email-error");
  });

  it("leaves aria-describedby unset on the name and email fields with no error", () => {
    render(<RegisterForm action={vi.fn()} />);

    expect(screen.getByLabelText(/name/i)).not.toHaveAttribute("aria-describedby");
    expect(screen.getByLabelText(/email/i)).not.toHaveAttribute("aria-describedby");
  });
});
