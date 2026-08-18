"""Read-side aggregation over stored metric rows.

Nothing here computes a score — that is :mod:`app.services.scoring_service`'s job. This
module only reads persisted rows and shapes them for the metrics endpoints and for the
AI read tools.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.models.daily_metric import DailyMetric
from app.models.weekly_metric import WeeklyMetric
from app.repositories.goal import GoalRepository
from app.repositories.metric import (
    DailyMetricRepository,
    MetricVersionRepository,
    WeeklyMetricRepository,
)
from app.schemas.metric import GoalSummary, MetricsSummary
from app.services.scoring_service import current_streak, week_start_for

#: Cap on how wide a single metrics query may be, to keep responses bounded.
MAX_RANGE_DAYS = 366


class MetricsService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.daily = DailyMetricRepository(session)
        self.weekly = WeeklyMetricRepository(session)
        self.versions = MetricVersionRepository(session)
        self.goals = GoalRepository(session)

    async def active_version(self) -> str:
        row = await self.versions.get_active()
        if row is None:
            # The initial migration seeds "v1"; a missing active row means the seed was
            # rolled back or tampered with, which we should not silently paper over.
            raise NotFoundError("No active scoring algorithm version is configured.")
        return row.version

    async def resolve_version(self, requested: str | None) -> str:
        """Resolve an explicit ``?version=`` filter, or fall back to the active one.

        Explicit versions are how you inspect history after a formula bump: old rows
        remain readable under their original version forever.
        """
        if requested is None:
            return await self.active_version()
        row = await self.versions.get_by_version(requested)
        if row is None:
            raise NotFoundError(f"Unknown scoring algorithm version '{requested}'.")
        return row.version

    @staticmethod
    def validate_range(start: date, end: date) -> None:
        if end < start:
            raise ValidationError("end_date must not be before start_date.")
        if (end - start).days + 1 > MAX_RANGE_DAYS:
            raise ValidationError(f"Date range must not exceed {MAX_RANGE_DAYS} days.")

    async def daily_metrics(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        start: date,
        end: date,
        version: str | None = None,
    ) -> tuple[list[DailyMetric], str]:
        self.validate_range(start, end)
        resolved = await self.resolve_version(version)
        rows = await self.daily.list_for_goal_range(goal_id, start, end, resolved, user_id)
        return list(rows), resolved

    async def weekly_metrics(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        start: date,
        end: date,
        version: str | None = None,
    ) -> tuple[list[WeeklyMetric], str]:
        self.validate_range(start, end)
        resolved = await self.resolve_version(version)
        rows = await self.weekly.list_for_goal_range(
            goal_id, week_start_for(start), end, resolved, user_id
        )
        return list(rows), resolved

    async def summary(
        self,
        *,
        user_id: uuid.UUID,
        start: date,
        end: date,
        version: str | None = None,
    ) -> MetricsSummary:
        """Cross-goal rollup for the dashboard and for the AI's weekly-summary context.

        Averages are over days that *have* a score. A goal with no data in the window
        reports ``average_score = None`` rather than 0 — the same "absence is not failure"
        rule the daily metrics follow.
        """
        self.validate_range(start, end)
        resolved = await self.resolve_version(version)

        goals = await self.goals.list_for_user(user_id)
        titles = {goal.id: goal.title for goal in goals}

        rows = await self.daily.list_for_user_range(user_id, start, end, resolved)

        by_goal: dict[uuid.UUID, dict[date, Decimal]] = {}
        for row in rows:
            by_goal.setdefault(row.goal_id, {})[row.metric_date] = Decimal(row.score)

        summaries: list[GoalSummary] = []
        for goal in goals:
            scores = by_goal.get(goal.id, {})
            if scores:
                values = list(scores.values())
                average: Decimal | None = _mean(values)
                perfect = sum(1 for value in values if value >= Decimal("1"))
                streak = current_streak(scores, end)
            else:
                average, perfect, streak = None, 0, 0

            summaries.append(
                GoalSummary(
                    goal_id=goal.id,
                    goal_title=titles.get(goal.id, ""),
                    average_score=average,
                    days_with_data=len(scores),
                    perfect_days=perfect,
                    current_streak=streak,
                )
            )

        present = [item.average_score for item in summaries if item.average_score is not None]
        overall = _mean(present) if present else None

        return MetricsSummary(
            period_start=start,
            period_end=end,
            scoring_algorithm_version=resolved,
            overall_average_score=overall,
            goals=summaries,
        )

    async def default_window(self, *, days: int = 30, today: date) -> tuple[date, date]:
        return today - timedelta(days=days - 1), today


def _mean(values: list[Decimal]) -> Decimal:
    total = sum(values, start=Decimal("0"))
    return (total / Decimal(len(values))).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
