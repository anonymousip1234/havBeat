import type { Metadata } from "next";

import { ComingSoon } from "@/components/layout/ComingSoon";

export const metadata: Metadata = { title: "Analytics" };

export default function Page() {
  return (
    <ComingSoon
      eyebrow="Understanding"
      title="Analytics"
      description="Daily and weekly score history, per goal and across all of them."
      whatItWillDo={[
        "Daily rows, Monday-anchored weekly means, and cross-goal summaries.",
        "Days on which a goal had no eligible action stay undefined rather than counting as zero.",
        "Older scoring versions remain readable exactly as they were computed.",
      ]}
    />
  );
}
