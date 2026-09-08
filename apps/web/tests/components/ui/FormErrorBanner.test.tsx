import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { FormErrorBanner } from "@/components/ui/form-error-banner";

describe("FormErrorBanner", () => {
  it("renders the supplied message inside an alert", () => {
    render(<FormErrorBanner message="Invalid email or password." />);
    expect(screen.getByRole("alert")).toHaveTextContent("Invalid email or password.");
  });

  it("renders the reference line when a correlation id is supplied", () => {
    render(<FormErrorBanner message="Something went wrong." correlationId="6818a625" />);
    expect(screen.getByText(/Reference 6818a625/)).toBeInTheDocument();
  });

  it("does not render a reference line when there is no correlation id", () => {
    render(<FormErrorBanner message="Something went wrong." />);
    expect(screen.queryByText(/Reference/)).not.toBeInTheDocument();
  });
});
