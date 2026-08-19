"use client";

import * as React from "react";

import { cn } from "@/lib/utils/cn";

/**
 * A pressable multi-select "chip".
 *
 * A real `<button aria-pressed>`, not a styled `<div>`: Tab reaches it and Space/Enter
 * toggles it for free, and a screen reader announces "pressed" / "not pressed" without
 * any extra ARIA wiring. Used for the onboarding "up to 3" multi-selects instead of
 * checkboxes because the group needs to actively refuse a 4th selection (disabling the
 * remaining chips), which a native checkbox group cannot express on its own.
 */
export const ToggleChip = React.forwardRef<
  HTMLButtonElement,
  {
    pressed: boolean;
    disabled?: boolean;
    onPressedChange: (next: boolean) => void;
    children: React.ReactNode;
    className?: string;
  }
>(({ pressed, disabled, onPressedChange, children, className }, ref) => (
  <button
    ref={ref}
    type="button"
    aria-pressed={pressed}
    disabled={disabled}
    onClick={() => onPressedChange(!pressed)}
    className={cn(
      "rounded-full border px-4 py-2 text-left text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:cursor-not-allowed disabled:opacity-40",
      pressed
        ? "border-transparent bg-gradient-future text-white shadow-sm"
        : "border-input bg-background text-foreground hover:bg-muted",
      className,
    )}
  >
    {children}
  </button>
));
ToggleChip.displayName = "ToggleChip";
