"""Onboarding: profile state, the five guided stages, primary goal + actions, and
completion.

Every write endpoint depends on `OwnedProfile` rather than requiring a client to have
called `POST /onboarding/start` first - a client that PATCHes straight into a stage
still gets (or creates) its own profile, never a stranger's, since `CurrentUser` is
always what resolves it. There is no path from a client-supplied id to someone else's
onboarding state: the profile is looked up by the authenticated user's own id, not by
any id the request supplies.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import CurrentUser, DbSession
from app.models.onboarding_profile import OnboardingProfile
from app.schemas.action import ActionRead
from app.schemas.common import ErrorResponse
from app.schemas.goal import GoalRead
from app.schemas.onboarding import (
    AboutYouUpdate,
    ChallengesUpdate,
    FocusAreasUpdate,
    FutureYouUpdate,
    OnboardingActionsCreate,
    OnboardingActionsRead,
    OnboardingGoalCreate,
    OnboardingGoalRead,
    OnboardingPreferencesUpdate,
    OnboardingStateRead,
)
from app.services.onboarding_service import OnboardingService

router = APIRouter(
    prefix="/onboarding",
    tags=["onboarding"],
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)


def get_onboarding_service(session: DbSession) -> OnboardingService:
    return OnboardingService(session)


ServiceDep = Annotated[OnboardingService, Depends(get_onboarding_service)]


async def get_or_create_profile(user: CurrentUser, service: ServiceDep) -> OnboardingProfile:
    """Resolve the caller's own onboarding profile, creating it on first touch.

    Scoped entirely by `CurrentUser` - there is no path id to substitute, so this
    dependency has nothing analogous to `get_owned_goal`'s ownership check to get
    wrong: a profile is always the authenticated caller's own.
    """
    return await service.get_or_create_profile(user.id)


OwnedProfile = Annotated[OnboardingProfile, Depends(get_or_create_profile)]


async def _state(service: OnboardingService, profile: OnboardingProfile) -> OnboardingStateRead:
    """Assemble the response schema, including the two multi-select child tables.

    Not a plain `model_validate(profile)`: `focus_areas`/`challenges` are not ORM
    relationships on `OnboardingProfile` (see Phase 1's schema notes in
    docs/database.md), so they are fetched and attached explicitly here, the same way
    `goals.py` hand-builds `GoalWithStats.action_count` from a separate query.
    """
    focus_areas = await service.focus_areas.list_for_user(profile.user_id)
    challenges = await service.challenges.list_for_user(profile.user_id)
    return OnboardingStateRead(
        id=profile.id,
        status=profile.status,
        current_stage=profile.current_stage,
        life_stage=profile.life_stage,
        focus_areas=[row.focus_area for row in focus_areas],
        challenges=[row.challenge for row in challenges],
        future_you_statement=profile.future_you_statement,
        pride_statement=profile.pride_statement,
        primary_goal_duration_band=profile.primary_goal_duration_band,
        primary_goal_id=profile.primary_goal_id,
        reflection_time_preference=profile.reflection_time_preference,
        reflection_time_custom=profile.reflection_time_custom,
        motivation_style=profile.motivation_style,
        completed_at=profile.completed_at,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


# --------------------------------------------------------------------------- #
# State
# --------------------------------------------------------------------------- #


@router.get("", response_model=OnboardingStateRead, summary="Get current onboarding state")
async def get_onboarding_state(user: CurrentUser, service: ServiceDep) -> OnboardingStateRead:
    """Read-only. Returns 404 if onboarding has not been started - call
    `POST /onboarding/start` first. Checking state must not itself start onboarding.
    """
    profile = await service.get_profile(user.id)
    return await _state(service, profile)


@router.post("/start", response_model=OnboardingStateRead, summary="Start or resume onboarding")
async def start_onboarding(user: CurrentUser, service: ServiceDep) -> OnboardingStateRead:
    """Idempotent get-or-create: a brand-new account gets a fresh `not_started`
    profile; a returning one gets back exactly the state it left off at, including
    `current_stage` for resume. Safe to call unconditionally on entering the flow.
    """
    profile = await service.get_or_create_profile(user.id)
    return await _state(service, profile)


# --------------------------------------------------------------------------- #
# The five guided stages
# --------------------------------------------------------------------------- #


@router.patch("/about-you", response_model=OnboardingStateRead, summary="Save About You")
async def update_about_you(
    payload: AboutYouUpdate, profile: OwnedProfile, service: ServiceDep
) -> OnboardingStateRead:
    updated = await service.set_life_stage(profile, payload.life_stage)
    return await _state(service, updated)


@router.patch(
    "/focus-areas", response_model=OnboardingStateRead, summary="Save important goal categories"
)
async def update_focus_areas(
    payload: FocusAreasUpdate, profile: OwnedProfile, service: ServiceDep
) -> OnboardingStateRead:
    """Up to 3 selections, no duplicates - enforced in `OnboardingService.set_focus_areas`.

    Replaces the previous selection wholesale, so resubmitting this stage (a refresh,
    "I changed my mind") can never accumulate past the current answer.
    """
    updated = await service.set_focus_areas(profile, payload.focus_areas)
    return await _state(service, updated)


@router.patch("/challenges", response_model=OnboardingStateRead, summary="Save challenges")
async def update_challenges(
    payload: ChallengesUpdate, profile: OwnedProfile, service: ServiceDep
) -> OnboardingStateRead:
    """Up to 3 selections, no duplicates - mirrors `/focus-areas` exactly."""
    updated = await service.set_challenges(profile, payload.challenges)
    return await _state(service, updated)


@router.patch("/future-you", response_model=OnboardingStateRead, summary="Save Future YOU")
async def update_future_you(
    payload: FutureYouUpdate, profile: OwnedProfile, service: ServiceDep
) -> OnboardingStateRead:
    """`future_you_statement` / `pride_statement` are untrusted, user-authored free
    text. They are stored exactly as written here; nothing in this phase sends them to
    the AI layer. When a future phase does, they must be wrapped via
    `app.ai.prompts.wrap_user_text` and never treated as an instruction.
    """
    updated = await service.set_future_you(
        profile, payload.future_you_statement, pride_statement=payload.pride_statement
    )
    return await _state(service, updated)


# --------------------------------------------------------------------------- #
# Goal + actions
# --------------------------------------------------------------------------- #


@router.post("/goal", response_model=OnboardingGoalRead, summary="Create the primary goal")
async def create_onboarding_goal(
    payload: OnboardingGoalCreate,
    user: CurrentUser,
    profile: OwnedProfile,
    service: ServiceDep,
) -> OnboardingGoalRead:
    """Creates the user's one onboarding goal through `GoalService.create_goal` -
    the identical, validated path `POST /goals` uses. Existing goal business rules
    (title uniqueness per user, `MAX_GOALS_PER_USER`) apply unchanged.

    **Idempotent.** A retried request - a refresh, a dropped connection - never
    creates a second goal: once linked, this returns the existing one
    (`created: false`) instead of calling `GoalService.create_goal` again. To change
    the goal afterward, use the existing `PATCH /goals/{goal_id}`.
    """
    goal, created = await service.create_primary_goal(profile, user, payload)
    return OnboardingGoalRead(goal=GoalRead.model_validate(goal), created=created)


@router.post("/actions", response_model=OnboardingActionsRead, summary="Create onboarding actions")
async def create_onboarding_actions(
    payload: OnboardingActionsCreate,
    user: CurrentUser,
    profile: OwnedProfile,
    service: ServiceDep,
) -> OnboardingActionsRead:
    """Creates 3-7 actions on the onboarding goal through `ActionService.create_action`
    - the identical, validated path `POST /goals/{goal_id}/actions` uses. Requires the
    primary goal to already exist.

    **Idempotent.** Once this stage has completed, a retried request returns the
    goal's existing actions (`created: false`) instead of creating more. A request
    that fails partway through the batch leaves nothing behind either way: the whole
    batch and the stage advance share one transaction, committed or rolled back as a
    unit by the `get_db` dependency.
    """
    actions, created = await service.create_onboarding_actions(profile, user, payload.actions)
    return OnboardingActionsRead(
        actions=[ActionRead.model_validate(action) for action in actions], created=created
    )


# --------------------------------------------------------------------------- #
# Optional preferences + completion
# --------------------------------------------------------------------------- #


@router.patch(
    "/preferences", response_model=OnboardingStateRead, summary="Save optional preferences"
)
async def update_preferences(
    payload: OnboardingPreferencesUpdate, profile: OwnedProfile, service: ServiceDep
) -> OnboardingStateRead:
    """Entirely optional - every field may be omitted, and this never blocks
    completion. `reflection_time_custom` is only accepted alongside
    `reflection_time: "custom"`.
    """
    updated = await service.set_preferences(
        profile,
        reflection_time=payload.reflection_time,
        reflection_time_custom=payload.reflection_time_custom,
        motivation_style=payload.motivation_style,
    )
    return await _state(service, updated)


@router.post("/complete", response_model=OnboardingStateRead, summary="Complete onboarding")
async def complete_onboarding(profile: OwnedProfile, service: ServiceDep) -> OnboardingStateRead:
    """Requires the primary goal to exist first. Idempotent: completing an
    already-completed onboarding simply returns the current state unchanged.
    """
    updated = await service.complete(profile)
    return await _state(service, updated)
