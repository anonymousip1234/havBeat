"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  BarChart3,
  CheckCircle2,
  Compass,
  LayoutDashboard,
  Lightbulb,
  NotebookPen,
  Settings,
  Sparkles,
} from "lucide-react";

import { cn } from "@/lib/utils/cn";

const NAV_GROUPS = [
  {
    heading: "Today",
    items: [
      { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
      { href: "/check-in", label: "Daily check-in", icon: CheckCircle2 },
      { href: "/reflection", label: "Reflection", icon: NotebookPen },
    ],
  },
  {
    heading: "Direction",
    items: [{ href: "/goals", label: "Goals", icon: Compass }],
  },
  {
    heading: "Understanding",
    items: [
      { href: "/insights", label: "Insights", icon: Lightbulb },
      { href: "/analytics", label: "Analytics", icon: BarChart3 },
      { href: "/assistant", label: "Assistant", icon: Sparkles },
    ],
  },
] as const;

export function NavSidebar({ className }: { className?: string }) {
  const pathname = usePathname();

  const isActive = (href: string) => pathname === href || pathname.startsWith(`${href}/`);

  return (
    <nav className={cn("flex flex-col gap-6", className)} aria-label="Main">
      {NAV_GROUPS.map((group) => (
        <div key={group.heading}>
          <p className="px-3 pb-2 text-[0.65rem] font-semibold uppercase tracking-[0.18em] text-muted-foreground">
            {group.heading}
          </p>
          <ul className="space-y-1">
            {group.items.map((item) => {
              const Icon = item.icon;
              const active = isActive(item.href);
              return (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    className={cn(
                      "group flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors",
                      active
                        ? "bg-momentum/10 font-medium text-foreground"
                        : "text-muted-foreground hover:bg-muted hover:text-foreground",
                    )}
                  >
                    <Icon
                      className={cn(
                        "h-4 w-4 shrink-0",
                        active ? "text-momentum" : "text-muted-foreground",
                      )}
                    />
                    {item.label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}

      <div className="mt-auto">
        <Link
          href="/settings"
          className={cn(
            "flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors",
            isActive("/settings")
              ? "bg-momentum/10 font-medium text-foreground"
              : "text-muted-foreground hover:bg-muted hover:text-foreground",
          )}
        >
          <Settings className="h-4 w-4" />
          Settings
        </Link>
      </div>
    </nav>
  );
}
