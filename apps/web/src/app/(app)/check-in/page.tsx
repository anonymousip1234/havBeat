import type { Metadata } from "next";

import { ComingSoon } from "@/components/layout/ComingSoon";

export const metadata: Metadata = { title: "Daily check-in" };

export default function Page() {
  return (
    <ComingSoon
      eyebrow="Today"
      title="Daily check-in"
      description="Record what you actually did today, action by action."
      whatItWillDo={[
        "Log each of today’s eligible actions as completed, partial, or skipped.",
        "Correcting a day adds a new record and supersedes the old one, so the trail stays intact.",
        "Each write carries an idempotency key, so a dropped connection cannot double-log a day.",
      ]}
    />
  );
}
