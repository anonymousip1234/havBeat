import { NextResponse } from "next/server";

import { listGoals } from "@/lib/api/goals";
import type { GoalStatus } from "@/lib/api/types";

import { bffError, requireSession } from "../_shared";

export const dynamic = "force-dynamic";

const STATUSES: GoalStatus[] = ["active", "paused", "achieved", "archived"];

export async function GET(request: Request) {
  const unauthorized = await requireSession();
  if (unauthorized) return unauthorized;

  const requested = new URL(request.url).searchParams.get("status");
  const status = STATUSES.find((candidate) => candidate === requested);

  try {
    return NextResponse.json(await listGoals({ status, limit: 100 }));
  } catch (error) {
    return bffError(error);
  }
}
