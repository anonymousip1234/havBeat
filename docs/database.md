# Database

PostgreSQL 16, accessed through SQLAlchemy 2.0 async with the asyncpg driver. Migrations
are Alembic; the initial migration creates all 15 tables and a second data migration seeds
the active scoring version.

Real PostgreSQL is required, not just as a preference: the schema depends on partial unique
indexes, a deferrable self-referential foreign key, native enum types, and JSONB. None of
those exist in SQLite, which is why even the "unit" tests that touch these invariants run
against PostgreSQL.

## Conventions

- **UUID v4 primary keys**, generated application-side. Note that SQLAlchemy applies the
  `default` at *flush* time, so `Model().id` is `None` until flushed. Code needing the id
  earlier (the supersede flow) passes `id=uuid.uuid4()` explicitly.
- **All timestamps are `timestamptz`** and stored in UTC. `local_date` columns are plain
  `DATE` and are user-local by definition.
- **`Numeric`, never float**, for weights, quantities, ratios, and scores.
- **Soft deletion** via a nullable `deleted_at` on goals, actions, reflections, and
  conversations. Rows are retained because historical metrics reference them.
- **Constraint naming convention** is set on the `MetaData` (see `app/db/base.py`), so
  Alembic generates stable, reproducible constraint names across environments.

## Tables

### `users`

The owner of everything else. `email` is unique and compared case-insensitively.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid PK | |
| `email` | varchar(320) | unique, indexed |
| `password_hash` | varchar(255) | bcrypt |
| `display_name` | varchar(120) | nullable |
| `timezone` | varchar(64) | IANA name, default `UTC`. **Authoritative for computing `local_date`.** |
| `is_active` | bool | |
| `created_at` / `updated_at` | timestamptz | |

### `refresh_tokens`

Server-side session records, so sessions are genuinely revocable.

| Column | Type | Notes |
| --- | --- | --- |
| `user_id` | uuid FK → users | cascade delete |
| `token_hash` | varchar(64) | unique. HMAC-SHA256 of the token, keyed with `JWT_SECRET`. The plaintext is never stored. |
| `expires_at` / `revoked_at` | timestamptz | |
| `replaced_by_id` | uuid FK → self | rotation chain, for spotting replay of a stolen token |
| `user_agent` | varchar(256) | nullable |

### `goals`

| Column | Type | Notes |
| --- | --- | --- |
| `user_id` | uuid FK → users | indexed |
| `title` | varchar(200) | non-blank (check constraint) |
| `status` | enum `goal_status` | `active`, `paused`, `achieved`, `archived` |
| `start_date` | date | immutable via the API |
| `target_date` | date | nullable; `>= start_date` (check) |
| `deleted_at` | timestamptz | soft delete |

Index: `ix_goals_user_id_status`.

### `actions`

A daily, checkable behaviour belonging to a goal. Lifecycle fields are dated, not merely
boolean, so scoring can answer "was this expected on 2026-03-04?" long after the fact.

| Column | Type | Notes |
| --- | --- | --- |
| `user_id` | uuid FK → users | |
| `goal_id` | uuid FK → goals | cascade delete |
| `title` | varchar(200) | non-blank |
| `cadence` | enum `action_cadence` | `daily` only — weekly/custom are out of scope |
| `weight` | numeric(6,2) | `> 0` (check). Only ratios between siblings matter. |
| `target_quantity` | numeric(12,3) | nullable. `NULL` means binary done/not-done. |
| `unit` | varchar(32) | nullable; only meaningful with `target_quantity` |
| `start_date` | date | immutable via the API |
| `end_date` | date | nullable, inclusive; `>= start_date` (check) |
| `deactivated_at` | timestamptz | nullable. Pausing ends eligibility from that **local date onward**. |
| `deleted_at` | timestamptz | soft delete, same onward semantics |

Indexes: `ix_actions_goal_id_start_date`, `ix_actions_user_id_goal_id`.

### `action_logs` — append-only

The evidence trail. **Rows are never UPDATEd after creation**, with exactly one exception:
setting `superseded_by_id` on an old row when a correction is inserted.

| Column | Type | Notes |
| --- | --- | --- |
| `user_id` / `action_id` / `goal_id` | uuid FK | `goal_id` is denormalised from the action so metric queries need no join |
| `local_date` | date | Computed server-side from `user.timezone` at write time and **frozen** |
| `logged_at` | timestamptz | the absolute instant of the write |
| `status` | enum `action_log_status` | `completed`, `partial`, `skipped` |
| `quantity` | numeric(12,3) | nullable; `>= 0` (check) |
| `completion_ratio` | numeric(5,4) | derived, `0..1` (check). Persisted so a stored metric can be explained from the rows that produced it. |
| `note` | text | nullable |
| `superseded_by_id` | uuid FK → self | `NULL` means "this is the live row" |
| `idempotency_key` | varchar(128) | nullable; client-supplied |

Constraints and indexes that carry real invariants:

- **`uq_action_logs_active_action_date`** — partial unique index on
  `(action_id, local_date) WHERE superseded_by_id IS NULL`. At most one live log per action
  per local day, so "what is the current truth for this day" has exactly one answer at the
  database level.
- **`uq_action_logs_user_idempotency_key`** — partial unique index on
  `(user_id, idempotency_key) WHERE idempotency_key IS NOT NULL`. Replay protection, scoped
  per user so two users may legitimately use the same key value.
- **`fk_action_logs_superseded_by_id_action_logs`** is `DEFERRABLE INITIALLY DEFERRED`.
  Superseding requires marking the old row superseded *before* inserting its replacement —
  otherwise both rows would momentarily have a `NULL superseded_by_id` and violate the
  partial unique index. Deferring lets the UPDATE reference a row inserted later in the same
  transaction, with integrity still enforced at COMMIT.
- `ck_action_logs_no_self_supersede` — a row cannot supersede itself.

### `reflections`

Free-text notes. Unlike action logs these are ordinary mutable records — nothing is scored
from them, so there is no evidence trail to preserve. `local_date` is still server-computed
and frozen.

| Column | Type | Notes |
| --- | --- | --- |
| `user_id` | uuid FK | |
| `goal_id` | uuid FK | nullable — `NULL` is a general daily reflection |
| `local_date` | date | frozen |
| `content` | text | non-blank |
| `mood` | smallint | nullable, `1..5` (check) |

Reflection bodies are the highest-risk prompt-injection surface in the product; see
[ai-architecture.md](ai-architecture.md) for how they are delimited.

### `metric_versions`

Registry of scoring-algorithm versions.

| Column | Type | Notes |
| --- | --- | --- |
| `version` | varchar(32) | unique, e.g. `v1` |
| `is_active` | bool | |
| `description` | text | |

**`uq_metric_versions_single_active`** — partial unique index on `(is_active) WHERE
is_active`. Exactly one version can be active, enforced by the database rather than by
convention.

### `daily_metrics`

| Column | Type | Notes |
| --- | --- | --- |
| `user_id` / `goal_id` | uuid FK | |
| `metric_date` | date | |
| `score` | numeric(6,4) | `0..1` (check) |
| `eligible_action_count` | int | `> 0` (check) — see below |
| `completed_action_count` | int | eligible actions whose ratio was 1 |
| `logged_action_count` | int | eligible actions with any live log |
| `scoring_algorithm_version` | varchar(32) | indexed |
| `computed_at` | timestamptz | |

**`UNIQUE (goal_id, metric_date, scoring_algorithm_version)`.**

The `eligible_action_count > 0` check enforces a semantic rule at the schema level: a row
only exists when the score is meaningful. If a goal had **zero eligible actions** on a
date, the score is NULL by definition and **no row is written**. Absence means "not
applicable"; a 0 would mean "total failure", and conflating the two makes every average
wrong.

### `weekly_metrics`

| Column | Type | Notes |
| --- | --- | --- |
| `week_start_date` | date | Monday of the ISO week, in the user's local calendar |
| `score` | numeric(6,4) | mean of the week's *defined* daily scores |
| `days_with_data` | int | `> 0` (check) |
| `days_elapsed` | int | days of the week elapsed at computation time |
| `perfect_days` | int | days scoring exactly 1.0 |

**`UNIQUE (goal_id, week_start_date, scoring_algorithm_version)`.**

### `insights`

Deterministic, rule-based observations derived from stored metrics — not model output.

| Column | Type | Notes |
| --- | --- | --- |
| `goal_id` | uuid FK | nullable, for cross-goal observations |
| `kind` | enum `insight_kind` | `streak`, `slippage`, `stalled_goal`, `consistency`, `milestone` |
| `severity` | enum `insight_severity` | `info`, `notice`, `warning` |
| `status` | enum `insight_status` | `new`, `acknowledged`, `dismissed` — the only mutable field |
| `title` / `body` | varchar / text | |
| `period_start` / `period_end` | date | `period_end >= period_start` (check) |
| `evidence` | jsonb | structured justification: the dates and values that produced it |
| `scoring_algorithm_version` | varchar(32) | |

Unique on `(user_id, goal_id, kind, period_start, period_end)`, so regeneration refreshes
in place rather than accumulating duplicates.

### AI tables

**`ai_conversations`** — one chat thread per user (`user_id`, `title`, soft delete).

**`ai_messages`** — one turn each. Stores `role` (`user`/`assistant`/`tool`/`system`),
`content`, the validated `structured_output` (JSONB), requested `tool_calls`, and
`provider`/`model`/`latency_ms`. `user_id` is denormalised so message queries are
user-scoped without a join.

**`ai_mutation_proposals`** — the entire safety boundary for AI-initiated change.

| Column | Type | Notes |
| --- | --- | --- |
| `user_id` | uuid FK | |
| `conversation_id` / `message_id` | uuid FK | nullable, `SET NULL` |
| `kind` | enum `proposal_kind` | `create_goal`, `create_action`, `update_action` |
| `tool_name` | varchar(64) | kept alongside `kind` for auditability if the tool surface is renamed |
| `payload` | jsonb | validated, normalised tool arguments — a record of *intent*, re-validated at confirm time |
| `summary` | text | human-readable description for the confirmation UI |
| `status` | enum `proposal_status` | `pending_confirmation`, `confirmed`, `rejected`, `expired`, `failed` |
| `result_entity_type` / `result_entity_id` | varchar / uuid | what was actually created |
| `failure_reason` | text | why it was rejected or failed |
| `expires_at` / `resolved_at` | timestamptz | |

**`ai_insights`** — stored LLM narrative summaries. Kept separate from `insights` so model
output is never confused with computed truth. `facts`, `interpretations`, and `suggestions`
are JSONB arrays; every interpretation cites at least one fact id.

### `audit_logs`

Append-only trail of state-changing operations.

| Column | Type | Notes |
| --- | --- | --- |
| `user_id` | uuid FK | **nullable**, so pre-authentication events (a login attempt for an unknown address) can still be recorded |
| `actor` | enum `audit_actor` | `user`, `ai`, `system` |
| `event` | varchar(64) | dotted name, e.g. `goal.created`, `action_log.superseded` |
| `entity_type` / `entity_id` | varchar / uuid | |
| `correlation_id` | varchar(64) | ties the entry back to application logs |
| `context` | jsonb | small, non-sensitive. Never passwords, tokens, or full free text. |

#### The onboarding funnel

There is no separate analytics/event system - the eleven onboarding funnel milestones
are ordinary `audit_logs` rows, `event LIKE 'onboarding.%'`, written by
`OnboardingService` and (for the check-in pair) `ActionLogService`. See the module
docstring at the top of `app/services/onboarding_service.py` for the full mapping from
each milestone's plain-English name (`onboarding_started`, `about_you_completed`,
`goals_selected`, `challenges_selected`, `future_you_completed`, `first_goal_created`,
`action_setup_started`, `action_created`, `onboarding_completed`,
`first_checkin_started`, `first_checkin_completed`) to its dotted `event` value.

A funnel/conversion query is one `GROUP BY event`:

```sql
select event, count(distinct user_id)
from audit_logs
where event like 'onboarding.%'
group by event;
```

"Which goal (focus-area) categories are most common" and "which challenge categories
are most common" read `context->'focus_areas'` / `context->'challenges'` off the
`onboarding.goals_selected` / `onboarding.challenges_selected` rows - both are JSONB
arrays of the same bounded enum values `user_focus_areas`/`user_challenges` store, not
free text, so no PII or raw input ever appears in `context`.

### Onboarding tables

Support the guided first-time-user flow (registration -> personalization -> one goal ->
3-7 actions -> first check-in). Deliberately **not** a JSON blob: every answer is a real,
independently-queryable column or row, which is what lets product analytics segment on
them later without parsing free-form JSON. Reuses `goals`/`actions` verbatim - there is
no second goal or action model here, only a pointer to which existing goal came from
onboarding.

**`onboarding_profiles`** - one row per user (`UNIQUE(user_id)`).

| Column | Type | Notes |
| --- | --- | --- |
| `user_id` | uuid FK -> users | unique, cascade delete |
| `status` | enum `onboarding_status` | `not_started`, `in_progress`, `completed` |
| `current_stage` | enum `onboarding_stage` | resume point; monotonic - never moves backward, even if an earlier answer is edited later |
| `life_stage` | enum `life_stage` | role, not demographic - see below |
| `future_you_statement` | text | nullable; untrusted free text, `1..2000` chars (check) |
| `pride_statement` | text | nullable; untrusted free text, `1..1000` chars (check) |
| `primary_goal_duration_band` | enum `goal_duration_band` | `short_term` / `medium_term` / `long_term`, the user's stated intent |
| `primary_goal_id` | uuid FK -> goals | nullable, `SET NULL` on goal delete; the resumability anchor for the goal-creation step |
| `reflection_time_preference` | enum `reflection_time_preference` | nullable, optional personalization |
| `reflection_time_custom` | varchar(64) | nullable; only meaningful when preference is `custom` (enforced in the service, not a DB check - same pattern as `Action.unit`/`target_quantity`) |
| `motivation_style` | enum `motivation_style` | nullable, optional personalization |
| `completed_at` | timestamptz | nullable |

**`user_focus_areas`** / **`user_challenges`** - the two "select up to 3" answers, each a
small normalized child table rather than an array or JSON column:

| Column | Type | Notes |
| --- | --- | --- |
| `user_id` | uuid FK -> users | indexed, cascade delete |
| `focus_area` / `challenge` | enum | `focus_area` / `challenge` |
| `created_at` | timestamptz | no `updated_at` - rows are replaced wholesale on edit, never updated in place |

**`UNIQUE(user_id, focus_area)`** / **`UNIQUE(user_id, challenge)`** make "no duplicate
selections" a database guarantee rather than an application-only rule. "At most 3" is
enforced in `app.services.onboarding_service` (a per-user row count is not expressible
as a column-level CHECK), the same place `MAX_GOALS_PER_USER` is enforced for goals.

**Why not a JSON blob:** a single opaque `preferences` column would make every future
segmentation query ("how many users picked Health & Fitness") a JSON-parsing exercise
and would not let the database enforce uniqueness or length limits at all. The schema
above costs three small tables and buys back indexable columns, DB-level constraints,
and forward compatibility with new focus areas/challenges (an enum value addition, not a
migration of parsed blobs).

**Why role, not demographics, is the segmentation axis:** `life_stage` answers "what
best describes you" (student, professional, entrepreneur, personal growth, other) and is
never exclusive with anything else about the person. No demographic attribute (e.g.
gender) is modeled in this MVP; if one is added later it must remain optional and must
never gate which goals or actions a user can create.

**Goal duration -> `target_date` mapping:** `Goal.target_date` is already nullable, so
`long_term` ("6 months+") maps to `target_date = NULL` (open-ended) with no invented
value. `short_term` and `medium_term` get a computed default (`start_date + 21 days` /
`start_date + 90 days` respectively, see `default_target_date` in
`app.services.onboarding_service`) that the user can still override before submitting,
since `GoalCreate.target_date` already accepts an explicit date. The band itself is
recorded on `onboarding_profiles`, not on `Goal`, because it is an onboarding-UI concept
with no meaning for goals created outside the flow.

## Transactions

One transaction per HTTP request, owned by the `get_db` dependency: committed if the
handler returns, rolled back if it raises. Services never commit.

That is what makes the central consistency guarantee possible — an action-log write and the
recomputation of its daily and weekly metrics share a single transaction, so a log can
never exist without its metrics, and neither can exist if anything failed. There is no
background job, no Celery, no Redis, and no eventual consistency.

## Migrations

```
0001_initial_schema        all 15 tables, indexes, constraints, enums
0002_seed_metric_versions  inserts the active "v1" row
0003_onboarding_profile    onboarding_profiles, user_focus_areas, user_challenges
```

Seeding `v1` is a data migration rather than application bootstrap because every metric row
carries a reference to this registry by value: the very first score written must already
have a version to record.

`alembic/env.py` takes `DATABASE_URL` from application settings and uses the async engine,
so `alembic upgrade head` exercises the same driver the application does. `alembic check`
fails if the models and migrations have drifted; CI runs it, and
`tests/integration/test_migrations.py` asserts the migrated schema matches the ORM metadata
exactly.
