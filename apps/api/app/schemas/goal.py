from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import Field, model_validator

from app.models.enums import GoalStatus
from app.schemas.common import ORMSchema, Schema


class GoalCreate(Schema):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    start_date: date
    target_date: date | None = None
    status: GoalStatus = GoalStatus.ACTIVE

    @model_validator(mode="after")
    def _check_dates(self) -> GoalCreate:
        if self.target_date is not None and self.target_date < self.start_date:
            raise ValueError("target_date must not be before start_date")
        return self


class GoalUpdate(Schema):
    """Partial update. `start_date` is intentionally immutable.

    Moving a goal's start date would retroactively change which days its actions were
    eligible on, silently rewriting historical scores. Adjust the individual actions'
    dates instead.
    """

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    target_date: date | None = None
    status: GoalStatus | None = None


class GoalRead(ORMSchema):
    id: uuid.UUID
    user_id: uuid.UUID
    title: str
    description: str | None
    status: GoalStatus
    start_date: date
    target_date: date | None
    created_at: datetime
    updated_at: datetime


class GoalWithStats(GoalRead):
    """A goal plus cheap rollups, for list views that would otherwise N+1."""

    action_count: int = Field(default=0, description="Live (non-deleted) actions.")
    latest_daily_score: float | None = Field(
        default=None, description="Most recent daily score under the active algorithm version."
    )
    latest_score_date: date | None = None
