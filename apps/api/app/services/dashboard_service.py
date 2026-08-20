"""Composes the Goal Analysis Dashboard (Phase H) from the deterministic engines built
in Phases C-G.

Nothing here computes a new number — this module only calls `ScoringService` /
`MetricsService` and reshapes their already-correct, already-tested outputs into one
response. No LLM, no narrative text (Section 22 — that is a later phase). Ownership is
verified once, by the router's `OwnedGoal` dependency, before this service ever runs —
see `app/api/v1/metrics.py` — so every method here takes an already-verified `Goal`.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.goal import Goal
from app.schemas.dashboard import (
    ActionCompletion,
    ActionsSummary,
    GoalAnalysisDashboard,
    MonthSnapshot,
    TodaySnapshot,
    TrendPoint,
    TrendSection,
    WeekPoint,
    WeekSnapshot,
)
from app.services.metrics_service import MetricsService
from app.services.scoring_service import (
    ActionTrendReport,
    ScoringService,
    TrendResult,
    classification_from_trend,
    compute_trend,
    current_local_date,
    resolve_timezone,
    week_start_for,
)


class DashboardService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.scoring = ScoringService(session)
        self.metrics = MetricsService(session)

    async def goal_analysis(
        self,
        *,
        goal: Goal,
        user_id: uuid.UUID,
        timezone_name: str,
        version: str | None = None,
    ) -> GoalAnalysisDashboard:
        """The full dashboard for one goal, as of the caller's current local date."""
        today_local = current_local_date(resolve_timezone(timezone_name))
        resolved_version = version or await self.metrics.active_version()

        today = await self._today_snapshot(goal.id, user_id, today_local, resolved_version)
        week = await self._week_snapshot(goal.id, user_id, today_local, resolved_version)
        month = await self._month_snapshot(
            goal.id, user_id, today_local, timezone_name, resolved_version
        )
        actions = await self._actions_summary(goal.id, user_id, today_local, timezone_name)
        trend = _trend_section(month)

        return GoalAnalysisDashboard(
            goal_id=goal.id,
            goal_title=goal.title,
            scoring_algorithm_version=resolved_version,
            today=today,
            week=week,
            month=month,
            actions=actions,
            trend=trend,
        )

    # ------------------------------------------------------------------ #
    # TODAY
    # ------------------------------------------------------------------ #

    async def _today_snapshot(
        self, goal_id: uuid.UUID, user_id: uuid.UUID, today_local: date, version: str
    ) -> TodaySnapshot:
        rows, _ = await self.metrics.daily_metrics(
            goal_id=goal_id, user_id=user_id, start=today_local, end=today_local, version=version
        )
        row = rows[0] if rows else None
        if row is None or row.daily_action_score is None or row.completion_rate is None:
            # Either the goal had zero eligible actions today (no row at all), or the
            # row predates the Phase C fields and has not been backfilled — both are
            # "no momentum/achievement figure to show", never a fabricated 0.
            return TodaySnapshot(local_date=today_local, has_data=False)
        return TodaySnapshot(
            local_date=today_local,
            has_data=True,
            momentum=Decimal(row.daily_action_score),
            achievement=Decimal(row.completion_rate),
            eligible_action_count=row.eligible_action_count,
            completed_action_count=row.completed_action_count,
            missed_action_count=row.missed_action_count,
        )

    # ------------------------------------------------------------------ #
    # THIS WEEK
    # ------------------------------------------------------------------ #

    async def _week_snapshot(
        self, goal_id: uuid.UUID, user_id: uuid.UUID, today_local: date, version: str
    ) -> WeekSnapshot:
        week_start = week_start_for(today_local)
        week_end = week_start + timedelta(days=6)

        rows, _ = await self.metrics.weekly_metrics(
            goal_id=goal_id, user_id=user_id, start=week_start, end=week_start, version=version
        )
        row = next((r for r in rows if r.week_start_date == week_start), None)

        trend = await self.metrics.weekly_trend(
            goal_id=goal_id, user_id=user_id, week_start=week_start, version=version
        )
        trend_point = _trend_point(trend)

        if row is None or row.completion_rate is None or row.net_action_score is None:
            return WeekSnapshot(
                week_start=week_start, week_end=week_end, has_data=False, trend=trend_point
            )
        return WeekSnapshot(
            week_start=week_start,
            week_end=week_end,
            has_data=True,
            achievement=Decimal(row.completion_rate),
            net_action_score=Decimal(row.net_action_score),
            trend=trend_point,
        )

    # ------------------------------------------------------------------ #
    # THIS MONTH
    # ------------------------------------------------------------------ #

    async def _month_snapshot(
        self,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        today_local: date,
        timezone_name: str,
        version: str,
    ) -> MonthSnapshot:
        report = await self.metrics.calendar_month_report(
            goal_id=goal_id,
            user_id=user_id,
            anchor=today_local,
            timezone_name=timezone_name,
            version=version,
        )
        weeks = [
            WeekPoint(
                label=f"Week {index + 1}",
                week_start=week_start,
                week_end=week_start + timedelta(days=6),
                achievement=weekly.completion_rate if weekly is not None else None,
            )
            for index, (week_start, weekly) in enumerate(report.weekly_breakdown)
        ]
        return MonthSnapshot(
            period_kind=report.period_kind,
            period_start=report.period_start,
            period_end=report.period_end,
            has_data=report.totals is not None,
            achievement=report.totals.completion_rate if report.totals is not None else None,
            net_action_score=report.totals.net_action_score if report.totals is not None else None,
            weeks=weeks,
        )

    # ------------------------------------------------------------------ #
    # ACTIONS
    # ------------------------------------------------------------------ #

    async def _actions_summary(
        self, goal_id: uuid.UUID, user_id: uuid.UUID, today_local: date, timezone_name: str
    ) -> ActionsSummary:
        week_start = week_start_for(today_local)
        report = await self.scoring.weekly_action_trend_report(
            goal_id=goal_id, user_id=user_id, week_start=week_start, timezone_name=timezone_name
        )
        # `ActionTrendReport` carries no title (it is pure engine output, keyed only by
        # action_id) - one extra query for titles, purely presentational, mirroring how
        # `action_trend_report` itself resolves titles for ranking.
        action_rows = await self.scoring.actions.list_for_goal(
            goal_id, user_id, include_deleted=True
        )
        titles = {row.id: row.title for row in action_rows}

        by_id: dict[uuid.UUID, ActionCompletion] = {
            entry.action_id: _action_completion(entry, titles.get(entry.action_id, "(removed)"))
            for entry in report.actions
        }
        items = sorted(by_id.values(), key=lambda item: item.title.casefold())
        strongest = by_id.get(report.strongest.action_id) if report.strongest is not None else None
        weakest = by_id.get(report.weakest.action_id) if report.weakest is not None else None
        return ActionsSummary(strongest=strongest, weakest=weakest, items=items)


def _trend_point(trend: TrendResult) -> TrendPoint:
    return TrendPoint(
        current_rate=trend.current_rate,
        previous_rate=trend.previous_rate,
        delta_percentage_points=trend.delta_pp,
        classification=classification_from_trend(trend).value,
    )


def _action_completion(report: ActionTrendReport, title: str) -> ActionCompletion:
    current = report.current
    return ActionCompletion(
        action_id=report.action_id,
        title=title,
        eligible_count=current.eligible_days,
        completed_count=current.completed_days,
        missed_count=current.missed_days,
        completion_rate=current.completion_rate,
        net_score=current.net_score,
        classification=report.classification.value,
    )


def _trend_section(month: MonthSnapshot) -> TrendSection:
    """The TREND panel: the month's first (up to) four weeks, and the percentage-point
    change between the last of those shown and Week 1 — METRICS CONTRACT §18-20's
    "compared with Week 1" framing. `None` when fewer than two weeks are available at
    all (a month that has barely started), *or* when either endpoint week has no
    achievement figure to compare (e.g. a brand-new goal: `weeks_in_range` still lists
    every calendar week of the month regardless of whether the goal had any eligible
    action yet, so a week-count check alone is not enough — see
    `test_dashboard_new_goal_has_no_fabricated_data`). Never a `TrendPoint` whose figures
    are all `None`: that would fabricate the *presence* of a comparison where none
    exists, the same "absence is not failure" rule every other field in this module
    follows.
    """
    weeks = month.weeks[:4]
    if len(weeks) < 2 or weeks[-1].achievement is None or weeks[0].achievement is None:
        return TrendSection(weeks=weeks, change=None)
    trend = compute_trend(weeks[-1].achievement, weeks[0].achievement)
    return TrendSection(weeks=weeks, change=_trend_point(trend))
