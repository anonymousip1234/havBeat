import { registerUser, type RegisterInput } from "@/lib/api/auth";

import { authSuccess, badRequest, errorResponse, readJson } from "../_shared";

export const dynamic = "force-dynamic";

/** Registers against FastAPI server-side, then hands the browser cookies only. */
export async function POST(request: Request) {
  const body = await readJson<RegisterInput>(request);
  if (!body?.email || !body?.password) return badRequest();

  try {
    const auth = await registerUser({
      email: body.email,
      password: body.password,
      display_name: body.display_name?.trim() ? body.display_name.trim() : null,
      timezone: body.timezone || "UTC",
    });
    return authSuccess(auth);
  } catch (error) {
    return errorResponse(error);
  }
}
