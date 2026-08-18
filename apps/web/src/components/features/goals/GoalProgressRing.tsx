import { cn } from "@/lib/utils/cn";
import { momentumBand, parseScore } from "@/lib/utils/score";

/**
 * A score as a ring.
 *
 * `null` is rendered as a dashed, empty ring with an em dash — not 0%. In this domain a score
 * of null means "the goal had nothing eligible", which is a different statement from "you
 * scored zero", and the UI must not blur the two.
 */
export function GoalProgressRing({
  score,
  size = 64,
  label,
  className,
}: {
  score: string | number | null;
  size?: number;
  label?: string;
  className?: string;
}) {
  const value = parseScore(score);
  const band = momentumBand(score);
  const stroke = 6;
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;
  const clamped = value === null ? 0 : Math.min(Math.max(value, 0), 1);

  const strokeColor =
    band === "strong"
      ? "hsl(var(--accent-growth))"
      : band === "building"
        ? "hsl(var(--accent-momentum))"
        : band === "low"
          ? "hsl(var(--accent-warn))"
          : "hsl(var(--muted-foreground))";

  return (
    <div className={cn("relative inline-flex items-center justify-center", className)}>
      <svg
        width={size}
        height={size}
        role="img"
        aria-label={
          value === null
            ? `${label ?? "Score"}: no data`
            : `${label ?? "Score"}: ${Math.round(value * 100)} percent`
        }
      >
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke="hsl(var(--border))"
          strokeWidth={stroke}
          strokeDasharray={value === null ? "3 5" : undefined}
        />
        {value === null ? null : (
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke={strokeColor}
            strokeWidth={stroke}
            strokeLinecap="round"
            strokeDasharray={circumference}
            strokeDashoffset={circumference * (1 - clamped)}
            transform={`rotate(-90 ${size / 2} ${size / 2})`}
          />
        )}
      </svg>
      <span
        aria-hidden
        className="absolute text-sm font-semibold tabular-nums"
        style={{ fontSize: Math.max(11, size * 0.22) }}
      >
        {value === null ? "—" : `${Math.round(value * 100)}%`}
      </span>
    </div>
  );
}
