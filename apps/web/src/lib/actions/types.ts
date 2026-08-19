/** Shared `useActionState` shape for every form backed by a Server Action in this app. */
export interface FormState {
  status: "idle" | "success" | "error";
  message?: string;
  correlationId?: string | null;
  fieldErrors?: Record<string, string>;
}

export const idleFormState: FormState = { status: "idle" };

interface FieldErrorDetail {
  field: string;
  message: string;
}

/**
 * Turns the API's `{details: {fields: [{field, message}]}}` validation shape (see
 * `request_validation_handler` in `app/core/exceptions.py`) into the per-field map the forms
 * key their `<FieldError>`s off of.
 */
export function fieldErrorsFromDetails(details: unknown): Record<string, string> | undefined {
  if (!details || typeof details !== "object" || !("fields" in details)) return undefined;

  const fields = (details as { fields?: unknown }).fields;
  if (!Array.isArray(fields) || fields.length === 0) return undefined;

  const out: Record<string, string> = {};
  for (const entry of fields as FieldErrorDetail[]) {
    if (entry && typeof entry.field === "string" && typeof entry.message === "string") {
      out[entry.field] = entry.message;
    }
  }
  return Object.keys(out).length > 0 ? out : undefined;
}
