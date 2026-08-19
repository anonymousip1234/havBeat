# CLAUDE.md — havBeat

Guidance for AI coding agents and humans working in this repository.

## What this is

havBeat is a personal behavior-intelligence platform. The backend lives in
`apps/api` (FastAPI + SQLAlchemy 2.0 async + Alembic + PostgreSQL). The web
client lives in `apps/web` (Next.js 15 + React 19, TypeScript) — it talks to
the backend only from server-side code (route handlers/server components),
never exposing `API_BASE_URL` or backend credentials to the browser.

## Repository structure

```
apps/api/
  pyproject.toml            single source of dependency truth ([project] table)
  alembic.ini               migration config; reads DATABASE_URL from app settings
  Dockerfile
  .env.example              placeholders only — never real secrets
  app/
    main.py                 app factory, CORS, request-ID middleware, exception handlers
    core/                   config, security (bcrypt + JWT), logging, exceptions, pagination
    db/                     declarative Base + naming convention, async engine/session
    models/                 SQLAlchemy ORM models (one module per table)
    schemas/                Pydantic v2 request/response DTOs (one module per resource)
    repositories/           pure data access; ScopedRepository enforces user_id in WHERE
    services/               all business rules live here
    ai/                     LLM provider abstraction, tools, orchestrator, safety, prompts
    api/
      deps.py               get_current_user, get_db, get_owned_goal, get_owned_action
      v1/                   routers mounted under /api/v1
  alembic/versions/         migrations
  tests/unit/               no database required
  tests/integration/        real Postgres required
apps/web/
  package.json               scripts: dev, build, start, lint, typecheck, test, e2e
  Dockerfile                 multi-stage Next.js standalone build (node:22-alpine)
  .env.example                NEXT_PUBLIC_APP_URL, API_BASE_URL (server-only),
                               AUTH_COOKIE_DOMAIN, AI_REQUEST_TIMEOUT_MS
  src/
    app/                     (app)/ (auth)/ (marketing)/ route groups; api/ has
                             BFF route handlers under api/bff/* and api/auth/*
    components/              dashboard, goals, auth feature components
    hooks/
    middleware.ts
  tests/                     component tests (Vitest + Testing Library)
  e2e/                       Playwright specs, e.g. ai-degradation.spec.ts, journey.spec.ts
infra/docker-compose.yml    postgres:16 + api + web
docs/                       database, api, security, testing, environment-variables,
                            local-development, ai-architecture
```

## Key commands

Run everything below from `apps/api` with the virtualenv active.

```bash
# install (dev extras include pytest, ruff, mypy, testcontainers)
pip install -e ".[dev]"

# dev server
uvicorn app.main:create_app --factory --reload

# migrations
alembic upgrade head
alembic downgrade -1
alembic revision --autogenerate -m "description"

# tests
pytest                             # everything
pytest tests/unit                  # no DB needed
pytest tests/integration           # needs Postgres (see below)
pytest -m "not integration"

# lint + typecheck
ruff check .
ruff format --check .
mypy app
```

### Database for integration tests

`tests/conftest.py` resolves a database in this order:

1. `TEST_DATABASE_URL` if set — used directly. Preferred; works without Docker.
2. Otherwise a `postgres:16` **testcontainer** is started (requires a Docker daemon).

```bash
export TEST_DATABASE_URL=postgresql+asyncpg://postgres:pw@127.0.0.1:5432/havbeat_test
```

Each test runs inside a transaction wrapped in a savepoint and is rolled back
afterwards, so tests never see each other's rows.

## Key commands (apps/web)

Run everything below from `apps/web`.

```bash
npm ci

npm run dev                        # Next.js dev server on :3000
npm run build && npm run start     # production build / serve

npm run lint                       # next lint
npm run typecheck                  # tsc --noEmit
npm run test                       # vitest run (component tests)
npm run e2e                        # playwright test
```

`apps/web` calls the backend only from server-side code (route handlers,
server components, server actions) via the server-only `API_BASE_URL` env
var — it is never sent to the browser. `NEXT_PUBLIC_APP_URL` is the only
`NEXT_PUBLIC_*` value. CI (`web-ci.yml`) runs lint/typecheck, tests, a
Next.js build, and a Docker build-only gate — no backend credentials
required, matching the API's `AI_PROVIDER=mock` posture.

## Layering rules (enforced by convention and by tests)

Dependencies point **downward only**:

```
api/v1/*  ->  services/*  ->  repositories/*  ->  models/*
ai/*      ->  services/*
```

1. **`app/services/*` and everything outside `app/ai/` must never import from
   `app/ai/*`.** The AI layer is a consumer of the domain, never a dependency of it.
   `tests/unit/test_layering.py` asserts this statically.
2. **`app/ai/tools/*` call the same `app/services/*` functions the REST handlers
   call.** There is exactly one validated code path per operation regardless of
   whether the caller is a human over REST or the model over tools.
3. **Repositories contain no business rules** — only queries. Every repository
   method touching a user-owned table takes `user_id` as a *required* parameter and
   includes it in the WHERE clause. This is the sole mechanism preventing cross-user
   access by ID substitution.
4. **Routers contain no business rules** — they validate input, call a service, and
   shape the response.
5. **Ownership-scoped routes use a `get_owned_*` dependency.** A resource that does
   not belong to the caller returns **404, never 403** — we do not confirm the
   existence of other users' IDs.

## Correctness invariants (do not break these)

- `local_date` on `action_logs` and `reflections` is computed **server-side** from
  `user.timezone` via `zoneinfo.ZoneInfo` at write time, sanity-checked to be the
  caller's current or prior local day, and **frozen** — never recomputed if the user
  later changes timezone.
- `action_logs` rows are **never UPDATEd** after creation. Editing inserts a new row
  and sets `superseded_by_id` on the old one. A partial unique index enforces at most
  one non-superseded log per `(action_id, local_date)`.
- Scoring: `daily_score = sum(weight * completion_ratio) / sum(weight)` over actions
  eligible on that date. Missing log on an elapsed eligible day counts as 0. **Zero
  eligible actions means the score is NULL and no `daily_metrics` row is written** —
  never 0.
- `daily_metrics` / `weekly_metrics` are unique on
  `(goal_id, <date column>, scoring_algorithm_version)`. A version bump writes new
  rows and never rewrites old ones.
- Metrics recompute **synchronously in the same transaction** as the triggering
  `action_log` write. There is no background job, no Celery, no Redis.
- `POST /action-logs` **requires an `Idempotency-Key` header**.
- AI mutation tools never write to domain tables. They create an
  `ai_mutation_proposals` row (`status=pending_confirmation`); only
  `POST /ai/proposals/{id}/confirm` performs the write.

## AI defaults

**`AI_PROVIDER` defaults to `mock`.** The `MockLLMProvider` is deterministic and
makes zero network calls. The real `AzureOpenAIProvider` is only imported and
instantiated when `AI_PROVIDER=azure_openai`, and only then are the
`AZURE_OPENAI_*` variables required. **The app, its tests, and CI must never
require real Azure OpenAI credentials to run or pass.** Do not add code that
imports the `openai` SDK at module scope.

## Conventions

- Python 3.12 target. Full type annotations; `from __future__ import annotations`.
- Pydantic v2 only (`model_config`, `model_validate`, `field_validator`).
- SQLAlchemy 2.0 style: `Mapped[...]` / `mapped_column(...)`, `select()`, async sessions.
- All timestamps are `timezone=True` (timestamptz) and stored in UTC.
  `local_date` columns are plain `Date` and are user-local by definition.
- Money/score/weight values use `Numeric`, never float.
- Errors are raised as `DomainError` subclasses from `app/core/exceptions.py` and
  mapped centrally to `{"error": {"code", "message", "correlation_id"}}`.
- Never commit secrets. `.env` is gitignored; `.env.example` holds placeholders.
