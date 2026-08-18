import Link from "next/link";

import { Button } from "@/components/ui/button";
import { BrandMark } from "@/components/layout/BrandMark";

export default function MarketingLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="relative min-h-screen overflow-x-hidden">
      <header className="relative z-10 mx-auto flex max-w-6xl items-center justify-between px-6 py-6">
        <Link href="/" className="flex items-center gap-2">
          <BrandMark />
          <span className="text-lg font-semibold tracking-tight">havBeat</span>
        </Link>
        <nav className="flex items-center gap-2">
          <Button variant="ghost" asChild>
            <Link href="/login">Sign in</Link>
          </Button>
          <Button variant="momentum" asChild>
            <Link href="/register">Start</Link>
          </Button>
        </nav>
      </header>
      {children}
      <footer className="relative z-10 mx-auto max-w-6xl px-6 py-10 text-xs text-muted-foreground">
        <div className="hairline mb-6 h-px w-full" />
        havBeat · behaviour intelligence for one person: you.
      </footer>
    </div>
  );
}
