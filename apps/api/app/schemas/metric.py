from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas.common import ORMSchema


class DailyMetricRead(ORMSchema):
    goal_id: uuid.UUID
    metric_date: date
    score: Decimal
    eligible_action_count: int
    completed_action_count: int
    logged_action_count: int
    scoring_algorithm_version: str
    computed_at: datetime


class WeeklyMetricRead(ORMSchema):
    goal_id: uuid.UUID
    week_start_date: date
    score: Decimal
    days_with_data: int
    days_elapsed: int
    perfect_days: int
    scoring_algorithm_version: str
    computed_at: datetime


class GoalSummary(BaseModel):
    """Per-goal rollup inside the cross-goal summary response."""

    goal_id: uuid.UUID
    goal_title: str
    #: NULL when no day in the window had any eligible action.
    average_score: Decimal | None = None
    days_with_data: int = 0
    perfect_days: int = 0
    current_streak: int = Field(
        default=0, description="Consecutive most-recent days scoring a perfect 1.0."
    )


class MetricsSummary(BaseModel):
    """Response for `GET /metrics/summary`."""

    period_start: date
    period_end: date
    scoring_algorithm_version: str
    #: Weight-agnostic mean of the per-goal averages. NULL when there is no data at all.
    overall_average_score: Decimal | None = None
    goals: list[GoalSummary] = Field(default_factory=list)


class MetricVersionRead(ORMSchema):
    version: str
    is_active: bool
    description: str | None
    created_at: datetime
