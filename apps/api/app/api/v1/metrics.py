"""Metric read endpoints.

Note the `?version=` parameter. Metric rows are immutable per algorithm version, so
requesting an old version is how you inspect exactly what the product told a user last
month, even after the formula has changed.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import CurrentUser, DbSession, OwnedGoal
from app.schemas.common import ErrorResponse
from app.schemas.dashboard import GoalAnalysisDashboard
from app.schemas.metric import (
    DailyMetricRead,
    MetricsSummary,
    MetricVersionRead,
    WeeklyMetricRead,
)
from app.services.dashboard_service import DashboardService
from app.services.metrics_service import MetricsService
from app.services.scoring_service import current_local_date, resolve_timezone

router = APIRouter(
    tags=["metrics"],
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)


def get_metrics_service(session: DbSession) -> MetricsService:
    return MetricsService(session)


def get_dashboard_service(session: DbSession) -> DashboardService:
    return DashboardService(session)


ServiceDep = Annotated[MetricsService, Depends(get_metrics_service)]
DashboardServiceDep = Annotated[DashboardService, Depends(get_dashboard_service)]

VersionQuery = Annotated[
    str | None,
    Query(
        description=(
            "Scoring algorithm version. Defaults to the currently active version. "
            "Specify an older version to read historical rows exactly as computed."
        )
    ),
]


def _default_window(user_timezone: str, days: int) -> tuple[date, date]:
    today = current_local_date(resolve_timezone(user_timezone))
    return today - timedelta(days=days - 1), today


@router.get(
    "/goals/{goal_id}/metrics/daily",
    response_model=list[DailyMetricRead],
    summary="Daily scores for a goal",
)
async def goal_daily_metrics(
    goal: OwnedGoal,
    user: CurrentUser,
    service: ServiceDep,
    start_date: Annotated[
        date | None, Query(description="Inclusive. Defaults to 30 days ago.")
    ] = None,
    end_date: Annotated[date | None, Query(description="Inclusive. Defaults to today.")] = None,
    version: VersionQuery = None,
) -> list[DailyMetricRead]:
    """Daily scores, ascending by date.

    Days on which the goal had **no eligible action** have no row at all — absence means
    "not applicable", which is deliberately different from a score of 0.
    """
    default_start, default_end = _default_window(user.timezone, 30)
    rows, _version = await service.daily_metrics(
        goal_id=goal.id,
        user_id=user.id,
        start=start_date or default_start,
        end=end_date or default_end,
        version=version,
    )
    return [DailyMetricRead.model_validate(row) for row in rows]


@router.get(
    "/goals/{goal_id}/metrics/weekly",
    response_model=list[WeeklyMetricRead],
    summary="Weekly scores for a goal",
)
async def goal_weekly_metrics(
    goal: OwnedGoal,
    user: CurrentUser,
    service: ServiceDep,
    start_date: Annotated[
        date | None, Query(description="Inclusive. Defaults to 12 weeks ago.")
    ] = None,
    end_date: Annotated[date | None, Query(description="Inclusive. Defaults to today.")] = None,
    version: VersionQuery = None,
) -> list[WeeklyMetricRead]:
    """ISO-week (Monday-anchored) scores, ascending.

    A week's score is the mean of its *defined* daily scores; undefined days are excluded
    rather than counted as zero.
    """
    default_start, default_end = _default_window(user.timezone, 7 * 12)
    rows, _version = await service.weekly_metrics(
        goal_id=goal.id,
        user_id=user.id,
        start=start_date or default_start,
        end=end_date or default_end,
        version=version,
    )
    return [WeeklyMetricRead.model_validate(row) for row in rows]


@router.get(
    "/metrics/summary",
    response_model=MetricsSummary,
    summary="Cross-goal summary",
)
async def metrics_summary(
    user: CurrentUser,
    service: ServiceDep,
    start_date: Annotated[
        date | None, Query(description="Inclusive. Defaults to 30 days ago.")
    ] = None,
    end_date: Annotated[date | None, Query(description="Inclusive. Defaults to today.")] = None,
    version: VersionQuery = None,
) -> MetricsSummary:
    """Per-goal averages, perfect-day counts, and current streaks over a window."""
    default_start, default_end = _default_window(user.timezone, 30)
    return await service.summary(
        user_id=user.id,
        start=start_date or default_start,
        end=end_date or default_end,
        version=version,
    )


@router.get(
    "/metrics/versions",
    response_model=list[MetricVersionRead],
    summary="List scoring algorithm versions",
)
async def list_versions(user: CurrentUser, service: ServiceDep) -> list[MetricVersionRead]:
    """Every registered scoring version, so a client can offer historical comparisons."""
    rows = await service.versions.list_all()
    return [MetricVersionRead.model_validate(row) for row in rows]


@router.get(
    "/goals/{goal_id}/dashboard",
    response_model=GoalAnalysisDashboard,
    summary="Goal Analysis dashboard",
)
async def goal_dashboard(
    goal: OwnedGoal,
    user: CurrentUser,
    service: DashboardServiceDep,
    version: VersionQuery = None,
) -> GoalAnalysisDashboard:
    """Today / this week / this month / actions / trend, for one goal.

    Every figure here is deterministic — the same `daily_metrics` / `weekly_metrics`
    engine every other endpoint on this router reads from, just composed into the five
    questions the dashboard answers. There is no AI-generated content in this response.
    """
    return await service.goal_analysis(
        goal=goal, user_id=user.id, timezone_name=user.timezone, version=version
    )
