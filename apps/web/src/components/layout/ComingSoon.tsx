import Link from "next/link";
import { Construction } from "lucide-react";

import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/layout/PageHeader";

/**
 * The stub screen for routes that exist but are not built yet.
 *
 * It says "coming soon" plainly and shows nothing else. No placeholder charts, no sample rows —
 * a fake preview here would be indistinguishable from real data at a glance, which is exactly
 * the failure mode this product cannot afford.
 */
export function ComingSoon({
  eyebrow,
  title,
  description,
  whatItWillDo,
}: {
  eyebrow: string;
  title: string;
  description: string;
  whatItWillDo?: string[];
}) {
  return (
    <div className="mx-auto max-w-3xl px-5 py-8">
      <PageHeader eyebrow={eyebrow} title={title} description={description} />

      <div className="rounded-lg border border-dashed border-border p-8">
        <div className="flex items-center gap-3">
          <Construction className="h-5 w-5 text-warn" />
          <p className="text-base font-medium">Coming soon</p>
        </div>
        <p className="mt-2 text-sm text-muted-foreground">
          This screen is not built yet. Nothing is being hidden from you — there is simply nothing
          here to show.
        </p>

        {whatItWillDo?.length ? (
          <ul className="mt-5 space-y-1.5 text-sm text-muted-foreground">
            {whatItWillDo.map((item) => (
              <li key={item} className="flex gap-2">
                <span aria-hidden className="mt-2 h-1 w-1 shrink-0 rounded-full bg-momentum" />
                {item}
              </li>
            ))}
          </ul>
        ) : null}

        <div className="mt-7 flex gap-3">
          <Button variant="outline" asChild>
            <Link href="/dashboard">Back to dashboard</Link>
          </Button>
          <Button variant="ghost" asChild>
            <Link href="/goals">Goals</Link>
          </Button>
        </div>
      </div>
    </div>
  );
}
