from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import delete, select

from app.models.daily_metric import DailyMetric
from app.models.metric_version import MetricVersion
from app.models.weekly_metric import WeeklyMetric
from app.repositories.base import BaseRepository, ScopedRepository


class MetricVersionRepository(BaseRepository[MetricVersion]):
    """Registry table — global, not user-owned."""

    model = MetricVersion

    async def get_active(self) -> MetricVersion | None:
        stmt = select(MetricVersion).where(MetricVersion.is_active.is_(True)).limit(1)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_version(self, version: str) -> MetricVersion | None:
        stmt = select(MetricVersion).where(MetricVersion.version == version).limit(1)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_all(self) -> list[MetricVersion]:
        stmt = select(MetricVersion).order_by(MetricVersion.created_at.asc())
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class DailyMetricRepository(ScopedRepository[DailyMetric]):
    model = DailyMetric

    async def get_for_goal_date(
        self, goal_id: uuid.UUID, metric_date: date, version: str, user_id: uuid.UUID
    ) -> DailyMetric | None:
        stmt = (
            select(DailyMetric)
            .where(
                DailyMetric.user_id == user_id,
                DailyMetric.goal_id == goal_id,
                DailyMetric.metric_date == metric_date,
                DailyMetric.scoring_algorithm_version == version,
            )
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_goal_range(
        self,
        goal_id: uuid.UUID,
        start: date,
        end: date,
        version: str,
        user_id: uuid.UUID,
    ) -> list[DailyMetric]:
        stmt = (
            select(DailyMetric)
            .where(
                DailyMetric.user_id == user_id,
                DailyMetric.goal_id == goal_id,
                DailyMetric.metric_date >= start,
                DailyMetric.metric_date <= end,
                DailyMetric.scoring_algorithm_version == version,
            )
            .order_by(DailyMetric.metric_date.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_for_user_range(
        self, user_id: uuid.UUID, start: date, end: date, version: str
    ) -> list[DailyMetric]:
        stmt = (
            select(DailyMetric)
            .where(
                DailyMetric.user_id == user_id,
                DailyMetric.metric_date >= start,
                DailyMetric.metric_date <= end,
                DailyMetric.scoring_algorithm_version == version,
            )
            .order_by(DailyMetric.metric_date.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def latest_for_goal(
        self, goal_id: uuid.UUID, version: str, user_id: uuid.UUID
    ) -> DailyMetric | None:
        stmt = (
            select(DailyMetric)
            .where(
                DailyMetric.user_id == user_id,
                DailyMetric.goal_id == goal_id,
                DailyMetric.scoring_algorithm_version == version,
            )
            .order_by(DailyMetric.metric_date.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def delete_for_goal_date(
        self, goal_id: uuid.UUID, metric_date: date, version: str, user_id: uuid.UUID
    ) -> None:
        """Remove a row when a recomputation determines the score is now undefined.

        Happens when every action eligible on that date has since been soft-deleted:
        the correct representation is *absence*, not a zero.
        """
        stmt = delete(DailyMetric).where(
            DailyMetric.user_id == user_id,
            DailyMetric.goal_id == goal_id,
            DailyMetric.metric_date == metric_date,
            DailyMetric.scoring_algorithm_version == version,
        )
        await self.session.execute(stmt)


class WeeklyMetricRepository(ScopedRepository[WeeklyMetric]):
    model = WeeklyMetric

    async def get_for_goal_week(
        self, goal_id: uuid.UUID, week_start: date, version: str, user_id: uuid.UUID
    ) -> WeeklyMetric | None:
        stmt = (
            select(WeeklyMetric)
            .where(
                WeeklyMetric.user_id == user_id,
                WeeklyMetric.goal_id == goal_id,
                WeeklyMetric.week_start_date == week_start,
                WeeklyMetric.scoring_algorithm_version == version,
            )
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_goal_range(
        self, goal_id: uuid.UUID, start: date, end: date, version: str, user_id: uuid.UUID
    ) -> list[WeeklyMetric]:
        stmt = (
            select(WeeklyMetric)
            .where(
                WeeklyMetric.user_id == user_id,
                WeeklyMetric.goal_id == goal_id,
                WeeklyMetric.week_start_date >= start,
                WeeklyMetric.week_start_date <= end,
                WeeklyMetric.scoring_algorithm_version == version,
            )
            .order_by(WeeklyMetric.week_start_date.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def delete_for_goal_week(
        self, goal_id: uuid.UUID, week_start: date, version: str, user_id: uuid.UUID
    ) -> None:
        stmt = delete(WeeklyMetric).where(
            WeeklyMetric.user_id == user_id,
            WeeklyMetric.goal_id == goal_id,
            WeeklyMetric.week_start_date == week_start,
            WeeklyMetric.scoring_algorithm_version == version,
        )
        await self.session.execute(stmt)
