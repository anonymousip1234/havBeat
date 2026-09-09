# Environment variables

All settings are defined in `apps/api/app/core/config.py` as a Pydantic `BaseSettings`
model, loaded from the process environment and, for local development, from
`apps/api/.env`. Names are case-insensitive; unknown variables are ignored.

`apps/api/.env.example` is the template. It contains **placeholders only** — no real
secret is ever committed.

## General

| Variable | Type | Default | Notes |
| --- | --- | --- | --- |
| `ENVIRONMENT` | str | `local` | Free-form label: `local`, `ci`, `staging`, `production`. |
| `DEBUG` | bool | `false` | Does not affect error responses; unhandled errors are always opaque 500s. |
| `PROJECT_NAME` | str | `havBeat API` | Shown in the OpenAPI document. |
| `API_V1_PREFIX` | str | `/api/v1` | Mount point for all v1 routes. |

## Database

| Variable | Type | Default | Notes |
| --- | --- | --- | --- |
| `DATABASE_URL` | str | `postgresql+asyncpg://havbeat:havbeat@127.0.0.1:5432/havbeat` | **Must** start with `postgresql+asyncpg://`; validated at startup. |
| `DB_POOL_SIZE` | int | `5` | SQLAlchemy pool size. |
| `DB_MAX_OVERFLOW` | int | `10` | Extra connections above the pool size. |
| `DB_ECHO` | bool | `false` | Logs every SQL statement. Very noisy. |

The asyncpg requirement is enforced rather than coerced: a sync driver would silently
block the event loop under load.

## Authentication

| Variable | Type | Default | Notes |
| --- | --- | --- | --- |
| `JWT_SECRET` | str | dev placeholder | **Set this in every real deployment.** Also keys the HMAC used to digest refresh tokens, so rotating it invalidates all sessions. **Enforced, not just documented, as of Phase 5C-2**: when `ENVIRONMENT=production`, startup fails closed if this is missing, empty, a known placeholder/default, shorter than 32 characters, or low-entropy — see `app/core/config.py`'s `_validate_jwt_secret_for_production` and docs/security.md's "Secrets" section. Not yet enforced for `staging`. |
| `JWT_ALGORITHM` | str | `HS256` | |
| `JWT_ACCESS_TTL` | int (s) | `900` | Access-token lifetime (15 minutes). |
| `JWT_REFRESH_TTL` | int (s) | `2592000` | Refresh-token lifetime (30 days). |
| `BCRYPT_ROUNDS` | int | `12` | Password hashing cost. Lower only in tests, never in production. |

Generate a secret with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

## Account lifecycle (password reset / email verification)

| Variable | Type | Default | Notes |
| --- | --- | --- | --- |
| `PASSWORD_RESET_TOKEN_TTL_SECONDS` | int (s) | `1800` | 30 minutes. Deliberately short — a reset link is a bearer credential for account access until used or expired. |
| `EMAIL_VERIFICATION_TOKEN_TTL_SECONDS` | int (s) | `86400` | 24 hours. Lower stakes than a reset link (proves mailbox ownership only), so a longer window is fine — matches the existing `AI_PROPOSAL_TTL_SECONDS` precedent. |
| `FRONTEND_BASE_URL` | str | `http://localhost:3000` | Where the web app lives, for building the links these two flows email out (e.g. `{FRONTEND_BASE_URL}/reset-password?token=...`). Independent of, but should match, the web app's own `NEXT_PUBLIC_APP_URL`. |
| `EMAIL_PROVIDER` | `console` | `console` | Only one provider exists today. `console` never makes a network call — it logs that an email would be sent, with the recipient and which flow it was for. The reset/verification **link — and the raw token it carries — is never logged**, in full or in part. No commercial provider (SendGrid/SES/Postmark/...) has been selected for this project; wiring one is later, deployment-phase work behind this same setting — see `app/services/email_service.py`. |

Both token types share the crypto construction already used for refresh tokens
(high-entropy opaque value, stored only as an HMAC-SHA256 digest keyed with `JWT_SECRET`)
— see `docs/security.md`'s "Account lifecycle" section for the full lifecycle.

## CORS

| Variable | Type | Default | Notes |
| --- | --- | --- | --- |
| `CORS_ORIGINS` | list[str] | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated **or** a JSON array. |

Credentials are allowed, so this must be an explicit list of origins — never `*`.

## Rate limiting

In-process and per client IP. Deliberately not backed by Redis (out of scope), which means
the effective limit multiplies by the number of replicas behind a load balancer.

| Variable | Type | Default | Notes |
| --- | --- | --- | --- |
| `RATE_LIMIT_ENABLED` | bool | `true` | Set `false` in tests. |
| `RATE_LIMIT_REQUESTS` | int | `100` | General bucket size. |
| `RATE_LIMIT_WINDOW_SECONDS` | int | `60` | General window. |
| `RATE_LIMIT_AUTH_REQUESTS` | int | `10` | Tighter bucket for `/auth/login`, `/auth/register`, `/auth/refresh`, and the four account-lifecycle endpoints (`/auth/password-reset/*`, `/auth/email-verification/*`). |
| `RATE_LIMIT_AUTH_WINDOW_SECONDS` | int | `60` | Auth window. |

`/health`, `/docs`, `/redoc`, and `/openapi.json` are exempt.

## AI

| Variable | Type | Default | Notes |
| --- | --- | --- | --- |
| `AI_PROVIDER` | `mock` \| `azure_openai` | **`mock`** | The mock provider is deterministic and makes zero network calls. |
| `AI_REQUEST_TIMEOUT_SECONDS` | float | `30.0` | Deadline for a whole orchestrator run, including all tool calls. |
| `AI_MAX_TOOL_ITERATIONS` | int | `6` | Upper bound on tool-calling rounds per request. |
| `AI_CIRCUIT_BREAKER_THRESHOLD` | int | `5` | Consecutive provider failures before the breaker opens. |
| `AI_CIRCUIT_BREAKER_COOLDOWN_SECONDS` | float | `60.0` | How long it stays open. |
| `AI_PROPOSAL_TTL_SECONDS` | int | `86400` | How long a pending AI proposal remains confirmable. |

### Azure OpenAI (only when `AI_PROVIDER=azure_openai`)

**Authentication defaults to Microsoft Entra ID** (a User Assigned Managed Identity when
deployed, the developer's own `az login` session locally) via `DefaultAzureCredential` —
no application-level credential value is required for this by default. `AZURE_OPENAI_API_KEY`
is an explicit, optional fallback only, never read unless you set it yourself; the Azure
OpenAI resource itself has API-key auth disabled by Terraform default in every environment
(`local_auth_enabled = false`), so a key alone won't authenticate against a real deployed
resource unless that's been deliberately overridden.

| Variable | Type | Default | Notes |
| --- | --- | --- | --- |
| `AZURE_OPENAI_ENDPOINT` | str \| null | `null` | e.g. `https://my-resource.openai.azure.com`. **Required** when Azure is selected. |
| `AZURE_OPENAI_DEPLOYMENT` | str \| null | `null` | Deployment name, used as the model id. **Required** when Azure is selected. |
| `AZURE_OPENAI_API_VERSION` | str | `2024-06-01` | |
| `AZURE_CLIENT_ID` | str \| null | `null` | Client ID of the User Assigned Managed Identity to authenticate as. Not a secret — an identity's public application ID. Set by the deployed Container App (from the identity Terraform already created); leave unset locally. |
| `AZURE_OPENAI_API_KEY` | str \| null | `null` | **Secret if set.** Optional fallback only — see above. Never commit a real value. |

`AZURE_OPENAI_ENDPOINT`/`AZURE_OPENAI_DEPLOYMENT` are validated **only** when Azure is
actually selected. Selecting it without both raises a startup error naming the missing
ones:

```
AI_PROVIDER=azure_openai requires: AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_DEPLOYMENT. Use
AI_PROVIDER=mock for local development and tests.
```

While `AI_PROVIDER=mock`, neither the `openai` nor `azure-identity` SDK is ever imported
and none of these values are read. That is what lets the app, its tests, and CI run with
no model credentials — Entra ID or key — at all.
The SDK itself is an optional extra (`pip install -e ".[azure]"`).

## Logging

| Variable | Type | Default | Notes |
| --- | --- | --- | --- |
| `LOG_LEVEL` | str | `INFO` | One of `CRITICAL`, `ERROR`, `WARNING`, `INFO`, `DEBUG`. Validated. |
| `LOG_FORMAT` | `json` \| `console` | `console` | Use `json` in deployed environments. |

Every log line carries the request's `correlation_id`, which is also returned in the
`X-Request-ID` header and in every error body.

## Test-only variables

Read by `tests/conftest.py`, not by the application.

| Variable | Notes |
| --- | --- |
| `TEST_DATABASE_URL` | If set, the suite uses this database directly instead of starting a testcontainer. Required when no Docker daemon is available. |

The test suite also pins `AI_PROVIDER=mock` and `RATE_LIMIT_ENABLED=false` itself, so a
stray value in your shell cannot make tests reach a real model.

## Deployment checklist

- [ ] `JWT_SECRET` is a fresh high-entropy value from a secret manager. (`ENVIRONMENT=production` now refuses to start otherwise — see above — but generate a real one anyway rather than relying on the check to merely reject a bad one.)
- [ ] `DATABASE_URL` points at managed PostgreSQL with TLS.
- [ ] `CORS_ORIGINS` lists only your real frontend origins.
- [ ] `LOG_FORMAT=json`, `DB_ECHO=false`, `DEBUG=false`.
- [ ] `ENVIRONMENT=production`.
- [ ] `AI_PROVIDER` left as `mock` unless Azure credentials are genuinely configured.
- [ ] `alembic upgrade head` runs as part of deployment.
