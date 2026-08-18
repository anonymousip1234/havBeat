import type { Metadata } from "next";

import { ComingSoon } from "@/components/layout/ComingSoon";

export const metadata: Metadata = { title: "Assistant" };

export default function Page() {
  return (
    <ComingSoon
      eyebrow="Understanding"
      title="Assistant"
      description="A conversation with an assistant that can read your data and can never change it on its own."
      whatItWillDo={[
        "Answers separate retrieved facts from interpretation, and every interpretation cites a fact.",
        "Suggested changes arrive as proposals; nothing is written until you confirm one.",
        "If it cannot produce a safe answer it fails closed and says so, leaving your data untouched.",
      ]}
    />
  );
}
