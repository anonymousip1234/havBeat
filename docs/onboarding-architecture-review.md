# Onboarding: final architecture review

Point-in-time engineering review of the First-Time User Onboarding feature
(`feat/onboarding`, commits `dd07d0d`..`61f20b5`), written at the end of its 12-phase
build (Phase 0 audit through Phase 11 final review — see `git log --oneline
dd3f899..feat/onboarding` for the phase-by-phase commit history). Unlike the other
docs in this directory, this one is a snapshot, not a living reference: it describes
the feature as delivered, not an API that will keep evolving underneath it. If the
onboarding domain changes materially, prefer updating `database.md`'s schema section
and this file's "risks remain" / "next phase" sections rather than rewriting this
review wholesale.

## What was implemented

A guided, five-stage onboarding wizard (About You -> What Matters -> What's Holding
You Back -> Future YOU -> Goal + Actions) that turns a brand-new registration into a
real `Goal` with 3-7 `Action`s, followed by a first daily check-in handoff — plus an
optional Preferences interstitial, funnel analytics on all 11 milestones, and one
read-only AI personalization tool. It is not a separate product surface: it is a
guided front door into the existing Goal/Action/scoring domain, with its own
progress-tracking state machine (`OnboardingProfile`) layered on top.

## Reused vs. new

**Reused, unchanged:**
- `GoalService.create_goal` / `ActionService.create_action` — onboarding's goal and
  actions go through the identical validated path `POST /goals` and
  `POST /goals/{id}/actions` use. Every existing rule (title uniqueness,
  `MAX_GOALS_PER_USER`, `MAX_ACTIONS_PER_GOAL`, `ActionCadence.DAILY`-only,
  `start_date`/`target_date` ordering) applies unchanged, with zero duplicated logic.
- `AuditLog`/`AuditService` — the app's one and only event-tracking mechanism; the 11
  onboarding funnel milestones are just more rows in the same table.
- `POST /action-logs` — the daily check-in reuses this endpoint verbatim (including
  its existing `Idempotency-Key` requirement); there is no separate check-in endpoint.
- `app.ai.prompts.wrap_user_text`, the orchestrator's tool registry, and
  `ToolExecutionContext.user_id` scoping — personalization is one more entry in the
  existing eight-tool registry, not a new AI subsystem.
- `current_local_date`/`resolve_timezone`, the `FormState`/`fieldErrorsFromDetails`
  Server Action contract, `apiFetch`'s silent-refresh-then-`ApiError` client.

**New:**
- Backend: `OnboardingProfile`, `UserFocusArea`, `UserChallenge` models;
  `OnboardingProfileRepository` + two child repositories; `OnboardingService` (the
  only new business-rule module); `app/api/v1/onboarding.py` (10 endpoints);
  `app/schemas/onboarding.py`; one new AI tool (`get_personalization_context`); one
  new AI safety check (`check_no_clinical_claims`).
- Frontend: the `(onboarding)` route group; `OnboardingExperience` (client-side
  orchestrator owning all draft state) plus six step components, `OnboardingClosing`,
  `OnboardingProgress`, `StepShell`; the check-in feature (`CheckInView` + 3
  subcomponents); `PreferencesEditor` for Settings; one new UI primitive
  (`ToggleChip`).

## Database

One migration: **`0003_onboarding_profile`** — three new tables
(`onboarding_profiles`, `user_focus_areas`, `user_challenges`) and eight new native
enum types. Purely additive: no `ALTER` on any existing table, no lock risk on
deploy, fully reversible (including explicit enum-type cleanup on downgrade,
matching `0001`'s convention).

## API surface added

Ten endpoints under `/api/v1/onboarding`: `GET /`, `POST /start`,
`PATCH /about-you`, `PATCH /focus-areas`, `PATCH /challenges`, `PATCH /future-you`,
`POST /goal`, `POST /actions`, `PATCH /preferences`, `POST /complete`. All
ownership-scoped via the caller's own JWT identity; no client-suppliable id in any
path. No existing endpoint's contract changed.

## Frontend screens added

`/onboarding` (replacing a "coming soon" stub), `/check-in` (replacing a stub), and
the Settings page's preferences section (replacing a `ComingSoon` placeholder). No
existing screen's route or contract changed.

## Test coverage

- Backend: 5 test files, 216 test functions (unit, integration, migration,
  ownership, idempotency, and the Phase 10 concurrency fix).
- Frontend: 7 component/action test files (30 tests) plus a dedicated
  `e2e/onboarding.spec.ts` (first-time full walkthrough; returning-incomplete-user
  resume across a real page reload). The two pre-existing e2e specs that had drifted
  false once onboarding shipped (asserting a "coming soon" stub) were also fixed.
- Full suite as of Phase 10: **577 backend / 68 frontend / 6 e2e, all green.**

## Architectural invariants preserved

- **Layering**: `app/services/*` never imports `app/ai/*`; `OnboardingService` is a
  pure domain service the AI layer *consumes* (one read tool), never the reverse.
- **One validated code path**: onboarding composes `GoalService`/`ActionService`
  rather than re-implementing their rules, for both the human and (in principle) the
  AI caller.
- **Ownership**: every query includes `user_id` in the WHERE clause; not-yours-to-see
  is 404, never 403.
- `ActionCadence.DAILY`-only, `daily_score` NULL-not-zero on zero eligible actions,
  synchronous same-transaction metrics recompute, `Idempotency-Key` required on
  `POST /action-logs` — all untouched.
- **AI mutation discipline**: onboarding added zero mutation tools; the assistant
  still cannot write anything, onboarding or otherwise, outside the existing
  propose-then-confirm flow.
- `AI_PROVIDER=mock` default and no `openai` import at module scope — untouched.

## Risks that remain

1. **Rate limiting is per-process** (pre-existing, not onboarding-introduced) —
   behind multiple replicas the effective limit multiplies. Onboarding is the
   highest-traffic-per-new-user surface, so it's the first place this would bite.
2. **`Goal.title` uniqueness-per-user is still app-level check-then-insert (TOCTOU),
   not a DB constraint** — pre-existing in `GoalService`, inherited by onboarding's
   goal step. The Phase 10 fix closed the *onboarding-profile-state* race
   (`OnboardingProfileRepository.get_for_user_for_update`, a `SELECT ... FOR UPDATE`
   mirroring `AIMutationProposalRepository.get_owned_for_update`); it did not touch
   this separate, shared-component race.
3. **No FK index on `onboarding_profiles.primary_goal_id`** — harmless today (no
   reverse-lookup query exists).
4. **"Skip" on the optional Preferences step makes no network call**, so funnel
   analytics cannot currently distinguish "declined preferences" from "hasn't
   reached that stage yet." Not a bug — skip is genuinely a client-only no-op by
   design — but worth naming so it isn't later mistaken for a tracking gap.
5. **The Phase 10 concurrency fix is verified by code review + precedent, not an
   automated multi-transaction test** — `tests/conftest.py`'s single-session-per-test
   isolation cannot reproduce true concurrent transactions. Low risk given the
   pattern is copied from an already-proven precedent, but worth knowing if that code
   is ever refactored.
6. **Onboarding never gates any other route** (`/dashboard`, `/goals` are reachable
   with onboarding incomplete or untouched) — a deliberate, repeatedly-confirmed
   product decision, not a defect, but explicit here since it means "completed
   onboarding" is not a precondition for anything else in the app today.

## What should NOT be built yet

- No onboarding-completion gate on other routes — the current "optional groundwork,
  not a lock" design is coherent and tested; gating would be a real product decision.
- No AI mutation tool for onboarding (e.g. "let the assistant fill this out for
  you") — the read-only `get_personalization_context` tool is the deliberate ceiling
  for this phase.
- No second event-tracking system — funnel analytics ride entirely on `AuditLog`.
- No frequency picker for onboarding actions — `ActionCadence` is DAILY-only end to
  end, confirmed multiple times across phases.
- No distributed/Redis-backed rate limiter as a reaction to risk #1 — that's a
  whole-app infrastructure decision, not something to bolt onto onboarding alone.
- No new DB constraint for risk #2 without deciding whether it applies retroactively
  to the existing, non-onboarding goal-creation path too — shared-component surgery
  outside one feature's blast radius.

## Suggested next phase

1. Add a DB-level unique constraint (or advisory-lock-backed check) on
   `(user_id, title)` for `Goal` — the one remaining TOCTOU gap this review
   surfaced, correctly left out of onboarding's own scope. Benefits every
   goal-creation path, not just onboarding.
2. Decide, as an explicit product call, whether "declined preferences" should be a
   distinguishable funnel event — if yes, a one-event addition to `PreferencesStep`'s
   skip handler; if no, note the limitation in `database.md`'s funnel section so it
   isn't mis-read as a gap later.
3. Beyond those two, the feature is shippable and well-tested as-is. The natural
   next *product* phase is measuring the funnel data now being collected
   (stage-by-stage drop-off, most common focus-area/challenge categories) before
   deciding what, if anything, about the wizard's five stages needs to change.
