from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import Select, func, select
from sqlalchemy.sql.elements import ColumnElement

from app.models.action import Action
from app.models.enums import GoalStatus
from app.models.goal import Goal
from app.repositories.base import ScopedRepository


class GoalRepository(ScopedRepository[Goal]):
    model = Goal
    soft_delete = True

    def filter_status(self, status: GoalStatus | None) -> list[ColumnElement[bool]]:
        return [Goal.status == status] if status is not None else []

    async def list_for_user(
        self,
        user_id: uuid.UUID,
        *,
        status: GoalStatus | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Goal]:
        stmt: Select[tuple[Goal]] = (
            select(Goal)
            .where(Goal.user_id == user_id, Goal.deleted_at.is_(None))
            .order_by(Goal.created_at.desc())
        )
        if status is not None:
            stmt = stmt.where(Goal.status == status)
        if limit is not None:
            stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def count_actions(
        self, goal_ids: Sequence[uuid.UUID], user_id: uuid.UUID
    ) -> dict[uuid.UUID, int]:
        """Live action counts per goal, in one query, to avoid N+1 in list views."""
        if not goal_ids:
            return {}
        stmt = (
            select(Action.goal_id, func.count(Action.id))
            .where(
                Action.user_id == user_id,
                Action.goal_id.in_(goal_ids),
                Action.deleted_at.is_(None),
            )
            .group_by(Action.goal_id)
        )
        result = await self.session.execute(stmt)
        return {row[0]: int(row[1]) for row in result.all()}

    async def title_exists(
        self, user_id: uuid.UUID, title: str, *, exclude_id: uuid.UUID | None = None
    ) -> bool:
        """Used to reject duplicate goal titles per user (a friendliness check, not a constraint)."""
        stmt = (
            select(func.count())
            .select_from(Goal)
            .where(
                Goal.user_id == user_id,
                Goal.deleted_at.is_(None),
                func.lower(Goal.title) == title.strip().lower(),
            )
        )
        if exclude_id is not None:
            stmt = stmt.where(Goal.id != exclude_id)
        result = await self.session.execute(stmt)
        return int(result.scalar_one()) > 0
