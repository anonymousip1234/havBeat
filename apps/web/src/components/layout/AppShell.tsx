import Link from "next/link";

import { BrandMark } from "@/components/layout/BrandMark";
import { NavSidebar } from "@/components/layout/NavSidebar";
import { TopBar } from "@/components/layout/TopBar";

/** Authenticated chrome. Presentational: the session data arrives as props. */
export function AppShell({
  children,
  displayName,
  email,
  timezone,
}: {
  children: React.ReactNode;
  displayName: string;
  email: string;
  timezone: string;
}) {
  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[16rem_1fr]">
      <aside className="hidden border-r border-border/60 bg-card/40 lg:flex lg:min-h-screen lg:flex-col lg:gap-6 lg:p-4">
        <Link href="/dashboard" className="flex items-center gap-2 px-2 py-2">
          <BrandMark />
          <span className="text-base font-semibold tracking-tight">havBeat</span>
        </Link>
        <NavSidebar className="flex-1" />
      </aside>

      <div className="flex min-h-screen flex-col">
        <TopBar displayName={displayName} email={email} timezone={timezone} />
        {/* Mobile nav: the same links, laid out horizontally and scrollable.
            The mask-image fades both edges as a constant "scroll me" hint —
            same technique as MomentumCard's decorative glow, applied
            horizontally instead of vertically; no scroll-position JS needed. */}
        <div className="overflow-x-auto border-b border-border/60 px-3 py-2 lg:hidden [mask-image:linear-gradient(to_right,transparent,black_16px,black_calc(100%-16px),transparent)]">
          <NavSidebar className="flex-row gap-4 [&_p]:hidden [&_ul]:flex [&_ul]:gap-1 [&>div]:contents [&>div:last-child]:contents" />
        </div>
        <main className="flex-1">{children}</main>
      </div>
    </div>
  );
}
