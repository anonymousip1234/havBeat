from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date

from sqlalchemy import Select, func, select

from app.models.action_log import ActionLog
from app.repositories.base import ScopedRepository


class ActionLogRepository(ScopedRepository[ActionLog]):
    """Data access for the append-only action log.

    There is deliberately **no update method**. The only mutation the service layer
    performs on an existing row is setting ``superseded_by_id``, which it does through
    :meth:`mark_superseded`.
    """

    model = ActionLog
    soft_delete = False

    async def get_live_for_action_date(
        self, action_id: uuid.UUID, local_date: date, user_id: uuid.UUID
    ) -> ActionLog | None:
        """The current (non-superseded) log for an action on a local day, if any.

        A partial unique index guarantees at most one such row exists.
        """
        stmt = (
            select(ActionLog)
            .where(
                ActionLog.user_id == user_id,
                ActionLog.action_id == action_id,
                ActionLog.local_date == local_date,
                ActionLog.superseded_by_id.is_(None),
            )
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_idempotency_key(self, key: str, user_id: uuid.UUID) -> ActionLog | None:
        """Replay lookup for `POST /action-logs`, scoped to the caller."""
        stmt = (
            select(ActionLog)
            .where(ActionLog.user_id == user_id, ActionLog.idempotency_key == key)
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_live_for_goal_date(
        self, goal_id: uuid.UUID, local_date: date, user_id: uuid.UUID
    ) -> list[ActionLog]:
        """All live logs for a goal on one day — the input to a daily score."""
        stmt = select(ActionLog).where(
            ActionLog.user_id == user_id,
            ActionLog.goal_id == goal_id,
            ActionLog.local_date == local_date,
            ActionLog.superseded_by_id.is_(None),
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_live_for_goal_range(
        self, goal_id: uuid.UUID, start: date, end: date, user_id: uuid.UUID
    ) -> list[ActionLog]:
        stmt = (
            select(ActionLog)
            .where(
                ActionLog.user_id == user_id,
                ActionLog.goal_id == goal_id,
                ActionLog.local_date >= start,
                ActionLog.local_date <= end,
                ActionLog.superseded_by_id.is_(None),
            )
            .order_by(ActionLog.local_date.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_for_user(
        self,
        user_id: uuid.UUID,
        *,
        action_id: uuid.UUID | None = None,
        goal_id: uuid.UUID | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        include_superseded: bool = False,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[ActionLog]:
        stmt = self._filtered(
            user_id,
            action_id=action_id,
            goal_id=goal_id,
            start_date=start_date,
            end_date=end_date,
            include_superseded=include_superseded,
        ).order_by(ActionLog.local_date.desc(), ActionLog.created_at.desc())
        if limit is not None:
            stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def count_for_user(
        self,
        user_id: uuid.UUID,
        *,
        action_id: uuid.UUID | None = None,
        goal_id: uuid.UUID | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        include_superseded: bool = False,
    ) -> int:
        inner = self._filtered(
            user_id,
            action_id=action_id,
            goal_id=goal_id,
            start_date=start_date,
            end_date=end_date,
            include_superseded=include_superseded,
        ).subquery()
        result = await self.session.execute(select(func.count()).select_from(inner))
        return int(result.scalar_one())

    def _filtered(
        self,
        user_id: uuid.UUID,
        *,
        action_id: uuid.UUID | None,
        goal_id: uuid.UUID | None,
        start_date: date | None,
        end_date: date | None,
        include_superseded: bool,
    ) -> Select[tuple[ActionLog]]:
        stmt: Select[tuple[ActionLog]] = select(ActionLog).where(ActionLog.user_id == user_id)
        if action_id is not None:
            stmt = stmt.where(ActionLog.action_id == action_id)
        if goal_id is not None:
            stmt = stmt.where(ActionLog.goal_id == goal_id)
        if start_date is not None:
            stmt = stmt.where(ActionLog.local_date >= start_date)
        if end_date is not None:
            stmt = stmt.where(ActionLog.local_date <= end_date)
        if not include_superseded:
            stmt = stmt.where(ActionLog.superseded_by_id.is_(None))
        return stmt

    async def mark_superseded(self, old_log: ActionLog, new_log_id: uuid.UUID) -> None:
        """The one and only permitted mutation of an existing log row."""
        old_log.superseded_by_id = new_log_id

    async def list_live_for_actions_range(
        self, action_ids: Sequence[uuid.UUID], start: date, end: date, user_id: uuid.UUID
    ) -> list[ActionLog]:
        if not action_ids:
            return []
        stmt = select(ActionLog).where(
            ActionLog.user_id == user_id,
            ActionLog.action_id.in_(action_ids),
            ActionLog.local_date >= start,
            ActionLog.local_date <= end,
            ActionLog.superseded_by_id.is_(None),
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
