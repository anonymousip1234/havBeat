import { cn } from "@/lib/utils/cn";

/**
 * A segmented progress bar, not a percentage — five short, named stages read as "almost
 * done with a short thing," which is the feeling onboarding should have. `aria-current`
 * on the active segment plus the visible "Step X of Y" caption cover both a screen
 * reader landing mid-DOM and a sighted user glancing at the page.
 */
export function OnboardingProgress({
  stepIndex,
  stepLabels,
}: {
  stepIndex: number;
  stepLabels: readonly string[];
}) {
  return (
    <div>
      <ol aria-label="Onboarding progress" className="flex items-center gap-1.5">
        {stepLabels.map((label, index) => (
          <li key={label} className="flex-1">
            <span
              aria-current={index === stepIndex ? "step" : undefined}
              aria-label={`${label}${index < stepIndex ? " (completed)" : index === stepIndex ? " (current)" : ""}`}
              className={cn(
                "block h-1.5 rounded-full transition-colors",
                index <= stepIndex ? "bg-gradient-future" : "bg-muted",
              )}
            />
          </li>
        ))}
      </ol>
      <p className="mt-2.5 text-xs font-medium text-muted-foreground">
        Step {stepIndex + 1} of {stepLabels.length} · {stepLabels[stepIndex]}
      </p>
    </div>
  );
}
