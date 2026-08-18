from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import Field, model_validator

from app.models.enums import ActionLogStatus
from app.schemas.common import ORMSchema, Schema


class ActionLogCreate(Schema):
    """Create (or correct) a log for one action on one local day.

    `local_date` is **optional and advisory**. The server computes the authoritative
    value from the caller's `user.timezone`; if a value is supplied it is only accepted
    when it equals the current local day or an earlier one (never the future, and never
    beyond a small backfill window). See `docs/security.md`.
    """

    action_id: uuid.UUID
    status: ActionLogStatus
    local_date: date | None = Field(
        default=None,
        description=(
            "Optional client hint for backfilling an earlier day. Must be today or "
            "earlier in the user's own timezone."
        ),
    )
    quantity: Decimal | None = Field(default=None, ge=0, le=Decimal("999999.999"))
    note: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _check_quantity(self) -> ActionLogCreate:
        if self.status is ActionLogStatus.PARTIAL and self.quantity is None:
            raise ValueError("quantity is required when status is 'partial'")
        return self


class ActionLogRead(ORMSchema):
    id: uuid.UUID
    user_id: uuid.UUID
    action_id: uuid.UUID
    goal_id: uuid.UUID
    local_date: date
    logged_at: datetime
    status: ActionLogStatus
    quantity: Decimal | None
    completion_ratio: Decimal
    note: str | None
    superseded_by_id: uuid.UUID | None
    created_at: datetime


class ActionLogWithMetric(ORMSchema):
    """A written log plus the daily metric its write recomputed, in the same transaction."""

    log: ActionLogRead
    #: NULL when the goal had zero eligible actions that day, in which case no
    #: `daily_metrics` row exists either.
    daily_score: Decimal | None = None
    scoring_algorithm_version: str
    superseded_log_id: uuid.UUID | None = Field(
        default=None,
        description="Set when this write corrected an existing log for the same day.",
    )
