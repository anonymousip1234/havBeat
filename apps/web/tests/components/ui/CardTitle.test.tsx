import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CardTitle } from "@/components/ui/card";

describe("CardTitle", () => {
  it("renders as an h3 by default", () => {
    render(<CardTitle>Momentum</CardTitle>);
    expect(screen.getByRole("heading", { level: 3, name: "Momentum" })).toBeInTheDocument();
  });

  it("renders as the requested heading level when `as` is given", () => {
    render(<CardTitle as="h2">Momentum</CardTitle>);
    expect(screen.getByRole("heading", { level: 2, name: "Momentum" })).toBeInTheDocument();
  });

  it("applies the same visual classes regardless of heading level", () => {
    render(<CardTitle as="h2">Momentum</CardTitle>);
    const heading = screen.getByRole("heading", { level: 2, name: "Momentum" });
    expect(heading).toHaveClass(
      "text-xs",
      "font-semibold",
      "uppercase",
      "tracking-[0.14em]",
      "text-muted-foreground",
    );
  });
});
