from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import Field, model_validator

from app.models.enums import ActionCadence
from app.schemas.common import ORMSchema, Schema


class ActionCreate(Schema):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    #: Only daily cadence is supported.
    cadence: ActionCadence = ActionCadence.DAILY
    weight: Decimal = Field(default=Decimal("1.00"), gt=0, le=Decimal("9999.99"))
    #: Omit for a binary done/not-done action; set for quantified ones ("run 5 km").
    target_quantity: Decimal | None = Field(default=None, gt=0, le=Decimal("999999.999"))
    unit: str | None = Field(default=None, max_length=32)
    start_date: date
    end_date: date | None = None

    @model_validator(mode="after")
    def _check(self) -> ActionCreate:
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        if self.unit is not None and self.target_quantity is None:
            raise ValueError("unit is only meaningful together with target_quantity")
        return self


class ActionUpdate(Schema):
    """Partial update.

    `start_date` is immutable for the same reason a goal's is: changing it would rewrite
    which historical days the action was eligible on. Use `end_date` to stop an action,
    or `is_active=false` to pause it from today onward.
    """

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    weight: Decimal | None = Field(default=None, gt=0, le=Decimal("9999.99"))
    target_quantity: Decimal | None = Field(default=None, gt=0, le=Decimal("999999.999"))
    unit: str | None = Field(default=None, max_length=32)
    end_date: date | None = None
    #: `false` pauses the action (eligibility ends today); `true` resumes it.
    is_active: bool | None = None


class ActionRead(ORMSchema):
    id: uuid.UUID
    user_id: uuid.UUID
    goal_id: uuid.UUID
    title: str
    description: str | None
    cadence: ActionCadence
    weight: Decimal
    target_quantity: Decimal | None
    unit: str | None
    start_date: date
    end_date: date | None
    is_active: bool
    created_at: datetime
    updated_at: datetime
