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
from app.services.scoring_service import (
    MonthlyMetrics,
    TrendResult,
    WeeklyActionMetrics,
    calendar_month_bounds,
    compute_period_action_metrics,
    compute_trend,
    current_local_date,
    current_streak,
    daily_result_from_row,
    dates_in_range,
    goal_period_bounds,
    resolve_timezone,
    week_start_for,
    weekly_action_metrics_from_row,
    weeks_in_range,
)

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

    async def weekly_trend(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        week_start: date,
        version: str | None = None,
    ) -> TrendResult:
        """Compare one ISO week's completion rate against the immediately preceding
        week — METRICS CONTRACT §12, §18-20 ("previous comparable period" for a week is
        the 7 local days immediately before its Monday).

        Reads two already-persisted `WeeklyMetric` rows; nothing is computed here beyond
        the percentage-point comparison itself. A week with no row at all (nothing was
        eligible, or the row predates the new fields and has not been backfilled — see
        `WeeklyMetric`'s docstring) reads as `None`, which `compute_trend` treats as
        undefined rather than a fabricated 0%.
        """
        resolved = await self.resolve_version(version)
        previous_start = week_start_for(week_start) - timedelta(days=7)

        current = await self.weekly.get_for_goal_week(goal_id, week_start, resolved, user_id)
        previous = await self.weekly.get_for_goal_week(goal_id, previous_start, resolved, user_id)

        current_rate = (
            Decimal(current.completion_rate)
            if current is not None and current.completion_rate is not None
            else None
        )
        previous_rate = (
            Decimal(previous.completion_rate)
            if previous is not None and previous.completion_rate is not None
            else None
        )
        return compute_trend(current_rate, previous_rate)

    # ------------------------------------------------------------------ #
    # Monthly / period reporting — METRICS CONTRACT §9-10, Phase F
    # ------------------------------------------------------------------ #

    async def monthly_report(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        period_start: date,
        period_end: date,
        period_kind: str,
        timezone_name: str,
        version: str | None = None,
    ) -> MonthlyMetrics:
        """The shared engine behind calendar-month and goal-period reporting.

        ``period_kind`` must be exactly ``"calendar_month"`` or ``"goal_period"``,
        supplied by the caller — :meth:`calendar_month_report`/:meth:`goal_period_report`
        build the two respective windows. This method never infers or mixes the two: it
        only ever aggregates whatever ``[period_start, period_end]`` it is given, labelled
        with whatever ``period_kind`` it is given.

        `totals` is computed fresh from `DailyMetric` rows for exactly `[period_start,
        period_end]` — day-precise, so it is correct regardless of month length (28-31
        days) and naturally reflects goals/actions created mid-period, deactivated
        actions, and not-yet-elapsed ("incomplete") periods, because each of those is
        already correctly reflected in the daily rows it sums (see `DailyMetric` /
        `compute_daily_score`) — no new eligibility logic is needed here. ``timezone_name``
        is used only to compute the real "today" cutoff (never to shift the period's own
        boundaries, which the caller already resolved) — a defensive guard against ever
        including a same-named-but-future date, on top of the fact that `recompute_daily`
        never writes one in the first place.

        `weekly_breakdown` instead reads already-persisted `WeeklyMetric` rows for every
        ISO week whose Monday falls in the period — see `MonthlyMetrics`'s docstring for
        why that is week-precise rather than clipped to the period like `totals`.
        """
        if period_kind not in ("calendar_month", "goal_period"):
            raise ValidationError(
                f"period_kind must be 'calendar_month' or 'goal_period', got {period_kind!r}."
            )
        self.validate_range(period_start, period_end)
        resolved = await self.resolve_version(version)
        today_local = current_local_date(resolve_timezone(timezone_name))

        daily_rows = await self.daily.list_for_goal_range(
            goal_id, period_start, period_end, resolved, user_id
        )
        daily_results = {
            row.metric_date: parsed
            for row in daily_rows
            if (parsed := daily_result_from_row(row)) is not None
        }
        totals = compute_period_action_metrics(
            daily_results, dates_in_range(period_start, period_end), today_local
        )

        weekly_breakdown: list[tuple[date, WeeklyActionMetrics | None]] = []
        for week_start in weeks_in_range(period_start, period_end):
            row = await self.weekly.get_for_goal_week(goal_id, week_start, resolved, user_id)
            weekly_breakdown.append(
                (week_start, weekly_action_metrics_from_row(row) if row is not None else None)
            )

        return MonthlyMetrics(
            period_kind=period_kind,
            period_start=period_start,
            period_end=period_end,
            totals=totals,
            weekly_breakdown=weekly_breakdown,
        )

    async def calendar_month_report(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        anchor: date,
        timezone_name: str,
        version: str | None = None,
    ) -> MonthlyMetrics:
        """The calendar month containing ``anchor`` (any date within the target month) —
        METRICS CONTRACT §10 CALENDAR_MONTH mode. Correct for 28/29/30/31-day months.
        """
        start, end = calendar_month_bounds(anchor)
        return await self.monthly_report(
            goal_id=goal_id,
            user_id=user_id,
            period_start=start,
            period_end=end,
            period_kind="calendar_month",
            timezone_name=timezone_name,
            version=version,
        )

    async def goal_period_report(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        timezone_name: str,
        version: str | None = None,
    ) -> MonthlyMetrics:
        """The goal's own ``[start_date, target_date or today]`` window — METRICS
        CONTRACT §10 GOAL_PERIOD mode, for a goal whose reporting period is not a
        calendar month. The goal already carries everything this needs (Phase A/B: no
        new `MonthlyTarget`-style entity was introduced), so this only reads it.
        """
        goal = await self.goals.get_owned(goal_id, user_id)
        if goal is None:
            raise NotFoundError("Goal not found.")
        today_local = current_local_date(resolve_timezone(timezone_name))
        start, end = goal_period_bounds(goal.start_date, goal.target_date, today_local)
        return await self.monthly_report(
            goal_id=goal_id,
            user_id=user_id,
            period_start=start,
            period_end=end,
            period_kind="goal_period",
            timezone_name=timezone_name,
            version=version,
        )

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
