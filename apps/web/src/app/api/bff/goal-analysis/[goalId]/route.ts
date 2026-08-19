import { NextResponse } from "next/server";

import { getGoalAnalysis } from "@/lib/api/dashboard";

import { bffError, requireSession } from "../../_shared";

export const dynamic = "force-dynamic";

export async function GET(_request: Request, { params }: { params: Promise<{ goalId: string }> }) {
  const unauthorized = await requireSession();
  if (unauthorized) return unauthorized;

  const { goalId } = await params;

  try {
    return NextResponse.json(await getGoalAnalysis(goalId));
  } catch (error) {
    return bffError(error);
  }
}
