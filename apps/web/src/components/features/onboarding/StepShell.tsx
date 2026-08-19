"use client";

import * as React from "react";
import { ArrowLeft } from "lucide-react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

/**
 * Shared chrome for one onboarding step: heading, optional description, an error slot,
 * and an optional Back control. Every step in the wizard renders through this, so the
 * five stages read as one consistent experience rather than five different screens.
 *
 * Moves focus to the step heading whenever a *new* step mounts (`OnboardingExperience`
 * keys each step by its stage, so this effect fires exactly on navigation) — without it,
 * a keyboard or screen-reader user advancing the wizard is left focused on a button that
 * no longer exists in the DOM.
 */
export function StepShell({
  title,
  description,
  onBack,
  error,
  correlationId,
  children,
}: {
  title: string;
  description?: string;
  onBack?: () => void;
  error?: string;
  correlationId?: string | null;
  children: React.ReactNode;
}) {
  const headingRef = React.useRef<HTMLHeadingElement>(null);

  React.useEffect(() => {
    headingRef.current?.focus();
  }, []);

  return (
    <div className="animate-rise-in">
      {onBack ? (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={onBack}
          className="mb-4 -ml-2 text-muted-foreground"
        >
          <ArrowLeft /> Back
        </Button>
      ) : null}

      <h2
        ref={headingRef}
        tabIndex={-1}
        className="text-2xl font-semibold tracking-tight outline-none sm:text-3xl"
      >
        {title}
      </h2>
      {description ? (
        <p className="mt-2.5 max-w-xl text-sm text-muted-foreground">{description}</p>
      ) : null}

      {error ? (
        <Alert variant="destructive" className="mt-5">
          {error}
          {correlationId ? (
            <span className="mt-1 block text-xs opacity-70">Reference {correlationId}</span>
          ) : null}
        </Alert>
      ) : null}

      <div className="mt-7">{children}</div>
    </div>
  );
}
