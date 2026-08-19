"""Data access for onboarding: the profile row and its two multi-select child tables.

Every method here takes ``user_id`` and puts it in the WHERE clause, per rule 3 - the
same discipline :class:`~app.repositories.base.ScopedRepository` enforces for
id-addressable resources, applied here to tables that are only ever looked up by owner.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import delete, select

from app.models.enums import Challenge, FocusArea
from app.models.onboarding_profile import OnboardingProfile
from app.models.user_challenge import UserChallenge
from app.models.user_focus_area import UserFocusArea
from app.repositories.base import BaseRepository


class OnboardingProfileRepository(BaseRepository[OnboardingProfile]):
    model = OnboardingProfile

    async def get_for_user(self, user_id: uuid.UUID) -> OnboardingProfile | None:
        stmt = select(OnboardingProfile).where(OnboardingProfile.user_id == user_id).limit(1)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()


class UserFocusAreaRepository(BaseRepository[UserFocusArea]):
    model = UserFocusArea

    async def list_for_user(self, user_id: uuid.UUID) -> list[UserFocusArea]:
        stmt = (
            select(UserFocusArea)
            .where(UserFocusArea.user_id == user_id)
            .order_by(UserFocusArea.created_at)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def replace_for_user(
        self, user_id: uuid.UUID, areas: Sequence[FocusArea]
    ) -> list[UserFocusArea]:
        """Delete-and-reinsert: an edited selection replaces the previous one wholesale.

        This is what makes resubmitting the same stage safe - there is never a
        duplicate-row question, because the old rows are gone before the new ones land.
        """
        await self.session.execute(delete(UserFocusArea).where(UserFocusArea.user_id == user_id))
        rows = [UserFocusArea(user_id=user_id, focus_area=area) for area in areas]
        for row in rows:
            self.session.add(row)
        await self.session.flush()
        return rows


class UserChallengeRepository(BaseRepository[UserChallenge]):
    model = UserChallenge

    async def list_for_user(self, user_id: uuid.UUID) -> list[UserChallenge]:
        stmt = (
            select(UserChallenge)
            .where(UserChallenge.user_id == user_id)
            .order_by(UserChallenge.created_at)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def replace_for_user(
        self, user_id: uuid.UUID, challenges: Sequence[Challenge]
    ) -> list[UserChallenge]:
        await self.session.execute(delete(UserChallenge).where(UserChallenge.user_id == user_id))
        rows = [UserChallenge(user_id=user_id, challenge=challenge) for challenge in challenges]
        for row in rows:
            self.session.add(row)
        await self.session.flush()
        return rows
