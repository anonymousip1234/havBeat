# havBeat

havBeat is a personal behavior-intelligence platform. You declare the **goals** you
care about, break them into concrete repeatable **actions**, log what you actually
did each day, and havBeat turns that stream of evidence into scored metrics,
rule-based insights, and an AI assistant that can only ever talk about *your* data.

This repository contains both the **backend API** (`apps/api`, FastAPI) and the
**web client** (`apps/web`, Next.js) — the web client talks to the API only from
server-side code, never exposing backend credentials to the browser.

## What it does

| Capability | Summary |
| --- | --- |
| **Goals & actions** | A goal is an intent with a start date and lifecycle status. Actions are the weighted, daily, checkable behaviors that roll up into it. |
| **Append-only action logs** | Logs are immutable evidence. Editing a log inserts a new row and marks the previous one superseded, so history is never rewritten. |
| **Versioned scoring** | A daily score is a weight-weighted completion ratio over the actions eligible on that date. Every metric row records the scoring algorithm version that produced it; bumping the version writes new rows and never mutates old ones. |
| **Reflections** | Free-text daily notes, stamped with the user's local date at write time. |
| **Insights** | Deterministic, rule-based observations over the metric history (streaks, slippage, stalled goals) — no model required. |
| **AI assistant** | A tool-calling assistant that reads your data through the *same* service functions the REST API uses, and that can never write to domain tables directly. |

## Two rules worth knowing up front

1. **The AI cannot mutate your data.** AI "mutation" tools only ever create an
   `ai_mutation_proposals` row with `status=pending_confirmation`. The actual write
   happens exclusively in `POST /api/v1/ai/proposals/{id}/confirm`, a normal
   authenticated endpoint the model cannot call, which re-validates every business
   rule at confirm time.
2. **AI defaults to a mock provider.** `AI_PROVIDER=mock` is the default. The app,
   its test suite, and CI never require Azure OpenAI credentials to run or pass.
   The mock provider is deterministic and makes zero network calls.

## Quickstart

```bash
git clone <this-repo> && cd havBeat
cp apps/api/.env.example apps/api/.env       # placeholders are fine for local dev
docker compose -f infra/docker-compose.yml up -d postgres
cd apps/api
python -m venv .venv && . .venv/Scripts/activate   # Linux/macOS: . .venv/bin/activate
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:create_app --factory --reload
```

Then open <http://127.0.0.1:8000/docs>.

To run the web client against it, in a second terminal:

```bash
cp apps/web/.env.example apps/web/.env.local
cd apps/web
npm ci
npm run dev
```

Then open <http://127.0.0.1:3000>.

**Full setup, including running the test suite and a copy-pasteable end-to-end
curl walkthrough, is in [`docs/local-development.md`](docs/local-development.md).**

## Repository layout

```
apps/api/     FastAPI backend: routers -> services -> repositories -> models
apps/web/     Next.js web client: server-side BFF routes call the backend API
infra/        docker-compose for local Postgres + API + web
docs/         Architecture, API, database, security, testing, env-var reference
.github/      CI workflows (api-ci.yml, web-ci.yml)
```

## Documentation

- [Local development](docs/local-development.md) — setup, migrations, tests, curl walkthrough
- [Environment variables](docs/environment-variables.md) — every setting and its default
- [Database](docs/database.md) — schema, invariants, indexes
- [API](docs/api.md) — endpoint reference and error envelope
- [Security](docs/security.md) — auth, ownership scoping, threat notes
- [AI architecture](docs/ai-architecture.md) — provider abstraction, tools, safety, proposals
- [Testing](docs/testing.md) — layout, fixtures, how to run

## License

Unlicensed / private.
