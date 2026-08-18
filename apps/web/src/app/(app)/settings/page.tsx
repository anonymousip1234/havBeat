import type { Metadata } from "next";

import { ComingSoon } from "@/components/layout/ComingSoon";

export const metadata: Metadata = { title: "Settings" };

export default function Page() {
  return (
    <ComingSoon
      eyebrow="Account"
      title="Settings"
      description="Your display name, timezone, and password."
      whatItWillDo={[
        "Changing your timezone affects future days only; days already recorded stay as they were.",
        "Changing your password signs out every session, including this one.",
        "Sign out everywhere, from one place.",
      ]}
    />
  );
}
