import Link from "next/link";
import { ArrowRight, CircleDot, Compass, LineChart, Sparkles, Sunrise } from "lucide-react";

import { Button } from "@/components/ui/button";

/**
 * Landing page.
 *
 * The narrative TODAY'S YOU → ACTIONS → PATTERNS → INSIGHTS → FUTURE YOU is the page's spine:
 * one horizontal path that literally brightens from left to right. No screenshots of invented
 * dashboards, no fabricated numbers — the honesty rule applies to marketing too.
 */

const STAGES = [
  {
    label: "Today's you",
    icon: CircleDot,
    copy: "Where you actually are, stated plainly. No streak guilt, no vanity score.",
    tone: "text-muted-foreground",
    ring: "ring-border",
  },
  {
    label: "Actions",
    icon: Compass,
    copy: "The few repeatable things that move a goal. Weighted, so effort is not flattened.",
    tone: "text-momentum",
    ring: "ring-momentum/40",
  },
  {
    label: "Patterns",
    icon: LineChart,
    copy: "Days become weeks. Scores are computed from evidence you logged, never guessed.",
    tone: "text-calm",
    ring: "ring-calm/40",
  },
  {
    label: "Insights",
    icon: Sparkles,
    copy: "Rule-based observations that cite their own numbers, plus an assistant that must too.",
    tone: "text-future",
    ring: "ring-future/40",
  },
  {
    label: "Future you",
    icon: Sunrise,
    copy: "Not a prediction. A direction you can see, because the evidence is yours.",
    tone: "text-growth",
    ring: "ring-growth/50",
  },
] as const;

export default function LandingPage() {
  return (
    <main className="relative">
      <div className="aurora animate-breathe" />

      {/* Hero */}
      <section className="relative z-10 mx-auto max-w-6xl px-6 pb-20 pt-16 md:pt-24">
        <div className="max-w-3xl animate-rise-in">
          <p className="mb-5 inline-flex items-center gap-2 rounded-full border border-border/70 bg-card/60 px-3 py-1 text-xs font-medium text-muted-foreground backdrop-blur">
            <span className="h-1.5 w-1.5 rounded-full bg-growth" />
            Personal behaviour intelligence
          </p>
          <h1 className="text-balance text-5xl font-semibold leading-[1.05] tracking-tight md:text-7xl">
            Create Your <span className="text-gradient-future">Future YOU</span>
          </h1>
          <p className="mt-6 max-w-2xl text-lg leading-relaxed text-muted-foreground md:text-xl">
            havBeat is not a habit tracker with a nicer font. It records what you actually did,
            scores it the same way every time, and turns the pattern into something you can act
            on — with every interpretation traceable back to your own data.
          </p>
          <div className="mt-9 flex flex-wrap items-center gap-3">
            <Button size="lg" variant="momentum" asChild>
              <Link href="/register">
                Begin your first goal <ArrowRight />
              </Link>
            </Button>
            <Button size="lg" variant="outline" asChild>
              <Link href="/login">I already have an account</Link>
            </Button>
          </div>
        </div>
      </section>

      {/* The path */}
      <section className="relative z-10 mx-auto max-w-6xl px-6 pb-24">
        <div className="mb-8 flex items-baseline justify-between gap-4">
          <h2 className="text-sm font-semibold uppercase tracking-[0.18em] text-muted-foreground">
            The path
          </h2>
          <p className="text-sm text-muted-foreground">Five steps, one direction.</p>
        </div>

        <div className="relative">
          {/* The path line, brightening left to right. */}
          <div
            aria-hidden
            className="absolute left-0 right-0 top-7 hidden h-px bg-gradient-to-r from-border via-momentum/60 to-growth/80 lg:block"
          />
          <ol className="grid gap-5 sm:grid-cols-2 lg:grid-cols-5">
            {STAGES.map((stage, index) => {
              const Icon = stage.icon;
              return (
                <li key={stage.label} className="relative">
                  <div
                    className={`relative z-10 mb-4 inline-flex h-14 w-14 items-center justify-center rounded-full bg-card ring-1 ${stage.ring}`}
                  >
                    <Icon className={`h-6 w-6 ${stage.tone}`} />
                  </div>
                  <p className="text-[0.7rem] font-semibold uppercase tracking-[0.16em] text-muted-foreground">
                    Step {index + 1}
                  </p>
                  <h3 className="mt-1 text-lg font-semibold tracking-tight">{stage.label}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{stage.copy}</p>
                </li>
              );
            })}
          </ol>
        </div>
      </section>

      {/* Principles */}
      <section className="relative z-10 mx-auto max-w-6xl px-6 pb-24">
        <div className="grid gap-4 md:grid-cols-3">
          {[
            {
              title: "Evidence, not vibes",
              body: "A day you did not log is not quietly rounded up. A day a goal had nothing due is not counted as a zero — it simply does not apply.",
            },
            {
              title: "Corrections are visible",
              body: "Fixing yesterday adds a new record and marks the old one superseded. Your history stays inspectable instead of being rewritten.",
            },
            {
              title: "The assistant proposes, you decide",
              body: "Nothing the AI suggests touches your goals until you confirm it. Every interpretation it offers has to cite a fact it retrieved.",
            },
          ].map((item) => (
            <div
              key={item.title}
              className="rounded-lg border border-border/70 bg-card/70 p-6 backdrop-blur"
            >
              <h3 className="text-base font-semibold tracking-tight">{item.title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{item.body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Close */}
      <section className="relative z-10 mx-auto max-w-6xl px-6 pb-28">
        <div className="relative overflow-hidden rounded-2xl border border-border/70 bg-card/60 px-8 py-14 text-center backdrop-blur">
          <div className="aurora" />
          <h2 className="relative text-3xl font-semibold tracking-tight md:text-4xl">
            One goal. Today. That is the whole beginning.
          </h2>
          <p className="relative mx-auto mt-4 max-w-xl text-muted-foreground">
            You do not need a system, a streak, or a fresh January. You need one thing you will
            repeat, and an honest record of whether you did.
          </p>
          <div className="relative mt-8">
            <Button size="lg" variant="momentum" asChild>
              <Link href="/register">
                Create your account <ArrowRight />
              </Link>
            </Button>
          </div>
        </div>
      </section>
    </main>
  );
}
