from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import Select, func, select

from app.models.reflection import Reflection
from app.repositories.base import ScopedRepository


class ReflectionRepository(ScopedRepository[Reflection]):
    model = Reflection
    soft_delete = True

    def _filtered(
        self,
        user_id: uuid.UUID,
        *,
        goal_id: uuid.UUID | None,
        start_date: date | None,
        end_date: date | None,
    ) -> Select[tuple[Reflection]]:
        stmt: Select[tuple[Reflection]] = select(Reflection).where(
            Reflection.user_id == user_id, Reflection.deleted_at.is_(None)
        )
        if goal_id is not None:
            stmt = stmt.where(Reflection.goal_id == goal_id)
        if start_date is not None:
            stmt = stmt.where(Reflection.local_date >= start_date)
        if end_date is not None:
            stmt = stmt.where(Reflection.local_date <= end_date)
        return stmt

    async def list_for_user(
        self,
        user_id: uuid.UUID,
        *,
        goal_id: uuid.UUID | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Reflection]:
        stmt = self._filtered(
            user_id, goal_id=goal_id, start_date=start_date, end_date=end_date
        ).order_by(Reflection.local_date.desc(), Reflection.created_at.desc())
        if limit is not None:
            stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def count_for_user(
        self,
        user_id: uuid.UUID,
        *,
        goal_id: uuid.UUID | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> int:
        inner = self._filtered(
            user_id, goal_id=goal_id, start_date=start_date, end_date=end_date
        ).subquery()
        result = await self.session.execute(select(func.count()).select_from(inner))
        return int(result.scalar_one())
