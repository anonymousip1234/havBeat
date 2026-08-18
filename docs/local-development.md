# Local development

Everything below is run from the repository root unless stated otherwise.

## Prerequisites

- Python 3.12+
- PostgreSQL 16 — via `infra/docker-compose.yml`, or any local instance
- Docker (optional; only needed for the compose workflow and for testcontainers)

## 1. Configure the environment

```bash
cp apps/api/.env.example apps/api/.env
```

The defaults work for local development. Two values are worth knowing:

- **`JWT_SECRET`** — the example file has a placeholder. Generate a real one for anything
  beyond local use:
  ```bash
  python -c "import secrets; print(secrets.token_urlsafe(64))"
  ```
- **`AI_PROVIDER`** — leave it as `mock`. The mock provider is deterministic and makes no
  network calls, so nothing here needs Azure OpenAI credentials.

Every variable is documented in [environment-variables.md](environment-variables.md).

## 2. Start PostgreSQL

```bash
docker compose -f infra/docker-compose.yml up -d postgres
```

This starts `postgres:16` on `localhost:5432` with user/password/database all `havbeat`,
a named volume for persistence, and a healthcheck the `api` service waits on.

Using your own PostgreSQL instead is fine — just point `DATABASE_URL` at it. It must be
real PostgreSQL: the schema relies on partial unique indexes, a deferrable foreign key,
native enums, and JSONB.

## 3. Install the API

```bash
cd apps/api
python -m venv .venv
. .venv/Scripts/activate      # Linux/macOS: . .venv/bin/activate
pip install -e ".[dev]"
```

`[dev]` adds pytest, httpx, testcontainers, ruff, and mypy. The `[azure]` extra (the
`openai` SDK) is only needed if you set `AI_PROVIDER=azure_openai`.

## 4. Apply migrations

```bash
alembic upgrade head
```

This creates all 15 tables and seeds `metric_versions` with the active `v1` row. The API
will not score anything without that row, so this step is not optional.

## 5. Run the server

```bash
uvicorn app.main:create_app --factory --reload
```

- Swagger UI: <http://127.0.0.1:8000/docs>
- ReDoc: <http://127.0.0.1:8000/redoc>
- Health: <http://127.0.0.1:8000/health>

### Or run everything in Docker

```bash
docker compose -f infra/docker-compose.yml up --build
```

The `api` service waits for PostgreSQL to report healthy, runs `alembic upgrade head`, and
then serves on <http://localhost:8000>.

## 6. Run the tests

```bash
pytest                    # everything
pytest tests/unit         # fast; most need no database
pytest tests/integration  # needs PostgreSQL
```

The suite resolves a database in this order:

1. **`TEST_DATABASE_URL`** if set — used directly. Preferred, and works without Docker.
2. Otherwise a `postgres:16` **testcontainer** is started (requires a Docker daemon).

```bash
createdb havbeat_test    # or: psql -c 'CREATE DATABASE havbeat_test'
export TEST_DATABASE_URL=postgresql+asyncpg://havbeat:havbeat@127.0.0.1:5432/havbeat_test
pytest
```

Each test runs inside a transaction wrapped in a savepoint and is rolled back afterwards,
so tests never see each other's rows and no cleanup step is needed.

See [testing.md](testing.md) for the layout and what each suite covers.

## 7. Lint and typecheck

```bash
ruff check .
ruff format --check .     # `ruff format .` to apply
mypy app
```

CI runs exactly these three, plus both test suites and a Docker image build.

## Migrations

```bash
alembic upgrade head
alembic downgrade -1
alembic current
alembic history

# After changing a model:
alembic revision --autogenerate -m "add whatever"
alembic check              # fails if models and migrations disagree
```

`alembic/env.py` reads `DATABASE_URL` from application settings rather than
`alembic.ini`, so migrations and the app can never disagree about the target database.

---

## End-to-end walkthrough

A complete flow with `curl`. Assumes the server is on port 8000.

```bash
API=http://127.0.0.1:8000/api/v1
TODAY=$(date +%Y-%m-%d)
START=$(date -d "-7 days" +%Y-%m-%d)
```

### Register

```bash
curl -s -X POST "$API/auth/register" -H 'Content-Type: application/json' -d '{
  "email": "you@example.com",
  "password": "CorrectHorse1!",
  "display_name": "You",
  "timezone": "Europe/Berlin"
}'
```

The `timezone` becomes the authority for computing `local_date` on every action log and
reflection you later write.

### Log in and keep the token

```bash
TOKEN=$(curl -s -X POST "$API/auth/login" -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","password":"CorrectHorse1!"}' \
  | python -c "import sys,json; print(json.load(sys.stdin)['tokens']['access_token'])")
AUTH="Authorization: Bearer $TOKEN"
```

### Create a goal

```bash
GOAL_ID=$(curl -s -X POST "$API/goals" -H "$AUTH" -H 'Content-Type: application/json' \
  -d "{\"title\":\"Read every day\",\"start_date\":\"$START\"}" \
  | python -c "import sys,json; print(json.load(sys.stdin)['id'])")
```

### Add an action

Weighted 2 and quantified at 20 pages, so partial completion is meaningful:

```bash
ACTION_ID=$(curl -s -X POST "$API/goals/$GOAL_ID/actions" -H "$AUTH" \
  -H 'Content-Type: application/json' \
  -d "{\"title\":\"Read 20 pages\",\"start_date\":\"$START\",\"weight\":\"2.00\",
       \"target_quantity\":\"20.000\",\"unit\":\"pages\"}" \
  | python -c "import sys,json; print(json.load(sys.stdin)['id'])")
```

### Log it

**`Idempotency-Key` is required.** Use a fresh value (a UUID) per logical write.

```bash
curl -s -X POST "$API/action-logs" -H "$AUTH" -H 'Content-Type: application/json' \
  -H "Idempotency-Key: $(python -c 'import uuid;print(uuid.uuid4())')" \
  -d "{\"action_id\":\"$ACTION_ID\",\"status\":\"completed\",\"note\":\"Finished a chapter\"}"
```

```json
{
  "log": {
    "local_date": "2026-08-17",
    "status": "completed",
    "completion_ratio": "1.0000",
    "superseded_by_id": null
  },
  "daily_score": "1.0000",
  "scoring_algorithm_version": "v1",
  "superseded_log_id": null
}
```

`daily_score` is already in the response because metrics are recomputed **in the same
transaction** as the log write.

### Read the daily metrics

```bash
curl -s "$API/goals/$GOAL_ID/metrics/daily?start_date=$TODAY&end_date=$TODAY" -H "$AUTH"
```

```json
[{
  "metric_date": "2026-08-17",
  "score": "1.0000",
  "eligible_action_count": 1,
  "completed_action_count": 1,
  "logged_action_count": 1,
  "scoring_algorithm_version": "v1"
}]
```

### Correct the day

Posting again for the same action and day **supersedes** rather than edits:

```bash
curl -s -X POST "$API/action-logs" -H "$AUTH" -H 'Content-Type: application/json' \
  -H "Idempotency-Key: $(python -c 'import uuid;print(uuid.uuid4())')" \
  -d "{\"action_id\":\"$ACTION_ID\",\"status\":\"partial\",\"quantity\":\"5.000\"}"
```

The response carries `superseded_log_id` and a recomputed `daily_score` of `0.2500`
(5/20). The full trail stays inspectable:

```bash
curl -s "$API/action-logs?action_id=$ACTION_ID&include_superseded=true" -H "$AUTH"
```

### Ask the assistant

```bash
CONV_ID=$(curl -s -X POST "$API/ai/conversations" -H "$AUTH" \
  -H 'Content-Type: application/json' -d '{"title":"Check-in"}' \
  | python -c "import sys,json; print(json.load(sys.stdin)['id'])")

curl -s -X POST "$API/ai/conversations/$CONV_ID/messages" -H "$AUTH" \
  -H 'Content-Type: application/json' \
  -d '{"content":"What patterns do you see in my habits?"}'
```

The reply separates `facts` (from tool calls), `interpretations` (each citing at least one
fact id), and `suggestions`.

### Ask it to change something

```bash
curl -s -X POST "$API/ai/conversations/$CONV_ID/messages" -H "$AUTH" \
  -H 'Content-Type: application/json' \
  -d "{\"content\":\"Please create an action \\\"Evening walk\\\" on goal $GOAL_ID\"}"
```

The response contains a **proposal** with `status: pending_confirmation`. **Nothing has
been written yet** — check `GET /actions?goal_id=$GOAL_ID` and the count is unchanged.
Apply it explicitly:

```bash
curl -s -X POST "$API/ai/proposals/$PROPOSAL_ID/confirm" -H "$AUTH"
```

Only now does the action exist. Confirming twice returns `409`.

## Troubleshooting

| Symptom | Cause |
| --- | --- |
| `DATABASE_URL must use the asyncpg driver` | Use `postgresql+asyncpg://`, not `postgresql://`. |
| `No active scoring algorithm version is configured` | `alembic upgrade head` was not run, or migration 0002 was rolled back. |
| Integration tests skip or fail to start | Set `TEST_DATABASE_URL`, or start Docker for testcontainers. |
| `AI_PROVIDER=azure_openai requires: ...` | Azure was selected without credentials. Use `mock`. |
| 404 on a resource you believe exists | It belongs to another account. Ownership mismatches are 404 by design. |
| 422 on `POST /action-logs` | The `Idempotency-Key` header is missing. |
