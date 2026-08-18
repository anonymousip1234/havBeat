from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import Select, or_, select

from app.models.action import Action
from app.repositories.base import ScopedRepository


class ActionRepository(ScopedRepository[Action]):
    model = Action
    soft_delete = True

    async def list_for_goal(
        self,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        include_deleted: bool = False,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Action]:
        stmt: Select[tuple[Action]] = (
            select(Action)
            .where(Action.user_id == user_id, Action.goal_id == goal_id)
            .order_by(Action.created_at.asc())
        )
        if not include_deleted:
            stmt = stmt.where(Action.deleted_at.is_(None))
        if limit is not None:
            stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_for_user(
        self,
        user_id: uuid.UUID,
        *,
        goal_id: uuid.UUID | None = None,
        include_deleted: bool = False,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Action]:
        stmt: Select[tuple[Action]] = (
            select(Action).where(Action.user_id == user_id).order_by(Action.created_at.asc())
        )
        if goal_id is not None:
            stmt = stmt.where(Action.goal_id == goal_id)
        if not include_deleted:
            stmt = stmt.where(Action.deleted_at.is_(None))
        if limit is not None:
            stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_potentially_eligible(
        self, goal_id: uuid.UUID, user_id: uuid.UUID, target_date: date
    ) -> list[Action]:
        """Actions that *might* be eligible on ``target_date``.

        Deliberately a coarse filter: it prunes rows the database can cheaply exclude
        (not yet started, already ended) and leaves the authoritative eligibility
        decision to `scoring_service.is_eligible`, which is a pure, unit-tested
        function. Soft-deleted and deactivated rows are **included** here, because
        whether they were eligible on a *past* date depends on when they were
        deleted/deactivated — a comparison the scoring service makes in the user's
        timezone.
        """
        stmt = (
            select(Action)
            .where(
                Action.user_id == user_id,
                Action.goal_id == goal_id,
                Action.start_date <= target_date,
                or_(Action.end_date.is_(None), Action.end_date >= target_date),
            )
            .order_by(Action.created_at.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
