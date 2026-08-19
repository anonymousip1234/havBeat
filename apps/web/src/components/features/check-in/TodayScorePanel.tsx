import Link from "next/link";

import { GoalProgressRing } from "@/components/features/goals/GoalProgressRing";
import { formatPercent } from "@/lib/utils/score";

/**
 * One goal's real today-score — and only ever a real one.
 *
 * `liveScore` is set exclusively from an actual `POST /action-logs` response made this
 * session (see `CheckInView`); there is no other source. Before that write happens this
 * renders no number at all, not a placeholder ring — the illustrative walkthrough lives
 * once, up in `CheckInExplainer`, clearly labeled "Example" and never repeated here as
 * something that could be mistaken for this goal's actual data.
 */
export function TodayScorePanel({
  goalTitle,
  liveScore,
  hasPriorLogToday,
}: {
  goalTitle: string;
  liveScore: { score: string | null; scoringAlgorithmVersion: string } | null;
  /** A log already exists for this goal today from earlier — just not fetched this session. */
  hasPriorLogToday: boolean;
}) {
  if (liveScore) {
    return (
      <div className="flex items-center gap-4 rounded-md border border-border/70 px-4 py-3">
        <GoalProgressRing score={liveScore.score} size={56} label={`${goalTitle}, today's score`} />
        <div>
          <p className="text-sm font-medium">Today&apos;s score for &quot;{goalTitle}&quot;</p>
          <p className="text-xs text-muted-foreground">
            {formatPercent(liveScore.score)} so far, from what you just logged — it rises as you
            log the rest of today&apos;s actions (scoring {liveScore.scoringAlgorithmVersion}).
          </p>
        </div>
      </div>
    );
  }

  if (hasPriorLogToday) {
    return (
      <div className="rounded-md border border-dashed border-border/70 bg-muted/20 px-4 py-3 text-xs text-muted-foreground">
        You already logged something for &quot;{goalTitle}&quot; earlier today. Log another action
        below to see today&apos;s score update here, or{" "}
        <Link href="/dashboard" className="font-medium text-momentum underline-offset-4 hover:underline">
          check your Dashboard
        </Link>{" "}
        for the current number.
      </div>
    );
  }

  return (
    <div className="rounded-md border border-dashed border-border/70 bg-muted/20 px-4 py-3 text-xs text-muted-foreground">
      Nothing logged for &quot;{goalTitle}&quot; yet today — log an action below and your real
      score for today appears right here.
    </div>
  );
}
