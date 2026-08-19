/**
 * The whole check-in mechanism, readable in well under 60 seconds.
 *
 * Deliberately short: three sentences, no scrolling, no expand/collapse state to manage.
 * The worked example at the end is explicitly hypothetical ("if you complete... your score
 * would land around...") so it can never be mistaken for the user's own number — the real
 * one only ever comes from an actual `POST /action-logs` response, shown per goal below.
 */
export function CheckInExplainer() {
  return (
    <div className="rounded-lg border border-border/70 bg-muted/30 p-4 text-sm">
      <p className="font-medium text-foreground">How this works</p>
      <ol className="mt-2 list-decimal space-y-1 pl-4 text-muted-foreground">
        <li>Mark each action below Completed, Partial, or Skipped for today.</li>
        <li>
          Partial only applies to actions with a target amount — enter how much you actually
          did.
        </li>
        <li>
          Your real score appears the moment you log something, and updates as you go. Changed
          your mind? Log the action again — it replaces today&apos;s entry without losing the
          history.
        </li>
      </ol>
      <p className="mt-2.5 border-t border-border/60 pt-2.5 text-xs text-muted-foreground">
        <span className="font-medium text-foreground">Example:</span> if a goal has three
        daily actions of equal weight and you complete two of them today, that goal&apos;s
        score would land around 67% — never a real number until you actually log something.
      </p>
    </div>
  );
}
