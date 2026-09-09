import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ForgotPasswordForm } from "@/components/features/auth/ForgotPasswordForm";
import type { FormState } from "@/lib/actions/types";

const GENERIC_MESSAGE = "If an account exists for that email, you'll receive a password reset link shortly.";

describe("ForgotPasswordForm", () => {
  it("shows the same generic success message the action returns, for any email", async () => {
    const action = vi.fn(
      async (): Promise<FormState> => ({ status: "success", message: GENERIC_MESSAGE }),
    );
    render(<ForgotPasswordForm action={action} />);

    await userEvent.type(screen.getByLabelText(/email/i), "someone@example.com");
    await userEvent.click(screen.getByRole("button", { name: /send reset link/i }));

    expect(await screen.findByText(GENERIC_MESSAGE)).toBeInTheDocument();
    // The honesty rule extends here: nothing in the rendered success state may claim
    // the address was found, only the generic wording the backend actually returned.
    expect(screen.queryByText(/we found your account/i)).not.toBeInTheDocument();
  });

  it("submits the entered email to the injected action", async () => {
    const action = vi.fn(
      async (_state: FormState, _formData: FormData): Promise<FormState> => ({
        status: "success",
        message: GENERIC_MESSAGE,
      }),
    );
    render(<ForgotPasswordForm action={action} />);

    await userEvent.type(screen.getByLabelText(/email/i), "someone@example.com");
    await userEvent.click(screen.getByRole("button", { name: /send reset link/i }));

    expect(action).toHaveBeenCalled();
    const formData = action.mock.calls[0]![1];
    expect(formData.get("email")).toBe("someone@example.com");
  });

  it("shows the API's error message and correlation id when the action fails", async () => {
    const action = vi.fn(
      async (): Promise<FormState> => ({
        status: "error",
        message: "Something went wrong. Please try again.",
        correlationId: "abc12345",
      }),
    );
    render(<ForgotPasswordForm action={action} />);

    await userEvent.type(screen.getByLabelText(/email/i), "someone@example.com");
    await userEvent.click(screen.getByRole("button", { name: /send reset link/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong.");
    expect(screen.getByText(/abc12345/)).toBeInTheDocument();
  });

  it("associates the email field with its error via aria-describedby", async () => {
    const action = vi.fn(
      async (): Promise<FormState> => ({
        status: "error",
        fieldErrors: { email: "Enter a valid email address." },
      }),
    );
    render(<ForgotPasswordForm action={action} />);

    await userEvent.click(screen.getByRole("button", { name: /send reset link/i }));

    expect(await screen.findByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.getByLabelText(/email/i)).toHaveAttribute("aria-describedby", "email-error");
  });
});
