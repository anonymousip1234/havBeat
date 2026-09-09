# API reference

Base path: `/api/v1`. Interactive docs at `/docs` (Swagger) and `/redoc`.

## Conventions

**Auth.** Every endpoint except `/health`, `/auth/register`, `/auth/login`,
`/auth/refresh`, `/auth/password-reset/request`, `/auth/password-reset/confirm`,
`/auth/email-verification/verify`, and `/auth/email-verification/resend` requires
`Authorization: Bearer <access_token>`.

**Error envelope.** Every failure returns the same shape:

```json
{
  "error": {
    "code": "not_found",
    "message": "Goal not found.",
    "correlation_id": "6818a625a3e74291b509d4a4b5e32ca2",
    "details": null
  }
}
```

| `code` | Status | Meaning |
| --- | --- | --- |
| `validation_error` | 422 | Schema or business-rule violation. `details.fields` lists per-field errors for schema failures. |
| `unauthorized` | 401 | Missing, malformed, or expired credentials. |
| `forbidden` | 403 | Authenticated but not permitted. **Not** used for ownership mismatches. |
| `not_found` | 404 | Does not exist **or does not belong to you**. |
| `conflict` | 409 | Conflicts with current state (duplicate title, already-confirmed proposal). |
| `rate_limited` | 429 | Too many requests. `Retry-After` header is set. |
| `ai_unavailable` | 503 | The assistant failed closed. Your data is unchanged. |
| `internal_error` | 500 | Unexpected. Deliberately opaque. |

**Ownership is 404, never 403.** Requesting a resource that belongs to another account
returns 404, because a 403 would confirm that the id exists and belongs to somebody.

**Correlation id.** Every response carries `X-Request-ID`. Send your own to trace a
multi-request operation; otherwise one is generated.

**Pagination.** Collection endpoints accept `?limit=` (1–200, default 50) and `?offset=`,
and return:

```json
{
  "items": [ ... ],
  "meta": { "total": 42, "limit": 50, "offset": 0, "has_more": false }
}
```

**Unknown request fields are rejected** with 422 rather than ignored, so a client typo
surfaces immediately.

**Decimals are strings** in JSON (`"1.0000"`, `"2.50"`) to avoid float rounding.

---

## Meta

### `GET /health`

Liveness. Does not touch the database, so it stays fast and dependency-free.

```json
{ "status": "ok", "environment": "local" }
```

---

## Auth — `/auth`

### `POST /auth/register` → 201

```json
{
  "email": "[REDACTED_EMAIL_ADDRESS_7]",
  "password": "CorrectHorse1!",
  "display_name": "You",
  "timezone": "Europe/Berlin"
}
```

`timezone` must be a resolvable IANA name; it becomes the authority for computing
`local_date` on all later writes. Passwords are 8–128 characters, at most 72 UTF-8 bytes
(a bcrypt limit, enforced rather than silently truncated), and must contain either mixed
case or a digit.

Returns `{ "user": {...}, "tokens": { "access_token", "refresh_token", "token_type",
"expires_in" } }`. 409 if the email is taken (compared case-insensitively).

### `POST /auth/login`

`{ "email", "password" }` → the same `AuthResponse`.

Responses for an unknown address and a wrong password are byte-identical, and an unknown
address still performs a bcrypt verification against a dummy hash so timing does not reveal
whether an account exists.

### `POST /auth/refresh`

`{ "refresh_token" }` → a new pair.

**Rotating**: the presented token is revoked. Presenting an already-revoked token is treated
as possible theft and revokes **every** session for that account.

### `POST /auth/logout`

`{ "refresh_token": "...", "all_sessions": false }` → `{ "message": "Revoked 1 session(s)." }`

Omit `refresh_token` or set `all_sessions: true` to sign out everywhere. Idempotent. A token
belonging to another user is ignored, not revoked.

### `GET /auth/me`

The authenticated user.

### `POST /auth/password-reset/request`

`{ "email" }` → `{ "message": "If an account exists for that email, you'll receive a
password reset link shortly." }`

Always 200, with **identical wording whether or not the address is registered** — this
is what prevents email enumeration via this endpoint. If the address exists and is
active, a single-use link is emailed; it expires in 30 minutes by default
(`PASSWORD_RESET_TOKEN_TTL_SECONDS`) and any earlier, still-unused reset link for that
account stops working the moment a new one is issued.

### `POST /auth/password-reset/confirm`

`{ "token", "new_password" }` → `{ "message": "Your password has been changed. Please
sign in again." }`

Revokes **every** existing session (every refresh token) for the account — sign in again
to get a fresh token pair. 422 for a token that never existed, has expired, or was
already used; the three are deliberately indistinguishable in the response.

### `POST /auth/email-verification/verify`

`{ "token" }` → `{ "message": "Your email address has been verified." }`

Confirms the caller controls the mailbox on file. **Does not gate login or any other
feature** — this is ownership confirmation only. Re-submitting the same token after it
already verified the account succeeds again rather than erroring. 422 for a token that
never existed or has expired.

### `POST /auth/email-verification/resend`

`{ "email" }` → `{ "message": "If an account exists for that email and needs verifying,
you'll receive a link shortly." }`

Same enumeration-safety shape as the password-reset request: identical response for an
unknown address, an inactive account, and an already-verified account. Issuing a new
token invalidates any earlier, still-unused verification link.

---

## Users — `/users`

### `GET /users/me`, `PATCH /users/me`

`PATCH` accepts `display_name` and/or `timezone`.

Changing the timezone affects **future** writes only. Existing `local_date` values are
frozen: recomputing them would move historical evidence onto different days and silently
change past scores.

### `POST /users/me/change-password`

`{ "current_password", "new_password" }`. Revokes every session, including the current one.
401 if the current password is wrong; 422 if the new one matches the old.

---

## Goals — `/goals`

### `POST /goals` → 201

```json
{ "title": "Read every day", "description": "...", "start_date": "2026-08-10",
  "target_date": null, "status": "active" }
```

409 on a duplicate title (case-insensitive, per user). Maximum 100 goals per user.

### `GET /goals`

Paginated, newest first. `?status=active|paused|achieved|archived`. Items include
`action_count`, `latest_daily_score`, and `latest_score_date`.

### `GET /goals/{goal_id}`, `PATCH /goals/{goal_id}`, `DELETE /goals/{goal_id}`

`PATCH` accepts `title`, `description`, `target_date`, `status`. **`start_date` is
immutable** — changing it would retroactively alter which days its actions were eligible on,
rewriting stored scores.

`DELETE` soft-deletes the goal and cascades the soft delete to its actions, returning 204.
Historical metric rows are retained.

### `POST /goals/{goal_id}/actions` → 201, `GET /goals/{goal_id}/actions`

```json
{ "title": "Read 20 pages", "start_date": "2026-08-10", "weight": "2.00",
  "target_quantity": "20.000", "unit": "pages", "cadence": "daily", "end_date": null }
```

- `cadence` is `daily` only.
- `weight` must be `> 0`; only ratios between an action's siblings matter.
- Omit `target_quantity` for a binary done/not-done action. `unit` is only valid alongside it.
- An action cannot start before its goal's `start_date`.
- Maximum 50 actions per goal.

---

## Actions — `/actions`

### `GET /actions`

Paginated. `?goal_id=` filters.

### `GET /actions/{action_id}`, `PATCH /actions/{action_id}`, `DELETE /actions/{action_id}`

`PATCH` accepts `title`, `description`, `weight`, `target_quantity`, `unit`, `end_date`,
`is_active`.

- **`start_date` is immutable**, for the same reason as a goal's.
- A `weight` change is **not retroactive**: already-computed metric rows keep the score they
  were computed with; only future recomputations use the new weight.
- `is_active: false` pauses the action, ending eligibility from today onward rather than
  retroactively. `true` resumes it.

`DELETE` soft-deletes and returns 204. Existing logs are kept as evidence.

---

## Action logs — `/action-logs`

### `POST /action-logs` → 201

**Requires an `Idempotency-Key` header** (any unique value per logical write, ≤128 chars).
Repeating a request with the same key returns the original result without writing anything,
so a client retry after a dropped connection cannot double-log a day.

```json
{ "action_id": "...", "status": "completed", "quantity": null,
  "note": "Finished a chapter", "local_date": null }
```

- `status` is `completed`, `partial`, or `skipped`.
- `partial` requires `quantity` and a quantified action; `partial` on a binary action is 422.
- `local_date` is **optional and advisory**. The server computes the authoritative value from
  your `timezone`; a supplied value is accepted only if it is today or earlier in your own
  timezone, within a 30-day backfill window. Future dates are 422.

**This endpoint is also how you correct a day.** If a live log already exists for that action
and date, a new row is inserted and the previous one is marked superseded — logs are never
edited in place.

Response:

```json
{
  "log": { "id", "local_date", "status", "quantity", "completion_ratio", "superseded_by_id", ... },
  "daily_score": "0.2500",
  "scoring_algorithm_version": "v1",
  "superseded_log_id": "..."
}
```

`daily_score` is already present because the affected daily and weekly metrics are
recomputed **in the same transaction** as the write. It is `null` when the goal had zero
eligible actions that day, in which case no metric row exists either.

### `GET /action-logs`

Paginated, most recent local date first. Filters: `action_id`, `goal_id`, `start_date`,
`end_date`, `include_superseded` (default `false`).

By default only **live** rows are returned. Pass `include_superseded=true` for the full
correction history.

### `GET /action-logs/{log_id}`

---

## Reflections — `/reflections`

### `POST /reflections` → 201

`{ "content": "...", "goal_id": null, "mood": 4, "local_date": null }`

`mood` is 1–5. `local_date` follows the same server-computed rule as action logs.

### `GET /reflections`

Paginated. Filters: `goal_id`, `start_date`, `end_date`.

### `GET`, `PATCH`, `DELETE /reflections/{reflection_id}`

`PATCH` accepts `content` and `mood`. Unlike action logs, reflections **are** mutable —
nothing is scored from them, so there is no evidence trail to preserve. `local_date` and
`goal_id` stay frozen.

---

## Metrics

### `GET /goals/{goal_id}/metrics/daily`

`?start_date=` (default 30 days ago) `&end_date=` (default today) `&version=`.

```json
[{
  "goal_id": "...", "metric_date": "2026-08-17", "score": "1.0000",
  "eligible_action_count": 1, "completed_action_count": 1, "logged_action_count": 1,
  "scoring_algorithm_version": "v1", "computed_at": "..."
}]
```

**Days on which the goal had no eligible action have no row at all.** Absence means "not
applicable", which is deliberately different from a score of 0.

### `GET /goals/{goal_id}/metrics/weekly`

Monday-anchored ISO weeks. A week's score is the mean of its *defined* daily scores;
undefined days are excluded rather than counted as zero, so a week during which the goal had
not started yet does not drag the average down.

### `GET /metrics/summary`

`?start_date=&end_date=&version=`

Per-goal `average_score`, `days_with_data`, `perfect_days`, and `current_streak`, plus an
`overall_average_score`. A goal with no data in the window reports `average_score: null`
rather than 0.

### `GET /metrics/versions`

Every registered scoring version. Pass an older `?version=` to any metrics endpoint to read
historical rows exactly as they were computed — old rows are never rewritten when the formula
changes.

Date ranges are capped at 366 days.

---

## Insights — `/insights`

Deterministic, rule-based observations computed from stored metrics. **Not model output** —
each carries structured `evidence` naming the numbers that justified it.

### `GET /insights`

Paginated. Filters: `goal_id`, `status`.

### `POST /insights/generate`

`?goal_id=<uuid>&days=30` (7–180). Re-evaluates every rule for one goal.

Idempotent per `(goal, kind, period)`: re-running refreshes existing rows rather than
accumulating duplicates, and an acknowledged insight is only reset to `new` if what it says
actually changed.

### `PATCH /insights/{insight_id}`

`{ "status": "acknowledged" }` — status is the only mutable field.

---

## AI — `/ai`

The assistant reads your data through tools scoped to you, and **cannot modify anything
directly**.

### `POST /ai/conversations` → 201, `GET /ai/conversations`, `GET /ai/conversations/{id}`

### `GET /ai/conversations/{id}/messages`

Paginated, oldest first.

### `POST /ai/conversations/{id}/messages` → 201

`{ "content": "What patterns do you see in my habits?" }`

```json
{
  "message": {
    "role": "assistant",
    "content": "Based on your recorded data: ...",
    "structured_output": {
      "answer": "...",
      "facts": [{ "id": "f1", "statement": "...", "source": "get_behavior_patterns" }],
      "interpretations": [{ "statement": "...", "fact_ids": ["f1"], "confidence": "medium" }],
      "suggestions": [{ "statement": "...", "rationale": "..." }]
    }
  },
  "tool_calls": [{ "tool_name": "get_behavior_patterns", "ok": true }],
  "proposals": []
}
```

Every entry in `interpretations` cites at least one id from `facts`; output that fails that
check is discarded rather than shown.

If the turn produced changes, they appear in `proposals` with
`status: "pending_confirmation"`. **Nothing has been written to your goals or actions at that
point.**

Returns 503 (`ai_unavailable`) if the assistant could not produce a safe, valid answer. A
failed turn never modifies your data.

### `GET /ai/proposals`, `GET /ai/proposals/{id}`

Filters: `status`, `conversation_id`.

### `POST /ai/proposals/{id}/confirm`

**This is where an AI-suggested change becomes real.** Only you can call it — the model has
no way to. Every business rule is re-validated here against current state, because the world
may have changed since the proposal was recorded (the goal may have been deleted, a title may
now collide, a limit may now be exceeded). The write goes through exactly the same service
function a direct REST call would use.

```json
{
  "proposal": { "status": "confirmed", "result_entity_id": "...", ... },
  "entity_type": "action",
  "entity_id": "...",
  "entity": { "title": "Evening walk", ... }
}
```

409 if already confirmed or rejected, or if the proposal has expired (24h default).

### `POST /ai/proposals/{id}/reject`

Declines a pending proposal. Nothing is written.

---

## Rate limits

In-process, per client IP. 100 requests/minute generally; 10/minute on `/auth/login`,
`/auth/register`, `/auth/refresh`, `/auth/password-reset/request`,
`/auth/password-reset/confirm`, `/auth/email-verification/verify`, and
`/auth/email-verification/resend`. Responses carry `X-RateLimit-Limit` and
`X-RateLimit-Remaining`; a 429 carries `Retry-After`.
