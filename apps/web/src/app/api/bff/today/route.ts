import { NextResponse } from "next/server";

import { getCurrentUser } from "@/lib/api/auth";
import { getToday } from "@/lib/api/goals";
import { todayInTimezone } from "@/lib/utils/dates";

import { bffError, requireSession } from "../_shared";

export const dynamic = "force-dynamic";

/** Today's eligible actions, resolved in the *user's own* timezone as stored by the API. */
export async function GET() {
  const unauthorized = await requireSession();
  if (unauthorized) return unauthorized;

  try {
    const user = await getCurrentUser();
    const localDate = todayInTimezone(user.timezone);
    return NextResponse.json(await getToday(localDate));
  } catch (error) {
    return bffError(error);
  }
}
