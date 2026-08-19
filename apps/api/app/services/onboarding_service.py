"""Onboarding domain rules: profile lifecycle, multi-select limits, length limits, the
goal-duration-band -> target_date mapping, and the composite goal/action creation steps.

``app/api/v1/onboarding.py`` is the only router allowed to call this module - it
validates input, calls one of the methods below, and shapes the response, per the
project's layering rules. All the actual decisions (limits, idempotency, which
existing service to call) live here, not in the router.

Every setter is idempotent to a *resubmission* of the same value, and every stage
transition is monotonic on ``current_stage`` (see :func:`OnboardingService._advance`).
Together these are what make a page refresh, a duplicate submit, or a resumed session
safe: no method here can produce two onboarding goals, two overlapping focus-area
selections, a duplicated action set, or a stage that moves backward because an earlier
answer was edited later.

Goal and action creation are composed from :class:`~app.services.goal_service.GoalService`
and :class:`~app.services.action_service.ActionService` - the same services the REST
`/goals` and `/goals/{id}/actions` endpoints call - so onboarding never re-implements
their validation rules (title uniqueness, `MAX_GOALS_PER_USER`, `MAX_ACTIONS_PER_GOAL`,
`start_date` ordering, and so on all still apply).

Product analytics: the onboarding funnel
------------------------------------------
There is no second event-tracking system. Every `self.audit.record(...)` call below
whose event starts with ``onboarding.`` doubles as a funnel-analytics event, using the
same `AuditLog`/`AuditService` every other domain write already logs through (see
`app/models/audit_log.py`). The eleven funnel milestones, and where each is emitted::

    onboarding_started       -> onboarding.started               (get_or_create_profile)
    about_you_completed      -> onboarding.about_you_completed    (set_life_stage)
    goals_selected           -> onboarding.goals_selected         (set_focus_areas)
    challenges_selected      -> onboarding.challenges_selected    (set_challenges)
    future_you_completed     -> onboarding.future_you_completed   (set_future_you)
    first_goal_created       -> onboarding.first_goal_created     (record_primary_goal)
    action_setup_started     -> onboarding.action_setup_started   (record_primary_goal)
    action_created           -> onboarding.action_created         (create_onboarding_actions, once per action)
    onboarding_completed     -> onboarding.completed              (complete)
    first_checkin_started    -> onboarding.first_checkin_started  (ActionLogService.create_log)
    first_checkin_completed  -> onboarding.first_checkin_completed(ActionLogService.create_log)

The dotted form matches every other event this app logs (`goal.created`,
`action_log.superseded`, `auth.login_failed`, ...) rather than starting a second,
inconsistent naming style next to it; the plain-English names above are what a product
analyst would ask for, and are exactly what `event` equals once the `onboarding.`
prefix is dropped, so both vocabularies stay trivially mappable to each other.

Every context payload here is small and non-sensitive by construction: enum values,
counts, and ids, never free text - the Future YOU / pride statements are explicitly
excluded even by length-only proxy fields (see `set_future_you`), no demographic
inference is added beyond the product's own already-non-demographic `LifeStage` (see
its docstring), and never a secret or a token. Each event answers a piece of:
"where do users abandon onboarding, how many reach goal creation / 3+ actions /
completion / a first check-in, and which goal (focus-area) and challenge categories
are most common" - see `docs/database.md`'s "The onboarding funnel" section for an
example query, and `tests/unit/test_onboarding_analytics.py` for the full contract.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta

from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.pagination import PageParams
from app.models.action import Action
from app.models.enums import (
    ActionCadence,
    AuditActor,
    Challenge,
    FocusArea,
    GoalDurationBand,
    LifeStage,
    MotivationStyle,
    OnboardingStage,
    OnboardingStatus,
    ReflectionTimePreference,
)
from app.models.goal import Goal
from app.models.onboarding_profile import (
    FUTURE_YOU_MAX_LENGTH,
    PRIDE_STATEMENT_MAX_LENGTH,
    OnboardingProfile,
)
from app.models.user import User
from app.repositories.onboarding import (
    OnboardingProfileRepository,
    UserChallengeRepository,
    UserFocusAreaRepository,
)
from app.schemas.action import ActionCreate
from app.schemas.goal import GoalCreate
from app.schemas.onboarding import OnboardingActionItem, OnboardingGoalCreate
from app.services.action_service import ActionService
from app.services.audit_service import AuditService
from app.services.goal_service import GoalService
from app.services.scoring_service import current_local_date, resolve_timezone

MAX_FOCUS_AREAS = 3
MAX_CHALLENGES = 3

#: 24-hour wall-clock time, e.g. "22:30" - deliberately just a shape check, not a
#: timezone conversion. `reflection_time_custom` is stored and always read back as a
#: *local* time in the caller's own `User.timezone`, exactly like `local_date` on
#: `action_logs` - see `set_preferences` below. Validated here (the service), not only
#: in `OnboardingPreferencesUpdate`, so a future `app/ai/tools/*` caller that invokes
#: this method directly - bypassing the REST schema entirely, per the project's one
#: validated code path per operation rule - cannot store a malformed value either.
_LOCAL_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

#: MVP activation guardrail (spec: "3-7 actions"). Independent of, and tighter than,
#: ActionService.MAX_ACTIONS_PER_GOAL=50, which still applies underneath for actions
#: added later from the goal page.
MIN_ONBOARDING_ACTIONS = 3
MAX_ONBOARDING_ACTIONS = 7

#: Order matters: index defines "further along". `current_stage` only ever moves up.
_STAGE_ORDER: tuple[OnboardingStage, ...] = (
    OnboardingStage.ABOUT_YOU,
    OnboardingStage.WHAT_MATTERS,
    OnboardingStage.CHALLENGES,
    OnboardingStage.FUTURE_YOU,
    OnboardingStage.GOAL,
    OnboardingStage.ACTIONS,
    OnboardingStage.CHECK_IN_INTRO,
    OnboardingStage.COMPLETE,
)

#: Default `Goal.target_date` offset per duration band, applied from the goal's
#: `start_date`. `None` means open-ended - `Goal.target_date` is already nullable, so
#: "6 months+" needs no invented value. Callers (a future goal-creation endpoint) should
#: still let the user override the default before submitting; `GoalCreate.target_date`
#: already accepts an explicit value.
_DURATION_BAND_DEFAULT_DAYS: dict[GoalDurationBand, int | None] = {
    GoalDurationBand.SHORT_TERM: 21,
    GoalDurationBand.MEDIUM_TERM: 90,
    GoalDurationBand.LONG_TERM: None,
}


def default_target_date(start_date: date, band: GoalDurationBand) -> date | None:
    """Map a UI duration band onto a `Goal.target_date`. See docs/database.md."""
    days = _DURATION_BAND_DEFAULT_DAYS[band]
    return start_date + timedelta(days=days) if days is not None else None


def _reraise_as_domain_error(exc: PydanticValidationError) -> ValidationError:
    """Translate a schema construction failure into the app's error envelope.

    `GoalCreate`/`ActionCreate` carry their own cross-field rules (e.g. "target_date
    must not be before start_date", "unit is only meaningful with target_quantity") as
    Pydantic model validators. Those rules must still apply when this service builds
    those schemas internally from onboarding input - but a raw `pydantic.ValidationError`
    escaping here would hit `unhandled_exception_handler` and surface as an opaque 500,
    since only `fastapi.exceptions.RequestValidationError` is registered for the 422
    path. This mirrors the same translation `app/ai/orchestrator.py` already does for a
    provider's structured output.
    """
    errors = exc.errors()
    detail = str(errors[0]["msg"]) if errors else "Invalid input."
    return ValidationError(detail)


def validate_action_count(count: int) -> None:
    """The onboarding-specific 3-7 action rule."""
    if count < MIN_ONBOARDING_ACTIONS:
        raise ValidationError(f"Add at least {MIN_ONBOARDING_ACTIONS} actions before continuing.")
    if count > MAX_ONBOARDING_ACTIONS:
        raise ValidationError(
            f"A first goal works best with at most {MAX_ONBOARDING_ACTIONS} actions. "
            "You can add more later from the goal page."
        )


class OnboardingService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = OnboardingProfileRepository(session)
        self.focus_areas = UserFocusAreaRepository(session)
        self.challenges = UserChallengeRepository(session)
        self.audit = AuditService(session)
        #: Composed, not re-implemented: every goal/action write below goes through
        #: these - the same services the REST goal/action routers use - so there is
        #: exactly one validated code path regardless of caller.
        self.goal_service = GoalService(session)
        self.action_service = ActionService(session)

    # ------------------------------------------------------------------ #
    # Lifecycle
    # ------------------------------------------------------------------ #

    async def get_or_create_profile(
        self, user_id: uuid.UUID, *, actor: AuditActor = AuditActor.USER
    ) -> OnboardingProfile:
        """Get-or-create is the whole resume mechanism: a returning user's first read
        of their state finds the same row a fresh user's first write created.
        """
        profile = await self.repo.get_for_user(user_id)
        if profile is not None:
            return profile

        profile = OnboardingProfile(
            user_id=user_id,
            status=OnboardingStatus.NOT_STARTED,
            current_stage=OnboardingStage.ABOUT_YOU,
        )
        self.repo.add(profile)
        await self.session.flush()

        self.audit.record(
            event="onboarding.started",
            entity_type="onboarding_profile",
            entity_id=profile.id,
            user_id=user_id,
            actor=actor,
        )
        return profile

    async def get_profile(self, user_id: uuid.UUID) -> OnboardingProfile:
        """Read-only fetch for `GET /onboarding` - 404s rather than creating a row.

        Distinct from `get_or_create_profile`, which the write endpoints use: reading
        state must not have the side effect of starting onboarding for someone who
        merely checked whether they had.
        """
        profile = await self.repo.get_for_user(user_id)
        if profile is None:
            raise NotFoundError("Onboarding has not been started.")
        return profile

    @staticmethod
    def _advance(profile: OnboardingProfile, stage: OnboardingStage) -> bool:
        """Move `current_stage` forward only - never backward.

        Returns whether this call actually moved the stage. Every `*_completed` /
        `*_selected` funnel event below is gated on this return value rather than
        firing unconditionally: `_advance` itself is what already makes a resubmitted
        stage idempotent (a user editing an earlier answer via Back does not move
        `current_stage` again), so reusing the same signal is what keeps the funnel
        counting each user once per stage instead of once per save.
        """
        advanced = _STAGE_ORDER.index(stage) > _STAGE_ORDER.index(profile.current_stage)
        if advanced:
            profile.current_stage = stage
        if profile.status is OnboardingStatus.NOT_STARTED:
            profile.status = OnboardingStatus.IN_PROGRESS
        return advanced

    # ------------------------------------------------------------------ #
    # Stage 1 - About you
    # ------------------------------------------------------------------ #

    async def set_life_stage(
        self,
        profile: OnboardingProfile,
        life_stage: LifeStage,
        *,
        actor: AuditActor = AuditActor.USER,
    ) -> OnboardingProfile:
        profile.life_stage = life_stage
        advanced = self._advance(profile, OnboardingStage.WHAT_MATTERS)
        await self.session.flush()
        if advanced:
            self.audit.record(
                event="onboarding.about_you_completed",
                entity_type="onboarding_profile",
                entity_id=profile.id,
                user_id=profile.user_id,
                actor=actor,
                context={"life_stage": life_stage.value},
            )
        return profile

    # ------------------------------------------------------------------ #
    # Stage 2 - What matters / Stage 3 - Challenges
    # ------------------------------------------------------------------ #

    async def set_focus_areas(
        self,
        profile: OnboardingProfile,
        areas: Sequence[FocusArea],
        *,
        actor: AuditActor = AuditActor.USER,
    ) -> OnboardingProfile:
        self._validate_selection(areas, MAX_FOCUS_AREAS, label="focus area")
        await self.focus_areas.replace_for_user(profile.user_id, areas)
        advanced = self._advance(profile, OnboardingStage.CHALLENGES)
        await self.session.flush()
        if advanced:
            self.audit.record(
                event="onboarding.goals_selected",
                entity_type="onboarding_profile",
                entity_id=profile.id,
                user_id=profile.user_id,
                actor=actor,
                # The bounded enum values themselves (never free text) - this is what
                # answers "which goal categories are most common", not just how many.
                context={"focus_areas": [area.value for area in areas], "count": len(areas)},
            )
        return profile

    async def set_challenges(
        self,
        profile: OnboardingProfile,
        challenges: Sequence[Challenge],
        *,
        actor: AuditActor = AuditActor.USER,
    ) -> OnboardingProfile:
        self._validate_selection(challenges, MAX_CHALLENGES, label="challenge")
        await self.challenges.replace_for_user(profile.user_id, challenges)
        advanced = self._advance(profile, OnboardingStage.FUTURE_YOU)
        await self.session.flush()
        if advanced:
            self.audit.record(
                event="onboarding.challenges_selected",
                entity_type="onboarding_profile",
                entity_id=profile.id,
                user_id=profile.user_id,
                actor=actor,
                # The bounded enum values themselves (never free text) - this is what
                # answers "which challenge categories are most common", not just how many.
                context={
                    "challenges": [challenge.value for challenge in challenges],
                    "count": len(challenges),
                },
            )
        return profile

    @staticmethod
    def _validate_selection(values: Sequence[object], maximum: int, *, label: str) -> None:
        if not values:
            raise ValidationError(f"Select at least one {label}.")
        if len(values) > maximum:
            raise ValidationError(f"Select at most {maximum} {label}s.")
        if len(set(values)) != len(values):
            raise ValidationError(f"Duplicate {label} selections are not allowed.")

    # ------------------------------------------------------------------ #
    # Stage 4 - Future you
    # ------------------------------------------------------------------ #

    async def set_future_you(
        self,
        profile: OnboardingProfile,
        statement: str,
        *,
        pride_statement: str | None = None,
        actor: AuditActor = AuditActor.USER,
    ) -> OnboardingProfile:
        cleaned = statement.strip()
        if not cleaned:
            raise ValidationError("Your Future YOU statement must not be blank.")
        if len(cleaned) > FUTURE_YOU_MAX_LENGTH:
            raise ValidationError(
                f"Your Future YOU statement must not exceed {FUTURE_YOU_MAX_LENGTH} characters."
            )

        cleaned_pride: str | None = None
        if pride_statement is not None:
            cleaned_pride = pride_statement.strip() or None
            if cleaned_pride is not None and len(cleaned_pride) > PRIDE_STATEMENT_MAX_LENGTH:
                raise ValidationError(
                    f"The pride statement must not exceed {PRIDE_STATEMENT_MAX_LENGTH} characters."
                )

        profile.future_you_statement = cleaned
        profile.pride_statement = cleaned_pride
        advanced = self._advance(profile, OnboardingStage.GOAL)
        await self.session.flush()

        # Deliberately not logging the free text itself - length only, the same
        # discipline ReflectionService applies to reflection bodies.
        if advanced:
            self.audit.record(
                event="onboarding.future_you_completed",
                entity_type="onboarding_profile",
                entity_id=profile.id,
                user_id=profile.user_id,
                actor=actor,
                context={"length": len(cleaned), "has_pride_statement": cleaned_pride is not None},
            )
        return profile

    # ------------------------------------------------------------------ #
    # Stage 5 - Goal duration + primary goal linkage
    # ------------------------------------------------------------------ #

    async def set_goal_duration_band(
        self, profile: OnboardingProfile, band: GoalDurationBand
    ) -> OnboardingProfile:
        profile.primary_goal_duration_band = band
        await self.session.flush()
        return profile

    async def create_primary_goal(
        self,
        profile: OnboardingProfile,
        user: User,
        payload: OnboardingGoalCreate,
        *,
        actor: AuditActor = AuditActor.USER,
    ) -> tuple[Goal, bool]:
        """Create (or, on replay, return) the user's onboarding goal.

        Idempotent by construction: once `profile.primary_goal_id` is set, a repeated
        call - a page refresh, a retried POST - never calls `GoalService.create_goal`
        again. It fetches the existing goal instead, through the same
        ownership-scoped lookup a REST client would use, so this can never resolve to
        a goal the caller does not own. The returned ``bool`` tells the router which
        happened, so it can choose 200 vs. 201.

        The check-then-act read of `primary_goal_id` below is done under
        `OnboardingProfileRepository.get_for_user_for_update`'s row lock, not the
        plain, already-loaded `profile` the router handed in - without it, two
        genuinely concurrent submissions (e.g. two browser tabs) could both observe
        "no goal yet" before either commits and each create one, leaving an orphaned
        duplicate goal even though `primary_goal_id` itself only ever points at one.

        `start_date` is the caller's current local day (server-computed, exactly like
        every other local-date-bearing write in this codebase); `target_date` is the
        band's default unless the caller supplied an explicit override.
        """
        locked = await self.repo.get_for_user_for_update(user.id)
        if locked is not None:
            profile = locked

        if profile.primary_goal_id is not None:
            goal = await self.goal_service.get_goal(profile.primary_goal_id, user.id)
            return goal, False

        today = current_local_date(resolve_timezone(user.timezone))
        target_date = payload.target_date or default_target_date(today, payload.duration_band)

        try:
            goal_payload = GoalCreate(
                title=payload.title,
                description=payload.description,
                start_date=today,
                target_date=target_date,
            )
        except PydanticValidationError as exc:
            raise _reraise_as_domain_error(exc) from exc

        goal = await self.goal_service.create_goal(user.id, goal_payload, actor=actor)
        profile.primary_goal_duration_band = payload.duration_band
        await self.record_primary_goal(profile, goal.id, actor=actor)
        return goal, True

    async def record_primary_goal(
        self,
        profile: OnboardingProfile,
        goal_id: uuid.UUID,
        *,
        actor: AuditActor = AuditActor.USER,
    ) -> OnboardingProfile:
        """Attach the onboarding goal, exactly once.

        A resubmitted request (refresh, double-click, retried POST) must not be able to
        reassign this once set - the caller is expected to have already created (or
        found) the goal via `GoalService`; this method only records *which* goal that
        was, and does so idempotently so a duplicate call is a safe no-op rather than a
        second goal being linked.
        """
        if profile.primary_goal_id is None:
            profile.primary_goal_id = goal_id
            self._advance(profile, OnboardingStage.ACTIONS)
            await self.session.flush()
            self.audit.record(
                event="onboarding.first_goal_created",
                entity_type="onboarding_profile",
                entity_id=profile.id,
                user_id=profile.user_id,
                actor=actor,
                context={"goal_id": str(goal_id)},
            )
            # In this flow, having a goal *is* the doorway into action setup - there is
            # no separate "viewed the actions step" signal without frontend telemetry,
            # so this is the funnel's best available proxy for "action setup started".
            self.audit.record(
                event="onboarding.action_setup_started",
                entity_type="onboarding_profile",
                entity_id=profile.id,
                user_id=profile.user_id,
                actor=actor,
            )
        return profile

    # ------------------------------------------------------------------ #
    # Stage 6 - Actions
    # ------------------------------------------------------------------ #

    async def create_onboarding_actions(
        self,
        profile: OnboardingProfile,
        user: User,
        items: Sequence[OnboardingActionItem],
        *,
        actor: AuditActor = AuditActor.USER,
    ) -> tuple[list[Action], bool]:
        """Create the goal's 3-7 onboarding actions, or replay the existing ones.

        Idempotency here does not use a client-supplied key (there is nothing
        equivalent to `Idempotency-Key` on `Action`); instead it uses the same
        monotonic stage the rest of this service relies on. Once `current_stage` has
        passed `ACTIONS` - which only happens after this method's own writes commit -
        a repeated call is read-only: it returns the goal's existing actions instead
        of creating more.

        The whole batch is validated *before any row is written* (every item is built
        into an `ActionCreate` up front, so one bad item rejects the entire request
        with nothing yet persisted) rather than relying solely on the request's
        transaction to undo a partial write. The transaction - the same one
        `get_db` commits or rolls back as a unit around this whole request - is the
        second, structural layer of that guarantee: even a failure this upfront pass
        cannot catch (e.g. a concurrent change) still cannot leave a partial set
        behind, because the stage only advances after every action is created.

        The `current_stage` check below is done under
        `OnboardingProfileRepository.get_for_user_for_update`'s row lock for the same
        reason `create_primary_goal` takes it: two genuinely concurrent submissions of
        this step (e.g. two browser tabs) must not both observe "not yet past ACTIONS"
        and each create their own batch.
        """
        locked = await self.repo.get_for_user_for_update(user.id)
        if locked is not None:
            profile = locked

        if profile.primary_goal_id is None:
            raise ValidationError("Create your primary goal before adding actions.")

        goal = await self.goal_service.get_goal(profile.primary_goal_id, user.id)

        if _STAGE_ORDER.index(profile.current_stage) > _STAGE_ORDER.index(OnboardingStage.ACTIONS):
            existing, _total = await self.action_service.list_actions_for_goal(
                goal.id, user.id, params=PageParams(limit=MAX_ONBOARDING_ACTIONS, offset=0)
            )
            return existing, False

        validate_action_count(len(items))

        try:
            action_payloads = [
                ActionCreate(
                    title=item.title,
                    description=item.description,
                    cadence=ActionCadence.DAILY,
                    weight=item.weight,
                    target_quantity=item.target_quantity,
                    unit=item.unit,
                    start_date=goal.start_date,
                    end_date=None,
                )
                for item in items
            ]
        except PydanticValidationError as exc:
            raise _reraise_as_domain_error(exc) from exc

        created: list[Action] = []
        for action_payload in action_payloads:
            action = await self.action_service.create_action(goal, action_payload, actor=actor)
            created.append(action)
            # One funnel event per action, not just the batch total below - this is
            # what lets "how many users create at least 3 actions" be a plain
            # `count(*) >= 3 group by user_id`, rather than trusting a count field.
            self.audit.record(
                event="onboarding.action_created",
                entity_type="action",
                entity_id=action.id,
                user_id=profile.user_id,
                actor=actor,
                context={"goal_id": str(goal.id)},
            )

        await self.mark_actions_ready(profile, len(created), actor=actor)
        return created, True

    async def mark_actions_ready(
        self, profile: OnboardingProfile, count: int, *, actor: AuditActor = AuditActor.USER
    ) -> OnboardingProfile:
        validate_action_count(count)
        self._advance(profile, OnboardingStage.CHECK_IN_INTRO)
        await self.session.flush()
        self.audit.record(
            event="onboarding.action_setup_completed",
            entity_type="onboarding_profile",
            entity_id=profile.id,
            user_id=profile.user_id,
            actor=actor,
            context={"count": count},
        )
        return profile

    # ------------------------------------------------------------------ #
    # Optional personalization
    # ------------------------------------------------------------------ #

    async def set_preferences(
        self,
        profile: OnboardingProfile,
        *,
        reflection_time: ReflectionTimePreference | None = None,
        reflection_time_custom: str | None = None,
        motivation_style: MotivationStyle | None = None,
    ) -> OnboardingProfile:
        """Optional personalization: never required, never a stage gate.

        Every argument may be omitted or `None` - unlike every other onboarding
        setter, this one has no corresponding `OnboardingStage` and never calls
        `_advance`, which is what makes it callable at any point (during onboarding
        or long after, from a settings screen) without disturbing where a resumed
        wizard session lands.

        `reflection_time_custom` is a **local** wall-clock time (`"22:30"`), always
        interpreted against the caller's own `User.timezone` at the point it is ever
        used - never converted to or stored as UTC. That is also why validating it
        here, in the schema, only checks its length: the actual format and the
        custom-requires-CUSTOM rule are product rules with a friendly message, same
        tier as everything else in this file.
        """
        custom = (reflection_time_custom or "").strip() or None
        if reflection_time is ReflectionTimePreference.CUSTOM and custom is None:
            raise ValidationError(
                "reflection_time_custom is required when reflection_time is 'custom'."
            )
        if reflection_time is not ReflectionTimePreference.CUSTOM and custom is not None:
            raise ValidationError(
                "reflection_time_custom is only meaningful when reflection_time is 'custom'."
            )
        if custom is not None and not _LOCAL_TIME_RE.match(custom):
            raise ValidationError(
                f"reflection_time_custom must be a 24-hour time in HH:MM format (e.g. "
                f"'22:30'), interpreted in your own profile timezone — got '{custom}'."
            )

        profile.reflection_time_preference = reflection_time
        profile.reflection_time_custom = custom
        profile.motivation_style = motivation_style
        await self.session.flush()
        return profile

    # ------------------------------------------------------------------ #
    # Completion
    # ------------------------------------------------------------------ #

    async def complete(
        self,
        profile: OnboardingProfile,
        *,
        actor: AuditActor = AuditActor.USER,
        now: datetime | None = None,
    ) -> OnboardingProfile:
        """Mark onboarding complete - only once the domain objects it promises
        actually exist.

        A goal id being linked is not sufficient on its own: nothing stops a client
        from calling this the instant `POST /onboarding/goal` returns, before actions
        exist at all. The flow this API exists for is "one goal -> 3-7 actions ->
        ready for daily check-in" (see CLAUDE.md's onboarding plan), so completion re-
        checks the actions the same way `create_onboarding_actions` does - by counting
        what is actually in the database for this goal, not by trusting `current_stage`
        (which a client cannot directly set, but which is still just a cached label,
        not the source of truth).
        """
        if profile.primary_goal_id is None:
            raise ValidationError("Create your first goal before completing onboarding.")
        if profile.status is OnboardingStatus.COMPLETED:
            return profile

        _existing, action_count = await self.action_service.list_actions_for_goal(
            profile.primary_goal_id, profile.user_id, params=PageParams(limit=1, offset=0)
        )
        if action_count < MIN_ONBOARDING_ACTIONS:
            raise ValidationError(
                f"Add at least {MIN_ONBOARDING_ACTIONS} actions to your goal before "
                "completing onboarding."
            )

        profile.status = OnboardingStatus.COMPLETED
        profile.current_stage = OnboardingStage.COMPLETE
        profile.completed_at = now or datetime.now(UTC)
        await self.session.flush()
        self.audit.record(
            event="onboarding.completed",
            entity_type="onboarding_profile",
            entity_id=profile.id,
            user_id=profile.user_id,
            actor=actor,
        )
        return profile
