import { loginUser } from "@/lib/api/auth";

import { authSuccess, badRequest, errorResponse, readJson } from "../_shared";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const body = await readJson<{ email?: string; password?: string }>(request);
  if (!body?.email || !body?.password) return badRequest();

  try {
    const auth = await loginUser({ email: body.email, password: body.password });
    return authSuccess(auth);
  } catch (error) {
    // The API answers an unknown address and a wrong password identically, on purpose.
    // We pass that response through unchanged rather than adding a distinguishing hint.
    return errorResponse(error);
  }
}
