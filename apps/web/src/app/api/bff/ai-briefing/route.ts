import { NextResponse } from "next/server";

import { getDashboardBriefing } from "@/lib/api/assistant";

import { bffError, requireSession } from "../_shared";

export const dynamic = "force-dynamic";

/**
 * The AI panel's data.
 *
 * Kept on its own route precisely so it can fail alone: a 503 `ai_unavailable` here reaches
 * one TanStack query and one card, and no other dashboard panel is aware of it.
 */
export async function GET() {
  const unauthorized = await requireSession();
  if (unauthorized) return unauthorized;

  try {
    return NextResponse.json(await getDashboardBriefing());
  } catch (error) {
    return bffError(error);
  }
}
