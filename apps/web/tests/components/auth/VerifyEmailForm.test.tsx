import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { VerifyEmailForm } from "@/components/features/auth/VerifyEmailForm";
import type { FormState } from "@/lib/actions/types";

describe("VerifyEmailForm", () => {
  it("does not verify automatically — it waits for an explicit click", () => {
    const action = vi.fn();
    render(<VerifyEmailForm token="raw-token" action={action} resendAction={vi.fn()} />);

    expect(action).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: /verify my email/i })).toBeInTheDocument();
  });

  it("submits the token to the injected action on click", async () => {
    const action = vi.fn(
      async (_state: FormState, _formData: FormData): Promise<FormState> => ({
        status: "success",
        message: "Your email address has been verified.",
      }),
    );
    render(<VerifyEmailForm token="raw-token" action={action} resendAction={vi.fn()} />);

    await userEvent.click(screen.getByRole("button", { name: /verify my email/i }));

    expect(action).toHaveBeenCalled();
    const formData = action.mock.calls[0]![1];
    expect(formData.get("token")).toBe("raw-token");
  });

  it("shows a success state with a link to the dashboard", async () => {
    const action = vi.fn(
      async (): Promise<FormState> => ({
        status: "success",
        message: "Your email address has been verified.",
      }),
    );
    render(<VerifyEmailForm token="raw-token" action={action} resendAction={vi.fn()} />);

    await userEvent.click(screen.getByRole("button", { name: /verify my email/i }));

    expect(await screen.findByText("Your email address has been verified.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /go to your dashboard/i })).toHaveAttribute(
      "href",
      "/dashboard",
    );
  });

  it("offers a resend form on failure, without ever auto-retrying", async () => {
    const action = vi.fn(
      async (): Promise<FormState> => ({
        status: "error",
        message: "This verification link is invalid or has expired. Request a new one.",
      }),
    );
    const resendAction = vi.fn(
      async (): Promise<FormState> => ({
        status: "success",
        message: "If an account exists for that email and needs verifying, you'll receive a link shortly.",
      }),
    );
    render(<VerifyEmailForm token="raw-token" action={action} resendAction={resendAction} />);

    await userEvent.click(screen.getByRole("button", { name: /verify my email/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/invalid or has expired/i);
    expect(resendAction).not.toHaveBeenCalled();

    await userEvent.type(screen.getByRole("textbox"), "someone@example.com");
    await userEvent.click(screen.getByRole("button", { name: /resend verification email/i }));

    expect(resendAction).toHaveBeenCalled();
    expect(
      await screen.findByText(/you'll receive a link shortly/i),
    ).toBeInTheDocument();
  });

  it("shows a missing-token state and never renders a submit button when there is no token", () => {
    render(<VerifyEmailForm token={null} action={vi.fn()} resendAction={vi.fn()} />);

    expect(screen.getByText(/missing its token/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /verify my email/i })).not.toBeInTheDocument();
  });
});
