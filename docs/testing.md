# Testing

402 tests, all passing. Run from `apps/api`.

```bash
pytest                    # everything
pytest tests/unit         # fast
pytest tests/integration  # needs PostgreSQL
pytest -m "not integration"
pytest -k supersede -v    # by name
```

## Database

The suite resolves a database in this order:

1. **`TEST_DATABASE_URL`** if set — used directly. Preferred, and works without Docker.
2. Otherwise a `postgres:16` **testcontainer** is started for the session (requires a Docker
   daemon).

```bash
export TEST_DATABASE_URL=postgresql+asyncpg://havbeat:havbeat@127.0.0.1:5432/havbeat_test
```

**Real PostgreSQL is required, not SQLite.** The schema depends on partial unique indexes, a
deferrable self-referential foreign key, native enums, and JSONB — none of which SQLite can
express. Testing against a different engine would mean the most important invariants (one live
log per action per day; supersede-before-insert ordering; one active metric version) were never
actually exercised. That is also why a few tests under `tests/unit/` touch the database: they
verify invariants the database itself enforces.

## Isolation

Each test runs inside an outer transaction with a nested savepoint, and everything is rolled
back afterwards:

- `connection` opens a transaction that is always rolled back.
- `db_session` binds an `AsyncSession` to it with
  `join_transaction_mode="create_savepoint"`, so service code can `commit()` normally (it
  releases a savepoint) while the test still discards everything.

Tests therefore never see each other's rows and the suite needs no truncation step.

The schema is created once per session with `Base.metadata.create_all` for speed, and
`metric_versions` is seeded with the active `v1` row exactly as migration 0002 does.
`tests/integration/test_migrations.py` closes the gap that would otherwise open here, by
running the real migrations against a scratch database and asserting no autogenerate diff
against the models.

## Fixtures

| Fixture | Purpose |
| --- | --- |
| `db_session` | Rolled-back async session |
| `app` | FastAPI app with `get_db` overridden to the test session |
| `client` | Unauthenticated `httpx.AsyncClient` over ASGI (no network) |
| `auth_client` | Authenticated as `user`, via a `get_current_user` override |
| `client_for` | Factory returning a client for an arbitrary user (the ownership suite needs two at once) |
| `user`, `other_user`, `goal`, `action` | Ready-made entities |
| `factories` | `create_user` / `create_goal` / `create_action` helpers for custom setups |

`auth_client` overrides the dependency rather than minting a token, keeping tests focused on
the endpoint under test. `tests/integration/test_auth_api.py` exercises the genuine token path
end to end with no overrides.

## Layout

### `tests/unit/`

| File | Tests | Covers |
| --- | --- | --- |
| `test_scoring_service.py` | 53 | The full formula matrix (below) |
| `test_layering.py` | 77 | Architectural rules, statically |
| `test_ai_safety.py` | 45 | Banned language, evidence linkage, UUID leakage, degeneracy |
| `test_action_log_service.py` | 24 | Supersede semantics, idempotency, `local_date` resolution |
| `test_auth_service.py` | 24 | Password hashing, JWT encode/decode/expiry |
| `test_ai_orchestrator.py` | 21 | Retry, fail-closed, circuit breaker, timeouts |

### `tests/integration/`

| File | Tests | Covers |
| --- | --- | --- |
| `test_auth_api.py` | 34 | Register/login/refresh/logout with real tokens |
| `test_goals_api.py` | 31 | Goal and action CRUD |
| `test_ownership_enforcement.py` | 29 | Cross-user access, every scoped endpoint |
| `test_action_logs_api.py` | 25 | Idempotency-Key, supersede, synchronous metrics |
| `test_ai_tools_mock.py` | 22 | Full orchestrator round trip, proposal flow |
| `test_scoring_versioning.py` | 11 | Version bump appends, never rewrites |
| `test_migrations.py` | 6 | Migrations match the models |

## The scoring fixture matrix

`tests/unit/test_scoring_service.py` exercises the pure layer — no database, no clock — so
every branch is pinned directly:

- **Completion**: full, partial (clamped both ends, quantised to 4dp), explicit skip, missing
  log on an elapsed day → 0, `partial` on a binary action → defensively 0.
- **Eligibility**: before start; inclusive `end_date`; soft-deleted and deactivated actions
  ineligible from their own local date onward (so yesterday's score is never rewritten).
- **Mid-period lifecycle**: action started mid-period, action ended mid-period.
- **The NULL case**: zero eligible actions → `None`, never 0; no actions at all; all actions
  soft-deleted; future dates. Today is scored provisionally.
- **Superseded logs**: only live logs are passed in, so a correction changes the effective
  ratio; logs for other dates are ignored.
- **Weighted multi-action goals**: equal weights, unequal (3:1) weights, fractional weights,
  weighted partial across three actions, and an ineligible sibling correctly excluded from the
  denominator.
- **Weekly rollup**: Monday anchoring, mean of *defined* days only, `None` when the week has
  no data, `days_elapsed` mid-week, future days ignored.
- **Streaks**: consecutive perfect days, break on an imperfect day, zero when today is missing.
- **DST and timezones** for `local_date`: dateline cases (Auckland vs Honolulu vs UTC for one
  instant), just-before-midnight local, US spring-forward and autumn-fallback transitions,
  half-hour offset (Asia/Kolkata), extreme offset (Pacific/Kiritimati, UTC+14), naive datetimes
  treated as UTC, and eligibility comparisons derived from timezone-aware local dates.

## The ownership suite

`test_ownership_enforcement.py` is deliberately exhaustive: for every scoped endpoint, user B
requesting user A's resource id must get **404** (never 403, 200, or 500). It covers reads,
writes, nested routes, metrics, AI conversations and proposals, collection endpoints (empty
list, never another user's rows), and foreign ids used as query *filters*.

It also contains two control tests without which the whole file could pass for the wrong
reason:

- The victim **can** still read all the same resources — proving the 404s are about ownership,
  not missing fixtures.
- Unauthenticated requests get **401**, distinct from the authenticated-but-not-yours 404.

## The AI mock round trip

`test_ai_tools_mock.py` proves two things:

1. A pattern question drives a real `get_behavior_patterns` call whose output grounds the
   answer, and the answer passes every safety check.
2. A `create_action` tool call produces **only** a pending proposal — **zero rows in `actions`**
   until a separate confirm call executes it, asserted both at the service level and over HTTP.

Plus: confirm re-validates at confirm time (deleting the goal in between makes confirmation
fail cleanly and marks the proposal `failed`), double-confirm is a 409, expired proposals are
refused, rejecting writes nothing, `suggest_action_plan` writes nothing at all, a foreign
`goal_id` records no proposal, and no tool named "confirm" exists.

An autouse fixture patches `socket.create_connection` to raise on any non-loopback address,
turning "makes no network calls" into an assertion rather than an assumption.

## Layering tests

`test_layering.py` parses the source tree with `ast` and asserts:

- Nothing in `services`, `repositories`, `models`, `db`, `core`, or `schemas` imports
  `app.ai` — checked including function-scoped imports, since deferring an illegal import does
  not make the dependency go away.
- Routers reach the AI layer only through `app.ai.assistant`, never the orchestrator or a
  provider directly.
- Repositories do not import services; models import neither.
- AI tools call services rather than reaching into repositories.
- **No module-scope `import openai` anywhere**, and the whole app still imports with the
  `openai` package blocked — the guarantee that `AI_PROVIDER=mock` needs no credentials and no
  optional dependency.

## CI

`.github/workflows/api-ci.yml` runs on PRs touching `apps/api/**`:

| Job | Steps |
| --- | --- |
| `lint` | `ruff check`, `ruff format --check`, `mypy app` |
| `unit` | `pytest tests/unit -v` (with a `postgres:16` service container) |
| `integration` | `alembic upgrade head`, `alembic check`, `pytest tests/integration -v` |
| `build-image` | Builds `apps/api/Dockerfile` (build only, never pushed) |

No `AZURE_OPENAI_*` variable is set anywhere in the workflow. `AI_PROVIDER=mock` is pinned at
the workflow level, and the test suite pins it again itself.
