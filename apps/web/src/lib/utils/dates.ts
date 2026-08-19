/**
 * Formatting for the plain `YYYY-MM-DD` local-date strings the API returns.
 *
 * These are calendar dates with no attached time — the API computes and freezes them
 * server-side from the user's timezone (see `docs/database.md`). Formatting them must not
 * re-introduce a timezone: parsing as UTC midnight and *displaying* in UTC (regardless of
 * the browser's own offset) is what keeps "2026-08-17" rendering as the 17th everywhere,
 * instead of shifting a day for anyone west of UTC.
 */

function parseLocalDate(value: string): Date {
  return new Date(`${value}T00:00:00Z`);
}

export function formatShortDate(value: string | null | undefined): string {
  if (!value) return "—";
  return parseLocalDate(value).toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

export function formatLongDate(value: string): string {
  return parseLocalDate(value).toLocaleDateString(undefined, {
    weekday: "long",
    year: "numeric",
    month: "long",
    day: "numeric",
    timeZone: "UTC",
  });
}

/**
 * Today's date, as the API would compute it for a user in `timezone` — i.e. in `YYYY-MM-DD`.
 * The `en-CA` locale is a deliberate trick: it's the one built-in `Intl` locale that formats
 * dates as `YYYY-MM-DD`, so no manual zero-padding is needed.
 */
export function todayInTimezone(timezone: string): string {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: timezone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date());
  } catch {
    // An invalid/unrecognised zone name should never crash a render — fall back to UTC.
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "UTC",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date());
  }
}
