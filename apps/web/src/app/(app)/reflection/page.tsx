import type { Metadata } from "next";

import { ComingSoon } from "@/components/layout/ComingSoon";

export const metadata: Metadata = { title: "Reflection" };

export default function Page() {
  return (
    <ComingSoon
      eyebrow="Today"
      title="Daily reflection"
      description="A short written note and a mood, attached to the day it belongs to."
      whatItWillDo={[
        "Free-text reflection with an optional mood of 1-5, optionally tied to one goal.",
        "Reflections are editable, unlike logs: nothing is scored from them.",
        "The day a reflection belongs to is fixed by your timezone at write time.",
      ]}
    />
  );
}
