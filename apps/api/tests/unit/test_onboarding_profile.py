"""Model-level invariants for the onboarding schema.

These exercise constraints that only a real PostgreSQL enforces (partial/composite
unique indexes, CHECK constraints, ON DELETE behavior), so - like
test_action_log_service.py - they use a real database session even though they live in
tests/unit rather than tests/integration.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import Challenge, FocusArea, OnboardingStage, OnboardingStatus
from app.models.onboarding_profile import OnboardingProfile
from app.models.user_challenge import UserChallenge
from app.models.user_focus_area import UserFocusArea
from tests.conftest import create_goal, create_user

pytestmark = pytest.mark.integration


async def make_profile(session: AsyncSession, user_id) -> OnboardingProfile:
    profile = OnboardingProfile(user_id=user_id)
    session.add(profile)
    await session.flush()
    return profile


# --------------------------------------------------------------------------- #
# onboarding_profiles
# --------------------------------------------------------------------------- #


async def test_profile_defaults_to_not_started_about_you(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    profile = await make_profile(db_session, user.id)

    assert profile.status is OnboardingStatus.NOT_STARTED
    assert profile.current_stage is OnboardingStage.ABOUT_YOU
    assert profile.life_stage is None
    assert profile.primary_goal_id is None


async def test_one_profile_per_user_is_enforced(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    await make_profile(db_session, user.id)

    db_session.add(OnboardingProfile(user_id=user.id))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_future_you_statement_over_length_is_rejected(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    db_session.add(OnboardingProfile(user_id=user.id, future_you_statement="x" * 2001))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_future_you_statement_blank_string_is_rejected(db_session: AsyncSession) -> None:
    """NULL means 'not answered yet'; an empty string is neither NULL nor a real
    answer, so the CHECK constraint (not just the service layer) refuses it too.
    """
    user = await create_user(db_session)
    db_session.add(OnboardingProfile(user_id=user.id, future_you_statement=""))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_future_you_statement_within_length_is_accepted(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    profile = OnboardingProfile(user_id=user.id, future_you_statement="x" * 2000)
    db_session.add(profile)
    await db_session.flush()
    assert len(profile.future_you_statement) == 2000


async def test_pride_statement_over_length_is_rejected(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    db_session.add(OnboardingProfile(user_id=user.id, pride_statement="x" * 1001))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_primary_goal_id_is_set_null_when_the_goal_is_deleted(
    db_session: AsyncSession,
) -> None:
    """Hard deletion of the goal row (e.g. administrative cleanup) must not leave a
    dangling reference - `ON DELETE SET NULL` is what this test actually proves;
    GoalService's own soft-delete path never removes the row at all.
    """
    user = await create_user(db_session)
    goal = await create_goal(db_session, user)
    profile = await make_profile(db_session, user.id)
    profile.primary_goal_id = goal.id
    await db_session.flush()

    await db_session.delete(goal)
    await db_session.flush()
    await db_session.refresh(profile)

    assert profile.primary_goal_id is None


async def test_profile_is_deleted_when_the_user_is_deleted(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    profile = await make_profile(db_session, user.id)
    profile_id = profile.id

    await db_session.delete(user)
    await db_session.flush()

    result = await db_session.execute(
        select(OnboardingProfile).where(OnboardingProfile.id == profile_id)
    )
    assert result.scalar_one_or_none() is None


# --------------------------------------------------------------------------- #
# user_focus_areas / user_challenges
# --------------------------------------------------------------------------- #


async def test_duplicate_focus_area_per_user_is_rejected(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    db_session.add(UserFocusArea(user_id=user.id, focus_area=FocusArea.HEALTH_FITNESS))
    await db_session.flush()

    db_session.add(UserFocusArea(user_id=user.id, focus_area=FocusArea.HEALTH_FITNESS))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_same_focus_area_is_allowed_for_different_users(db_session: AsyncSession) -> None:
    first = await create_user(db_session)
    second = await create_user(db_session)

    db_session.add(UserFocusArea(user_id=first.id, focus_area=FocusArea.CAREER_GROWTH))
    db_session.add(UserFocusArea(user_id=second.id, focus_area=FocusArea.CAREER_GROWTH))
    await db_session.flush()  # must not raise


async def test_duplicate_challenge_per_user_is_rejected(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    db_session.add(UserChallenge(user_id=user.id, challenge=Challenge.PROCRASTINATION))
    await db_session.flush()

    db_session.add(UserChallenge(user_id=user.id, challenge=Challenge.PROCRASTINATION))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_focus_areas_are_deleted_when_the_user_is_deleted(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    db_session.add(UserFocusArea(user_id=user.id, focus_area=FocusArea.BUSINESS))
    await db_session.flush()

    await db_session.delete(user)
    await db_session.flush()

    result = await db_session.execute(select(UserFocusArea).where(UserFocusArea.user_id == user.id))
    assert result.scalar_one_or_none() is None
