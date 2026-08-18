from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import Select, func, select

from app.models.enums import InsightKind, InsightStatus
from app.models.insight import Insight
from app.repositories.base import ScopedRepository


class InsightRepository(ScopedRepository[Insight]):
    model = Insight

    def _filtered(
        self,
        user_id: uuid.UUID,
        *,
        goal_id: uuid.UUID | None,
        status: InsightStatus | None,
    ) -> Select[tuple[Insight]]:
        stmt: Select[tuple[Insight]] = select(Insight).where(Insight.user_id == user_id)
        if goal_id is not None:
            stmt = stmt.where(Insight.goal_id == goal_id)
        if status is not None:
            stmt = stmt.where(Insight.status == status)
        return stmt

    async def list_for_user(
        self,
        user_id: uuid.UUID,
        *,
        goal_id: uuid.UUID | None = None,
        status: InsightStatus | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Insight]:
        stmt = self._filtered(user_id, goal_id=goal_id, status=status).order_by(
            Insight.period_end.desc(), Insight.created_at.desc()
        )
        if limit is not None:
            stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def count_for_user(
        self,
        user_id: uuid.UUID,
        *,
        goal_id: uuid.UUID | None = None,
        status: InsightStatus | None = None,
    ) -> int:
        inner = self._filtered(user_id, goal_id=goal_id, status=status).subquery()
        result = await self.session.execute(select(func.count()).select_from(inner))
        return int(result.scalar_one())

    async def find_existing(
        self,
        user_id: uuid.UUID,
        *,
        goal_id: uuid.UUID | None,
        kind: InsightKind,
        period_start: date,
        period_end: date,
    ) -> Insight | None:
        """Upsert support: insight generation refreshes in place rather than duplicating."""
        stmt = select(Insight).where(
            Insight.user_id == user_id,
            Insight.kind == kind,
            Insight.period_start == period_start,
            Insight.period_end == period_end,
        )
        stmt = (
            stmt.where(Insight.goal_id == goal_id)
            if goal_id is not None
            else stmt.where(Insight.goal_id.is_(None))
        )
        result = await self.session.execute(stmt.limit(1))
        return result.scalar_one_or_none()
