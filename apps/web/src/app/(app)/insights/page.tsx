import type { Metadata } from "next";

import { ComingSoon } from "@/components/layout/ComingSoon";

export const metadata: Metadata = { title: "Insights" };

export default function Page() {
  return (
    <ComingSoon
      eyebrow="Understanding"
      title="Insights"
      description="Rule-based observations computed from your stored metrics, each carrying the evidence that justified it."
      whatItWillDo={[
        "Deterministic observations, not model output, generated per goal over a chosen window.",
        "Every insight names the numbers behind it, and can be acknowledged once you have read it.",
        "Re-running refreshes existing observations instead of piling up duplicates.",
      ]}
    />
  );
}
