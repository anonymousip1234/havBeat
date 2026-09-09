import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ResetPasswordForm } from "@/components/features/auth/ResetPasswordForm";
import type { FormState } from "@/lib/actions/types";

describe("ResetPasswordForm", () => {
  it("submits the token and the new password to the injected action", async () => {
    const action = vi.fn(
      async (_state: FormState, _formData: FormData): Promise<FormState> => ({
        status: "success",
        message: "Your password has been changed. Please sign in again.",
      }),
    );
    render(<ResetPasswordForm token="raw-token-value" action={action} />);

    await userEvent.type(screen.getByLabelText(/new password/i), "BrandNewPassw0rd!");
    await userEvent.click(screen.getByRole("button", { name: /set new password/i }));

    expect(action).toHaveBeenCalled();
    const formData = action.mock.calls[0]![1];
    expect(formData.get("token")).toBe("raw-token-value");
    expect(formData.get("new_password")).toBe("BrandNewPassw0rd!");
  });

  it("shows a success state with a link to sign in", async () => {
    const action = vi.fn(
      async (): Promise<FormState> => ({
        status: "success",
        message: "Your password has been changed. Please sign in again.",
      }),
    );
    render(<ResetPasswordForm token="raw-token-value" action={action} />);

    await userEvent.type(screen.getByLabelText(/new password/i), "BrandNewPassw0rd!");
    await userEvent.click(screen.getByRole("button", { name: /set new password/i }));

    expect(
      await screen.findByText("Your password has been changed. Please sign in again."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /sign in/i })).toHaveAttribute("href", "/login");
  });

  it("shows the same generic error for an invalid, expired, or reused token", async () => {
    const action = vi.fn(
      async (): Promise<FormState> => ({
        status: "error",
        message: "This password reset link is invalid or has expired. Request a new one.",
        correlationId: "def67890",
      }),
    );
    render(<ResetPasswordForm token="raw-token-value" action={action} />);

    await userEvent.type(screen.getByLabelText(/new password/i), "BrandNewPassw0rd!");
    await userEvent.click(screen.getByRole("button", { name: /set new password/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/invalid or has expired/i);
  });

  it("associates the password field with a validation error via aria-describedby", async () => {
    const action = vi.fn(
      async (): Promise<FormState> => ({
        status: "error",
        fieldErrors: { new_password: "Password must contain either mixed case or a digit." },
      }),
    );
    render(<ResetPasswordForm token="raw-token-value" action={action} />);

    await userEvent.click(screen.getByRole("button", { name: /set new password/i }));

    expect(
      await screen.findByText("Password must contain either mixed case or a digit."),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/new password/i)).toHaveAttribute(
      "aria-describedby",
      "new-password-hint new-password-error",
    );
  });

  it("leaves aria-describedby pointing only at the hint when there is no error", () => {
    render(<ResetPasswordForm token="raw-token-value" action={vi.fn()} />);

    expect(screen.getByLabelText(/new password/i)).toHaveAttribute(
      "aria-describedby",
      "new-password-hint",
    );
  });
});
