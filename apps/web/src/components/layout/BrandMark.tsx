import { cn } from "@/lib/utils/cn";

/**
 * The brand mark: a rising beat line. Two strokes — the faint one is where you are, the bright
 * one is the trajectory. It is the whole product thesis in 24 pixels.
 */
export function BrandMark({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 28 28"
      role="img"
      aria-label="havBeat"
      className={cn("h-7 w-7", className)}
      fill="none"
    >
      <defs>
        <linearGradient id="hb-mark" x1="0" y1="28" x2="28" y2="0">
          <stop offset="0%" stopColor="hsl(var(--accent-momentum))" />
          <stop offset="55%" stopColor="hsl(var(--accent-future))" />
          <stop offset="100%" stopColor="hsl(var(--accent-calm))" />
        </linearGradient>
      </defs>
      <path
        d="M2 21c3.4 0 4.6-6 7-6s3 5 5.4 5S18 8 21 8s3 6 5 6"
        stroke="hsl(var(--muted-foreground))"
        strokeOpacity="0.35"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <path
        d="M2 24.5C6 24.5 9 4 14 4s6 14 12 14"
        stroke="url(#hb-mark)"
        strokeWidth="2.4"
        strokeLinecap="round"
      />
    </svg>
  );
}
