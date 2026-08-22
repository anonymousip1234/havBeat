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

/**
 * Folds any field error that has nowhere to render inline onto the top-level banner
 * message, so it's never silently lost.
 *
 * A field error only reaches the user if the form renders a `<FieldError>` for that exact
 * field name — forms with no visible input for a field (e.g. `timezone`, auto-detected into
 * a hidden input on `RegisterForm`) have nothing to show it under, so without this it just
 * disappears behind a generic "One or more fields were invalid." `handledFields` lists the
 * field names the calling form *does* render inline, so those aren't duplicated here.
 */
export function composeErrorMessage(
  baseMessage: string,
  fieldErrors: Record<string, string> | undefined,
  handledFields: readonly string[],
): string {
  if (!fieldErrors) return baseMessage;

  const unhandled = Object.entries(fieldErrors).filter(([field]) => !handledFields.includes(field));
  if (unhandled.length === 0) return baseMessage;

  const extra = unhandled.map(([field, message]) => `${field}: ${message}`).join(" ");
  return `${baseMessage} ${extra}`;
}
