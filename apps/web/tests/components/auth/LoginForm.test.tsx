import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { LoginForm } from "@/components/features/auth/LoginForm";
import type { FormState } from "@/lib/actions/types";

describe("LoginForm", () => {
  it("submits the credentials to the injected Server Action", async () => {
    const action = vi.fn(
      async (_state: FormState, _formData: FormData): Promise<FormState> => ({ status: "success" }),
    );
    render(<LoginForm action={action} />);

    await userEvent.type(screen.getByLabelText(/email/i), "you@example.com");
    await userEvent.type(screen.getByLabelText(/password/i), "CorrectHorse1!");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));

    await waitFor(() => expect(action).toHaveBeenCalledOnce());
    const formData = action.mock.calls[0]![1];
    expect(formData.get("email")).toBe("you@example.com");
    expect(formData.get("password")).toBe("CorrectHorse1!");
  });

  it("shows the API's message and correlation id when the action fails", async () => {
    const action = vi.fn(
      async (): Promise<FormState> => ({
        status: "error",
        message: "Invalid email or password.",
        correlationId: "6818a625",
      }),
    );
    render(<LoginForm action={action} />);

    await userEvent.type(screen.getByLabelText(/email/i), "you@example.com");
    await userEvent.type(screen.getByLabelText(/password/i), "wrong");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password.");
    expect(screen.getByText(/6818a625/)).toBeInTheDocument();
  });

  it("carries a redirect target through the form so post-login lands where you were going", () => {
    render(<LoginForm action={vi.fn()} redirectTo="/goals" />);

    const hidden = document.querySelector('input[name="redirect"]');
    expect(hidden).toHaveValue("/goals");
  });
});
