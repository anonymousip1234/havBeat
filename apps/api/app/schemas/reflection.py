from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import Field

from app.schemas.common import ORMSchema, Schema


class ReflectionCreate(Schema):
    content: str = Field(min_length=1, max_length=10_000)
    goal_id: uuid.UUID | None = None
    mood: int | None = Field(default=None, ge=1, le=5)
    #: Advisory, same rule as action logs: server-computed, must be today or earlier.
    local_date: date | None = None


class ReflectionUpdate(Schema):
    """Reflections are ordinary mutable prose, unlike action logs.

    They are *narrative*, not evidence — nothing is scored from them — so editing in
    place is fine. `local_date` remains frozen.
    """

    content: str | None = Field(default=None, min_length=1, max_length=10_000)
    mood: int | None = Field(default=None, ge=1, le=5)


class ReflectionRead(ORMSchema):
    id: uuid.UUID
    user_id: uuid.UUID
    goal_id: uuid.UUID | None
    local_date: date
    content: str
    mood: int | None
    created_at: datetime
    updated_at: datetime
