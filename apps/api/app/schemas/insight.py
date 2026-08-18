from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from app.models.enums import InsightKind, InsightSeverity, InsightStatus
from app.schemas.common import ORMSchema, Schema


class InsightRead(ORMSchema):
    id: uuid.UUID
    user_id: uuid.UUID
    goal_id: uuid.UUID | None
    kind: InsightKind
    severity: InsightSeverity
    status: InsightStatus
    title: str
    body: str
    period_start: date
    period_end: date
    evidence: dict[str, Any]
    scoring_algorithm_version: str
    created_at: datetime
    updated_at: datetime


class InsightUpdate(Schema):
    """The only mutable field: whether the user has acknowledged or dismissed it."""

    status: InsightStatus
