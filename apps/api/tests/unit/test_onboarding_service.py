"""OnboardingService: stage transitions, selection limits, length limits, duration
mapping, action-count limits, and duplicate-submission safety - including the
composite goal/action creation methods the router in app/api/v1/onboarding.py calls.

Uses a real database session (the service writes through repositories backed by real
constraints), exercised directly rather than through HTTP; tests/integration/
test_onboarding_api.py covers the same guarantees at the HTTP boundary.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.pagination import PageParams
from app.models.enums import (
    Challenge,
    FocusArea,
    GoalDurationBand,
    LifeStage,
    MotivationStyle,
    OnboardingStage,
    OnboardingStatus,
    ReflectionTimePreference,
)
from app.models.onboarding_profile import OnboardingProfile
from app.models.user import User
from app.schemas.onboarding import OnboardingActionItem, OnboardingGoalCreate
from app.services.onboarding_service import (
    MAX_CHALLENGES,
    MAX_FOCUS_AREAS,
    MAX_ONBOARDING_ACTIONS,
    MIN_ONBOARDING_ACTIONS,
    OnboardingService,
    default_target_date,
    validate_action_count,
)
from tests.conftest import create_action, create_goal, create_user

pytestmark = pytest.mark.integration


# --------------------------------------------------------------------------- #
# Lifecycle / resume
# --------------------------------------------------------------------------- #


async def test_get_or_create_profile_starts_not_started(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)

    profile = await service.get_or_create_profile(user.id)

    assert profile.status is OnboardingStatus.NOT_STARTED
    assert profile.current_stage is OnboardingStage.ABOUT_YOU


async def test_get_or_create_profile_is_idempotent(db_session: AsyncSession) -> None:
    """Repeated calls (a resumed session, a page refresh) must return the same row,
    never create a second one - `onboarding_profiles` has no other way to prevent that
    besides this get-or-create check backed by the DB's own UNIQUE(user_id).
    """
    user = await create_user(db_session)
    service = OnboardingService(db_session)

    first = await service.get_or_create_profile(user.id)
    second = await service.get_or_create_profile(user.id)

    assert first.id == second.id


# --------------------------------------------------------------------------- #
# Stage 1 - about you
# --------------------------------------------------------------------------- #


async def test_set_life_stage_advances_to_what_matters(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    updated = await service.set_life_stage(profile, LifeStage.PROFESSIONAL)

    assert updated.life_stage is LifeStage.PROFESSIONAL
    assert updated.current_stage is OnboardingStage.WHAT_MATTERS
    assert updated.status is OnboardingStatus.IN_PROGRESS


# --------------------------------------------------------------------------- #
# Stages 2 & 3 - multi-select limits
# --------------------------------------------------------------------------- #


async def test_set_focus_areas_accepts_up_to_the_maximum(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    areas = [
        FocusArea.HEALTH_FITNESS,
        FocusArea.CAREER_GROWTH,
        FocusArea.DISCIPLINE_TIME_MANAGEMENT,
    ]
    assert len(areas) == MAX_FOCUS_AREAS

    updated = await service.set_focus_areas(profile, areas)
    assert updated.current_stage is OnboardingStage.CHALLENGES


async def test_set_focus_areas_rejects_more_than_the_maximum(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    too_many = [
        FocusArea.HEALTH_FITNESS,
        FocusArea.CAREER_GROWTH,
        FocusArea.DISCIPLINE_TIME_MANAGEMENT,
        FocusArea.FINANCE,
    ]
    with pytest.raises(ValidationError, match="at most"):
        await service.set_focus_areas(profile, too_many)


async def test_set_focus_areas_rejects_empty_selection(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    with pytest.raises(ValidationError, match="at least one"):
        await service.set_focus_areas(profile, [])


async def test_set_focus_areas_rejects_duplicates_in_the_payload(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    with pytest.raises(ValidationError, match="Duplicate"):
        await service.set_focus_areas(profile, [FocusArea.HEALTH_FITNESS, FocusArea.HEALTH_FITNESS])


async def test_set_focus_areas_replaces_the_previous_selection(db_session: AsyncSession) -> None:
    """Editing a selection later must replace it wholesale, not append - otherwise a
    second submission of the same stage would silently exceed the max-3 rule.
    """
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    await service.set_focus_areas(profile, [FocusArea.HEALTH_FITNESS, FocusArea.FINANCE])
    await service.set_focus_areas(profile, [FocusArea.CAREER_GROWTH])

    current = await service.focus_areas.list_for_user(user.id)
    assert [row.focus_area for row in current] == [FocusArea.CAREER_GROWTH]


async def test_editing_an_earlier_stage_does_not_regress_current_stage(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    await service.set_focus_areas(profile, [FocusArea.HEALTH_FITNESS])
    await service.set_challenges(profile, [Challenge.PROCRASTINATION])
    assert profile.current_stage is OnboardingStage.FUTURE_YOU

    # The user goes back and edits Stage 2 again.
    await service.set_focus_areas(profile, [FocusArea.CAREER_GROWTH])

    assert profile.current_stage is OnboardingStage.FUTURE_YOU


async def test_set_challenges_accepts_up_to_the_maximum(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    challenges = [Challenge.PROCRASTINATION, Challenge.DISTRACTION, Challenge.NO_TRACKING]
    assert len(challenges) == MAX_CHALLENGES

    updated = await service.set_challenges(profile, challenges)
    assert updated.current_stage is OnboardingStage.FUTURE_YOU


# --------------------------------------------------------------------------- #
# Stage 4 - future you
# --------------------------------------------------------------------------- #


async def test_set_future_you_rejects_blank_statement(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    with pytest.raises(ValidationError, match="blank"):
        await service.set_future_you(profile, "   ")


async def test_set_future_you_rejects_statement_over_length(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    with pytest.raises(ValidationError, match="2000"):
        await service.set_future_you(profile, "x" * 2001)


async def test_set_future_you_rejects_pride_statement_over_length(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    with pytest.raises(ValidationError, match="1000"):
        await service.set_future_you(
            profile, "A disciplined future me.", pride_statement="x" * 1001
        )


async def test_set_future_you_strips_whitespace_and_advances_stage(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    updated = await service.set_future_you(profile, "  A disciplined future me.  ")

    assert updated.future_you_statement == "A disciplined future me."
    assert updated.current_stage is OnboardingStage.GOAL


async def test_set_future_you_blank_pride_statement_is_stored_as_none(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    updated = await service.set_future_you(profile, "Future me.", pride_statement="   ")
    assert updated.pride_statement is None


# --------------------------------------------------------------------------- #
# Stage 5 - goal duration mapping + primary goal linkage
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("band", "expected_days"),
    [
        (GoalDurationBand.SHORT_TERM, 21),
        (GoalDurationBand.MEDIUM_TERM, 90),
    ],
)
async def test_default_target_date_offsets_from_start_date(
    band: GoalDurationBand, expected_days: int
) -> None:
    start = date(2026, 1, 1)
    assert default_target_date(start, band) == start + timedelta(days=expected_days)


async def test_default_target_date_is_open_ended_for_long_term() -> None:
    assert default_target_date(date(2026, 1, 1), GoalDurationBand.LONG_TERM) is None


async def test_record_primary_goal_is_idempotent(db_session: AsyncSession) -> None:
    """A resubmitted request must not be able to reassign the onboarding goal - this is
    the safeguard that keeps a page refresh from linking (or silently swapping) a
    second `GoalService.create_goal` result onto the same profile.
    """
    user = await create_user(db_session)
    goal = await create_goal(db_session, user)
    other_goal = await create_goal(db_session, user)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    first = await service.record_primary_goal(profile, goal.id)
    assert first.current_stage is OnboardingStage.ACTIONS

    second = await service.record_primary_goal(profile, other_goal.id)
    assert second.primary_goal_id == goal.id  # unchanged


# --------------------------------------------------------------------------- #
# Stage 6 - actions
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("count", [MIN_ONBOARDING_ACTIONS, MAX_ONBOARDING_ACTIONS])
def test_validate_action_count_accepts_the_boundary(count: int) -> None:
    validate_action_count(count)  # must not raise


@pytest.mark.parametrize("count", [0, 1, 2])
def test_validate_action_count_rejects_too_few(count: int) -> None:
    with pytest.raises(ValidationError, match="at least"):
        validate_action_count(count)


@pytest.mark.parametrize("count", [8, 25])
def test_validate_action_count_rejects_too_many(count: int) -> None:
    with pytest.raises(ValidationError, match="at most"):
        validate_action_count(count)


async def test_mark_actions_ready_rejects_out_of_range_count(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    with pytest.raises(ValidationError):
        await service.mark_actions_ready(profile, 1)
    assert profile.current_stage is not OnboardingStage.CHECK_IN_INTRO


async def test_mark_actions_ready_advances_stage(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    updated = await service.mark_actions_ready(profile, 5)
    assert updated.current_stage is OnboardingStage.CHECK_IN_INTRO


# --------------------------------------------------------------------------- #
# Optional preferences
# --------------------------------------------------------------------------- #


async def test_set_preferences_requires_custom_time_when_preference_is_custom(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    with pytest.raises(ValidationError, match="required"):
        await service.set_preferences(profile, reflection_time=ReflectionTimePreference.CUSTOM)


async def test_set_preferences_rejects_custom_time_without_custom_preference(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    with pytest.raises(ValidationError, match="only meaningful"):
        await service.set_preferences(
            profile,
            reflection_time=ReflectionTimePreference.EVENING,
            reflection_time_custom="22:30",
        )


async def test_set_preferences_accepts_a_fully_optional_call(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    updated = await service.set_preferences(profile, motivation_style=MotivationStyle.DIRECT)
    assert updated.motivation_style is MotivationStyle.DIRECT
    assert updated.reflection_time_preference is None


async def test_set_preferences_accepts_custom_with_a_time(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    updated = await service.set_preferences(
        profile,
        reflection_time=ReflectionTimePreference.CUSTOM,
        reflection_time_custom="  22:30  ",
    )
    assert updated.reflection_time_custom == "22:30"


@pytest.mark.parametrize(
    "malformed",
    ["10pm", "22:5", "9:30", "22:60", "24:00", "22-30", "", "  "],
)
async def test_set_preferences_rejects_a_malformed_custom_time(
    db_session: AsyncSession, malformed: str
) -> None:
    """A blank/whitespace-only value is caught by the "required when CUSTOM" rule;
    every other case here is caught by the HH:MM shape check."""
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    with pytest.raises(ValidationError):
        await service.set_preferences(
            profile,
            reflection_time=ReflectionTimePreference.CUSTOM,
            reflection_time_custom=malformed,
        )


async def test_set_preferences_never_advances_current_stage(db_session: AsyncSession) -> None:
    """Preferences have no `OnboardingStage` of their own and must never gate or move
    onboarding completion - unlike every required stage's setter."""
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)
    stage_before = profile.current_stage

    updated = await service.set_preferences(
        profile,
        reflection_time=ReflectionTimePreference.EVENING,
        motivation_style=MotivationStyle.GENTLE,
    )

    assert updated.current_stage is stage_before
    assert updated.status is OnboardingStatus.NOT_STARTED


async def test_set_preferences_custom_time_is_independent_of_user_timezone(
    db_session: AsyncSession,
) -> None:
    """`reflection_time_custom` is a local wall-clock string, not a UTC instant - it
    must not shift, be reinterpreted, or be invalidated when the owning user's
    timezone changes later, exactly like `action_logs.local_date` is frozen at write
    time. See `OnboardingProfile.reflection_time_custom`."""
    user = await create_user(db_session, timezone="America/New_York")
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    await service.set_preferences(
        profile,
        reflection_time=ReflectionTimePreference.CUSTOM,
        reflection_time_custom="22:30",
    )

    user.timezone = "Asia/Kolkata"
    await db_session.flush()
    await db_session.refresh(profile)

    assert profile.reflection_time_custom == "22:30"
    assert profile.reflection_time_preference is ReflectionTimePreference.CUSTOM


async def test_set_preferences_editable_after_onboarding_completed(
    db_session: AsyncSession,
) -> None:
    """Preferences stay editable long after onboarding is done - "editable later"
    is not a separate mechanism, just the same optional call made again."""
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)
    profile.status = OnboardingStatus.COMPLETED
    await db_session.flush()

    updated = await service.set_preferences(profile, motivation_style=MotivationStyle.DATA_DRIVEN)

    assert updated.motivation_style is MotivationStyle.DATA_DRIVEN
    assert updated.status is OnboardingStatus.COMPLETED


# --------------------------------------------------------------------------- #
# Completion
# --------------------------------------------------------------------------- #


async def test_complete_requires_a_primary_goal(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    with pytest.raises(ValidationError, match="goal"):
        await service.complete(profile)


async def test_complete_requires_actions_to_actually_exist(db_session: AsyncSession) -> None:
    """A linked `primary_goal_id` alone is not enough - see `OnboardingService.complete`.

    This is the guarantee Phase 4 is about: onboarding must not report COMPLETED while
    the domain objects it promises (a goal with 3-7 real actions) do not all exist yet.
    """
    user = await create_user(db_session)
    goal = await create_goal(db_session, user)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)
    await service.record_primary_goal(profile, goal.id)

    with pytest.raises(ValidationError, match="at least"):
        await service.complete(profile)
    assert profile.status is not OnboardingStatus.COMPLETED


async def test_complete_requires_the_minimum_action_count(db_session: AsyncSession) -> None:
    """Two actions is not enough either - the same 3-7 rule applies here as at creation."""
    user = await create_user(db_session)
    goal = await create_goal(db_session, user)
    await create_action(db_session, goal)
    await create_action(db_session, goal)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)
    await service.record_primary_goal(profile, goal.id)

    with pytest.raises(ValidationError, match="at least"):
        await service.complete(profile)


async def test_complete_sets_status_and_timestamp(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    goal = await create_goal(db_session, user)
    for _ in range(3):
        await create_action(db_session, goal)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)
    await service.record_primary_goal(profile, goal.id)

    updated = await service.complete(profile)

    assert updated.status is OnboardingStatus.COMPLETED
    assert updated.current_stage is OnboardingStage.COMPLETE
    assert updated.completed_at is not None


async def test_complete_is_idempotent(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    goal = await create_goal(db_session, user)
    for _ in range(3):
        await create_action(db_session, goal)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)
    await service.record_primary_goal(profile, goal.id)

    first = await service.complete(profile)
    second = await service.complete(profile)

    assert first.completed_at == second.completed_at


async def test_complete_after_full_flow_succeeds(db_session: AsyncSession) -> None:
    """End-to-end at the service layer: goal -> 3-7 actions -> ready to complete."""
    user = await create_user(db_session)
    service, profile = await _profile_with_goal(db_session, user)
    items = [OnboardingActionItem(title=f"Action {i}") for i in range(4)]
    await service.create_onboarding_actions(profile, user, items)

    updated = await service.complete(profile)
    assert updated.status is OnboardingStatus.COMPLETED


# --------------------------------------------------------------------------- #
# get_profile (read-only fetch, no side effect)
# --------------------------------------------------------------------------- #


async def test_get_profile_raises_not_found_before_starting(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)

    with pytest.raises(NotFoundError):
        await service.get_profile(user.id)


async def test_get_profile_does_not_create_a_row(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)

    with pytest.raises(NotFoundError):
        await service.get_profile(user.id)

    # A second call still 404s - the failed read above must not have created a profile.
    with pytest.raises(NotFoundError):
        await service.get_profile(user.id)


async def test_get_profile_returns_an_existing_one(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    created = await service.get_or_create_profile(user.id)

    fetched = await service.get_profile(user.id)
    assert fetched.id == created.id


# --------------------------------------------------------------------------- #
# create_primary_goal (composed with GoalService)
# --------------------------------------------------------------------------- #


async def test_create_primary_goal_creates_and_links_a_goal(db_session: AsyncSession) -> None:
    user = await create_user(db_session, timezone="UTC")
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    goal, created = await service.create_primary_goal(
        profile,
        user,
        OnboardingGoalCreate(
            title="Become better at AI", duration_band=GoalDurationBand.MEDIUM_TERM
        ),
    )

    assert created is True
    assert goal.title == "Become better at AI"
    assert goal.target_date == goal.start_date + timedelta(days=90)
    assert profile.primary_goal_id == goal.id
    assert profile.primary_goal_duration_band is GoalDurationBand.MEDIUM_TERM
    assert profile.current_stage is OnboardingStage.ACTIONS


async def test_create_primary_goal_long_term_has_no_target_date(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    goal, _created = await service.create_primary_goal(
        profile,
        user,
        OnboardingGoalCreate(title="Build my business", duration_band=GoalDurationBand.LONG_TERM),
    )
    assert goal.target_date is None


async def test_create_primary_goal_honours_an_explicit_target_date(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)
    override = date(2099, 1, 1)

    goal, _created = await service.create_primary_goal(
        profile,
        user,
        OnboardingGoalCreate(
            title="Exercise consistently",
            duration_band=GoalDurationBand.SHORT_TERM,
            target_date=override,
        ),
    )
    assert goal.target_date == override


async def test_create_primary_goal_is_idempotent_on_retry(db_session: AsyncSession) -> None:
    """The critical duplicate-submission guarantee, at the service layer."""
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    first, first_created = await service.create_primary_goal(
        profile,
        user,
        OnboardingGoalCreate(title="My goal", duration_band=GoalDurationBand.SHORT_TERM),
    )
    assert first_created is True

    second, second_created = await service.create_primary_goal(
        profile,
        user,
        OnboardingGoalCreate(
            title="A totally different title", duration_band=GoalDurationBand.LONG_TERM
        ),
    )
    assert second_created is False
    assert second.id == first.id
    assert second.title == "My goal"  # the retried payload never overwrote it


async def test_create_primary_goal_translates_invalid_combination_to_validation_error(
    db_session: AsyncSession,
) -> None:
    """A `GoalCreate` model-validator failure (target_date before start_date) must
    surface as the app's `ValidationError`, not an unhandled `pydantic.ValidationError`
    - see `_reraise_as_domain_error`.
    """
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)
    # UTC-anchored, not `date.today()` (local wall-clock date): `create_user` defaults to
    # timezone "UTC", and the primary goal's start_date is resolved server-side from that
    # same UTC clock — a local date one day ahead of UTC would make `yesterday` collide
    # with "today" instead of being strictly before it.
    yesterday = datetime.now(UTC).date() - timedelta(days=1)

    with pytest.raises(ValidationError):
        await service.create_primary_goal(
            profile,
            user,
            OnboardingGoalCreate(
                title="Impossible goal",
                duration_band=GoalDurationBand.SHORT_TERM,
                target_date=yesterday,
            ),
        )


# --------------------------------------------------------------------------- #
# create_onboarding_actions (composed with ActionService)
# --------------------------------------------------------------------------- #


async def _profile_with_goal(
    db_session: AsyncSession, user: User
) -> tuple[OnboardingService, OnboardingProfile]:
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)
    await service.create_primary_goal(
        profile,
        user,
        OnboardingGoalCreate(title="A goal", duration_band=GoalDurationBand.MEDIUM_TERM),
    )
    return service, profile


async def test_get_for_user_for_update_returns_the_callers_current_profile(
    db_session: AsyncSession,
) -> None:
    """Functional coverage for `OnboardingProfileRepository.get_for_user_for_update`,
    the row-locking fetch `create_primary_goal`/`create_onboarding_actions` take to
    close a real concurrency gap: two genuinely concurrent duplicate submissions (e.g.
    the same onboarding step submitted from two browser tabs) could otherwise both
    pass a check-then-act read of profile state before either commits, each creating
    its own goal or action batch.

    A true two-transaction race isn't reproducible against this single-session test
    harness (see `tests/conftest.py`'s savepoint-per-test isolation) - `FOR UPDATE`'s
    blocking behavior across transactions is exercised by code review and by the
    identical, already-established pattern `AIMutationProposalRepository
    .get_owned_for_update` uses for the same class of bug. What this test does verify:
    the locking fetch resolves to the same row a plain fetch would, scoped to the
    right user, so it is a safe drop-in for the check-then-act reads it replaces.
    """
    user = await create_user(db_session)
    other_user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)
    await service.get_or_create_profile(other_user.id)

    locked = await service.repo.get_for_user_for_update(user.id)

    assert locked is not None
    assert locked.id == profile.id
    assert locked.user_id == user.id


async def test_create_onboarding_actions_requires_a_primary_goal(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    with pytest.raises(ValidationError, match="primary goal"):
        await service.create_onboarding_actions(
            profile, user, [OnboardingActionItem(title="Learn AI")] * 3
        )


async def test_create_onboarding_actions_creates_the_batch_and_advances_stage(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session)
    service, profile = await _profile_with_goal(db_session, user)

    items = [OnboardingActionItem(title=f"Action {i}") for i in range(4)]
    actions, created = await service.create_onboarding_actions(profile, user, items)

    assert created is True
    assert len(actions) == 4
    assert all(action.goal_id == profile.primary_goal_id for action in actions)
    assert profile.current_stage is OnboardingStage.CHECK_IN_INTRO


async def test_create_onboarding_actions_enforces_the_3_to_7_rule(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session)
    service, profile = await _profile_with_goal(db_session, user)

    with pytest.raises(ValidationError, match="at least"):
        await service.create_onboarding_actions(
            profile, user, [OnboardingActionItem(title="Only one")]
        )


async def test_create_onboarding_actions_rejects_an_eighth_action(
    db_session: AsyncSession,
) -> None:
    """The product-checklist "attempted 8th action" case: one over the 7 maximum is
    rejected with the friendly upper-bound message, and nothing is written.
    """
    user = await create_user(db_session)
    service, profile = await _profile_with_goal(db_session, user)

    items = [OnboardingActionItem(title=f"Action {i}") for i in range(8)]

    with pytest.raises(ValidationError, match="at most"):
        await service.create_onboarding_actions(profile, user, items)

    _remaining, total = await service.action_service.list_actions_for_goal(
        profile.primary_goal_id, user.id, params=PageParams(limit=50, offset=0)
    )
    assert total == 0
    assert profile.current_stage is OnboardingStage.ACTIONS


async def test_create_onboarding_actions_accepts_exactly_seven(
    db_session: AsyncSession,
) -> None:
    """The other edge of the same boundary: exactly 7 (not 8) succeeds."""
    user = await create_user(db_session)
    service, profile = await _profile_with_goal(db_session, user)

    items = [OnboardingActionItem(title=f"Action {i}") for i in range(7)]
    actions, created = await service.create_onboarding_actions(profile, user, items)

    assert created is True
    assert len(actions) == 7


async def test_create_onboarding_actions_is_idempotent_on_retry(
    db_session: AsyncSession,
) -> None:
    """The critical duplicate-submission guarantee for the actions stage."""
    user = await create_user(db_session)
    service, profile = await _profile_with_goal(db_session, user)

    first_items = [OnboardingActionItem(title=f"Action {i}") for i in range(3)]
    first_actions, first_created = await service.create_onboarding_actions(
        profile, user, first_items
    )
    assert first_created is True

    retry_items = [OnboardingActionItem(title=f"Different {i}") for i in range(5)]
    retry_actions, retry_created = await service.create_onboarding_actions(
        profile, user, retry_items
    )
    assert retry_created is False
    assert {a.id for a in retry_actions} == {a.id for a in first_actions}


async def test_create_onboarding_actions_bad_item_leaves_nothing_written(
    db_session: AsyncSession,
) -> None:
    """The whole batch is validated before any row is written - a `unit` without a
    `target_quantity` on the last item must reject every item, not just the bad one.
    """
    user = await create_user(db_session)
    service, profile = await _profile_with_goal(db_session, user)

    items = [
        OnboardingActionItem(title="Fine action one"),
        OnboardingActionItem(title="Fine action two"),
        OnboardingActionItem(title="Broken action", unit="km"),  # no target_quantity
    ]

    with pytest.raises(ValidationError):
        await service.create_onboarding_actions(profile, user, items)

    assert profile.primary_goal_id is not None
    _remaining, total = await service.action_service.list_actions_for_goal(
        profile.primary_goal_id, user.id, params=PageParams(limit=50, offset=0)
    )
    assert total == 0
    assert profile.current_stage is OnboardingStage.ACTIONS
