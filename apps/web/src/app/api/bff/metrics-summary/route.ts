import { NextResponse } from "next/server";

import { getMetricsSummary } from "@/lib/api/metrics";

import { bffError, requireSession } from "../_shared";

export const dynamic = "force-dynamic";

export async function GET() {
  const unauthorized = await requireSession();
  if (unauthorized) return unauthorized;

  try {
    return NextResponse.json(await getMetricsSummary());
  } catch (error) {
    return bffError(error);
  }
}
