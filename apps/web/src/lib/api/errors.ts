/**
 * One error type for both API surfaces this app talks to: FastAPI directly (server-side
 * `@/lib/api/*` calls) and our own BFF routes (browser-side `@/lib/api/browser` calls). Both
 * emit the same `{error:{code,message,correlation_id,details}}` envelope — see
 * `app/core/exceptions.py` — so one class works everywhere and nothing has to guess which
 * side of the fence an error came from.
 */

export interface ApiErrorInit {
  status: number;
  code: string;
  message: string;
  correlationId?: string | null;
  details?: unknown;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly correlationId: string | null;
  readonly details: unknown;

  constructor(init: ApiErrorInit) {
    super(init.message);
    this.name = "ApiError";
    this.status = init.status;
    this.code = init.code;
    this.correlationId = init.correlationId ?? null;
    this.details = init.details ?? null;
  }

  get isUnauthorized(): boolean {
    return this.status === 401;
  }

  /** The assistant failed closed (`app/core/exceptions.py::AIUnavailableError`, 503). */
  get isAiUnavailable(): boolean {
    return this.code === "ai_unavailable";
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}
