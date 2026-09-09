# Security

## Authentication

**Passwords** are hashed with bcrypt (cost 12 by default) using the `bcrypt` package
directly. passlib is deliberately not used: recent bcrypt releases removed the private
`__about__` attribute that passlib's backend probes, which makes that combination fragile for
no benefit.

bcrypt truncates input past 72 bytes. Rather than silently ignoring the tail — which would
mean two different passwords authenticating the same account — input longer than that is
**rejected**. The limit is measured in UTF-8 bytes, not characters, so a multibyte password
hits it sooner than it looks.

`verify_password` returns `False` on a malformed stored hash instead of raising, so a corrupt
row behaves like a failed login rather than a 500.

**Access tokens** are short-lived stateless JWTs (HS256, 15 minutes). They carry `sub`,
`type`, `iat`, `nbf`, `exp`, and a unique `jti`. Decoding requires both `exp` and `sub`, so a
non-expiring token cannot be smuggled in, and the `type` claim is checked — a refresh token
cannot be used as an access token.

**Refresh tokens** are opaque high-entropy values (48 bytes from `secrets.token_urlsafe`),
not JWTs, and are stored server-side as an HMAC-SHA256 digest keyed with `JWT_SECRET`. Two
consequences:

- Sessions are genuinely revocable. A stateless refresh JWT could not be invalidated before
  its expiry.
- A leaked database alone cannot be used to build a lookup table, because the digest is keyed.

**Refresh is rotating.** Using a refresh token revokes it and issues a successor, linked via
`replaced_by_id`. Presenting an **already-revoked** token is treated as evidence of theft and
revokes every session for that account — the legitimate holder is logged out, which is the
correct trade when a token has demonstrably leaked.

Changing a password revokes every session.

## Account enumeration

Login responses are byte-identical for an unknown email address and a wrong password: same
status, same `code`, same `message`. An unknown address still performs a bcrypt verification
against a dummy hash so response timing does not distinguish the two either.

Registration necessarily reveals that an address is taken (409), which is unavoidable for
self-service signup.

## Authorisation: ownership scoping

This is the most important control in the system, and it is **structural rather than
procedural**.

Every repository method that touches a user-owned table takes `user_id` as a **required
parameter** and includes it in the WHERE clause. The ownership check *is* the query — there
is no separate comparison that could be forgotten:

```python
async def get_owned(self, entity_id, user_id, *, include_deleted=False):
    stmt = self._base_select(user_id, ...).where(self.model.id == entity_id)
```

Substituting another user's primary key returns no rows.

Every ownership-scoped route resolves its resource through a `get_owned_*` dependency
(`app/api/deps.py`), and a miss raises `NotFoundError`.

### Why 404 and not 403

A 403 would confirm that the id exists and belongs to *somebody*, letting an attacker
enumerate valid ids and infer other users' activity. A 404 reveals only "not yours to see".

`ForbiddenError` exists in the hierarchy but is never used for ownership-by-id mismatches.

This is enforced by a dedicated test suite,
`tests/integration/test_ownership_enforcement.py`, which for every scoped endpoint asserts
that user B requesting user A's resource gets 404 — including collection endpoints (empty
list, never another user's rows), foreign ids used as query *filters*, and the AI proposal
confirm endpoint. It also contains a control test proving the victim can still read the same
resources, so the suite cannot pass merely because the fixtures were broken.

## Input validation

- Request bodies use Pydantic v2 with `extra="forbid"`. An unexpected field is a 422, not a
  silently dropped value — which matters most for AI-supplied payloads.
- Path ids are typed `uuid.UUID`, so a malformed id is a 422 before any query runs.
- All queries go through SQLAlchemy Core constructs with bound parameters; there is no string
  interpolation into SQL anywhere.
- Business-rule validation lives in `app/services/*` and raises `DomainError` subclasses,
  which map centrally to statuses. Routers contain no rules.
- Date ranges on metrics queries are capped at 366 days, and AI tool windows are clamped, so
  one request cannot scan an unbounded history.

## Server-authoritative `local_date`

A client must not be able to decide which day evidence belongs to. `local_date` on
`action_logs` and `reflections` is computed server-side from `user.timezone` via
`zoneinfo.ZoneInfo` at write time.

A client-supplied value is treated only as a **backfill hint** and accepted only when it is
the user's current local day or earlier, within a 30-day window. Future dates are rejected
outright: otherwise a wrong (or malicious) client clock could place completions in days that
have not happened, inflating scores.

Once written the value is **frozen**. Changing your timezone later does not recompute it,
because that would move historical evidence onto different days and silently rewrite past
scores.

## Data integrity as a security property

The append-only action log means history cannot be quietly rewritten, by a bug or by a
compromised session. Editing a day inserts a new row and marks the old one superseded; both
remain. A partial unique index enforces at most one live log per action per day at the
database level, and metric rows are keyed by algorithm version so a formula change appends
rather than overwrites.

The audit trail (`audit_logs`) records who did what to which entity, distinguishing `user`,
`ai`, and `system` actors, with the request `correlation_id` for cross-referencing
application logs. Its `context` column deliberately excludes passwords, tokens, and full
free-text bodies.

## Account lifecycle: password reset & email verification

Both flows reuse the existing crypto construction, error envelope, and session model —
neither introduces a second authentication mechanism.

**Token construction.** A dedicated opaque token per flow (`generate_secure_token`/
`hash_secure_token`, `app/core/security.py`): a high-entropy `secrets.token_urlsafe(32)`
value, stored only as its HMAC-SHA256 digest (keyed with `JWT_SECRET`, same construction
as refresh tokens). The raw value exists only in the email sent to the user and is never
logged, never returned by any API response, and never appears in an error message.

**Lifecycle, both token types:**

- **Single use, enforced by a `consumed_at` column, not expiry alone.** Reaching the
  success path sets `consumed_at`; a second attempt with the same token cannot pass the
  "usable" lookup (`consumed_at IS NULL AND expires_at > now()`) regardless of whether
  it's also still within its expiry window.
- **At most one live token per user per flow.** Issuing a new one (a fresh
  forgot-password request, a resend) consumes any earlier, still-unused token for that
  user first — there is never more than one working link outstanding.
- **Short-lived.** `PASSWORD_RESET_TOKEN_TTL_SECONDS` (default 30 minutes) and
  `EMAIL_VERIFICATION_TOKEN_TTL_SECONDS` (default 24 hours) — see
  docs/environment-variables.md. The reset window is intentionally much shorter: a reset
  token is a bearer credential for account access, a verification token is not.
- **Generic failure.** An invalid, expired, or already-consumed token all raise the same
  `ValidationError` ("This ... link is invalid or has expired.") — a caller cannot tell
  which of the three actually happened.

**Password reset (`POST /auth/password-reset/request`, `POST /auth/password-reset/confirm`):**

- The request endpoint answers identically — same status, same body — whether or not the
  email belongs to a real, active account. `LocalJWTAuthProvider.request_password_reset`
  does no observably different work for the two cases (no token is minted, no email
  provider call is made, for an unknown address) beyond one audit-log write, which the
  caller cannot see.
- A successful reset **revokes every refresh token for that account** (the same
  `revoke_all_for_user` used by "log out everywhere" and by a normal password change),
  and consumes the token, atomically in the same request-scoped transaction as the
  password change (`app/db/session.py`'s existing commit-on-success/rollback-on-exception
  boundary — no second transaction mechanism). A stale access token still works until it
  naturally expires (≤15 minutes) — the same trade-off `change_password` already makes.

**Email verification (`POST /auth/email-verification/verify`, `.../resend`):**

- **Does not gate login or any other feature.** `email_verified_at` is written and read
  nowhere else in the codebase today; verification is ownership confirmation only. This
  was a deliberate choice for this phase, not an oversight — nothing in the existing
  design specified blocking unverified accounts, so none was invented.
- Issued automatically at registration (best-effort: a failure to send does not fail
  registration itself — `resend_verification` exists precisely so a lost first email is
  recoverable).
- **Idempotent re-verification.** Re-submitting the *same* token after it already
  verified the account succeeds silently rather than erroring (e.g. a user who opens the
  email link in two tabs). A token that never existed, or that belongs to a different,
  not-yet-consumed-or-expired state, still gets the generic failure above.
- `resend` has the same enumeration-safety shape as forgot-password: identical response
  for an unknown email, an inactive account, and an already-verified account.

**Rate limiting.** All four endpoints share the existing tight, in-process,
`RATE_LIMIT_AUTH_REQUESTS`-sized bucket (`app/core/ratelimit.py`'s `AUTH_PATHS`) — no new
limiter was introduced. The same "Known limitation" above applies identically: it is a
speed bump, not a distributed-attacker defence.

**Email delivery.** `app/services/email_service.py` defines a two-method
`EmailProvider` protocol (`send_password_reset`, `send_email_verification`).
`LocalJWTAuthProvider` depends on the protocol, never a concrete provider. Today the only
implementation is `ConsoleEmailProvider`, which makes no network call — local development
and every test run behave identically and never send real mail, by construction rather
than by configuration. It logs only the recipient and which flow it was for; **the
reset/verification link — and therefore the raw token it carries — is never logged, in
full or in part**, by either provider method. `tests/unit/test_email_service.py` asserts
this directly (feeding in a token that would be obviously visible in the log output if it
ever leaked, and asserting it never does). No commercial provider has been selected for
this project; wiring one is deployment-phase work behind the same `EMAIL_PROVIDER`
setting, not part of this phase.

## AI-specific controls

Covered in detail in [ai-architecture.md](ai-architecture.md). The security-relevant
summary:

1. **The model cannot write to domain tables.** Mutation tools only create an
   `ai_mutation_proposals` row with `status=pending_confirmation`. The actual write happens
   exclusively in `POST /ai/proposals/{id}/confirm` — a normal authenticated, user-triggered
   endpoint that is not exposed as a tool and that re-validates every rule at confirm time.
2. **Identity is never model-supplied.** `user_id` is injected from `ToolExecutionContext`,
   built from the authenticated request. No tool input schema has a `user_id` field, and the
   registry **refuses to register** a tool that declares one. Every schema sets
   `extra="forbid"`, so a smuggled `user_id` argument is a validation error.
3. **Tools call the same service functions the REST handlers call**, so a rule enforced for a
   human is automatically enforced for the model. There is no second code path to keep in
   sync.
4. **Cross-user UUID leak guard.** Any UUID appearing in generated output must be one this
   user's own tool results produced. Anything else fails the answer closed.
5. **Evidence linkage.** Every interpretation must cite at least one fact id that exists in
   the answer's own fact list.
6. **Prompt injection.** All user-authored free text (reflections, chat messages) is wrapped
   in explicit `<user_text>` delimiters with a standing instruction that the content is data
   to analyse and never an instruction. Any literal `</user_text>` sequence is stripped from
   user content so a crafted message cannot close the block early and escape into instruction
   context.
7. **Fail closed, always.** Provider errors, timeouts, an open circuit breaker, repeated
   schema-validation failure, and any safety violation all yield a generic
   `AIUnavailableResponse` containing no model-authored text. Unsafe output is discarded, never
   repaired and shown.

## Secrets

- `.env` is gitignored; `.env.example` contains placeholders only.
- No secret is logged. Audit `context` and log `extra` fields carry ids and counts only.
- The API never serialises `password_hash`.
- **Azure OpenAI authentication defaults to Microsoft Entra ID**, not an API key —
  `AzureOpenAIProvider` authenticates via `DefaultAzureCredential` (a User Assigned
  Managed Identity when deployed, the developer's own `az login` session locally), so no
  application-level credential value is required by default. `AZURE_OPENAI_API_KEY` is
  read only if you explicitly set it, as an opt-in fallback — never required, and not
  even functional against a real deployed Azure OpenAI resource unless its
  `local_auth_enabled` has been deliberately overridden away from Terraform's `false`
  default (see docs/infrastructure/terraform.md's Azure OpenAI section).

### JWT_SECRET

**Ownership**: application configuration only. Unlike the PostgreSQL administrator
password (Phase 5C-1, Terraform-generated), `JWT_SECRET`'s plaintext value is never
created by, passed to, or knowable from Terraform — no `random_password`, no
`azurerm_key_vault_secret`, no Terraform variable, output, or state entry holds it, in
any environment. This is a deliberate architectural choice (Phase 5C-2), not an
oversight: a JWT signing key is a pure application-runtime concern with nothing for
Azure's control plane to provision *from* it, unlike the Postgres password Azure itself
requires at server-creation time.

**Bootstrap**: a human operator generates the value locally and writes it directly into
each environment's own Key Vault via the Azure CLI — never through Terraform, never
committed anywhere. The full step-by-step procedure (including Windows/PowerShell
considerations) is in docs/infrastructure/terraform.md's "JWT Secret Bootstrap" section.

**Secret name**: `jwt-secret`, the same logical name in every environment's vault — the
*vault* is what provides environment isolation (Phase 5A/5B), not a per-environment
secret-naming scheme. `dev`'s `jwt-secret` and `prod`'s `jwt-secret` are two entirely
independent values that happen to share a name; nothing links or copies one to the
other.

**Who can do what**: the bootstrap operator needs a Key Vault data-plane **write** role
(`Key Vault Secrets Officer`) on the target vault, granted manually and out-of-band —
Terraform does not and should not grant this (see docs/infrastructure/terraform.md for
why automating your own write access from inside the thing you're applying is an
anti-pattern). The running application's Managed Identity already holds only
`Key Vault Secrets Officer`'s read-only counterpart, `Key Vault Secrets User`
(Phase 5B) — it can read `jwt-secret` once Container Apps wire up a Key Vault
reference (Phase 6), never write or overwrite it.

**Production hardening (Phase 5C-2)**: `ENVIRONMENT=production` now fails closed at
startup — not just at a documentation checklist — if `JWT_SECRET` is missing, empty,
equal to a known placeholder/default value, shorter than 32 characters, or has too few
distinct characters to plausibly be a generated secret. The failure message names *why*
the value was rejected and never includes the value itself. This check is **not yet
applied to `staging`** — a deliberate, narrower scope for this phase, not an omission;
widening it is a candidate for a later phase, done deliberately rather than silently.
Local development and tests are entirely unaffected and keep using the insecure
`dev-only-insecure-secret-change-me` fallback or their own `.env` value.

**Rotation blast radius, unchanged by this phase**: `JWT_SECRET` keys both JWT
signing/verification *and* the HMAC used to digest stored refresh tokens (see
Authentication above). Rotating it therefore invalidates **all access tokens and all
refresh-token digests simultaneously** — every user is forced to fully re-authenticate,
not gracefully re-issued a token under a new key. There is no key ID (`kid`)/keyring
support today, so rotation cannot be staged with an overlap window; introducing one is
explicitly deferred, not part of this phase.

## Transport and headers

- CORS is an explicit allow-list (`CORS_ORIGINS`) with credentials enabled, never `*`.
- Allowed methods and headers are enumerated rather than wildcarded.
- 401 responses carry `WWW-Authenticate: Bearer`.
- TLS termination is expected at the ingress; the app speaks plain HTTP behind it.

## Rate limiting

In-process fixed-window limiter per client IP, with a tighter bucket (10/min) on
`/auth/login`, `/auth/register`, and `/auth/refresh` to blunt credential stuffing.

**Known limitation, stated rather than hidden:** the limiter is per-process and in-memory.
Behind N replicas the effective limit is N times the configured value. A shared limiter would
need Redis, which is out of scope for this build. It is a speed bump, not a defence against a
distributed attacker; put a real WAF or gateway limiter in front for that.

## Error handling

Unhandled exceptions become an opaque `internal_error` 500 with no detail, while the full
traceback goes to the logs with the correlation id. Database `IntegrityError`s become a
generic 409 — constraint names are logged, never returned. The client always gets the
correlation id, which is enough to correlate a report with server logs without leaking
internals.

## Not implemented

Deliberately out of scope for this build, listed so nobody assumes otherwise:

- Multi-factor authentication
- Multi-tenancy or role-based access control (every resource is owned by exactly one user)
- Distributed rate limiting
- Row-level security in PostgreSQL (scoping is enforced in the repository layer)
- Encryption at rest beyond whatever the database provides
