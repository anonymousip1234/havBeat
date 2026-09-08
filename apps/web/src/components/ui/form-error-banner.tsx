import { Alert } from "@/components/ui/alert";

/**
 * The shared shape every top-level form-error banner in the app already rendered
 * identically: the failure message, plus an optional "Reference {id}" line when the API
 * returned a correlation id. Extracted verbatim from LoginForm/RegisterForm/GoalForm/
 * PreferencesEditor/StepShell, which each hand-wrote this exact JSX.
 *
 * Not used by OnboardingClosing's closing-screen error, which additionally renders a
 * retry button inside the alert — genuinely different behavior, kept as its own local
 * implementation rather than stretching this API to cover a one-off case.
 */
export function FormErrorBanner({
  message,
  correlationId,
  className,
}: {
  message?: string;
  correlationId?: string | null;
  className?: string;
}) {
  return (
    <Alert variant="destructive" className={className}>
      {message}
      {correlationId ? (
        <span className="mt-1 block text-xs opacity-70">Reference {correlationId}</span>
      ) : null}
    </Alert>
  );
}
