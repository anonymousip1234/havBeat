"""Enumerations shared by models and schemas.

These are stored as native PostgreSQL enum types. Adding a value later requires an
``ALTER TYPE ... ADD VALUE`` migration - deliberate friction, since these values leak
into stored metrics and audit history.

Use :func:`pg_enum` to map one of these onto a column. It pins ``values_callable`` so the
database stores the enum *values* (``'user'``) rather than SQLAlchemy's default of member
*names* (``'USER'``). Without it, raw SQL and analytics queries would see a different
spelling than the API returns, which is a subtle and lasting source of confusion.
"""

from __future__ import annotations

from enum import StrEnum

from sqlalchemy import Enum as SAEnum


def pg_enum[EnumT: StrEnum](enum_cls: type[EnumT], name: str) -> SAEnum:
    """A native PostgreSQL enum type storing the members' string values."""
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=True,
        validate_strings=True,
        values_callable=lambda cls: [member.value for member in cls],
    )


class GoalStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    ACHIEVED = "achieved"
    ARCHIVED = "archived"


class ActionCadence(StrEnum):
    """Only daily cadence is supported. Weekly/custom cadences are explicitly out of scope."""

    DAILY = "daily"


class ActionLogStatus(StrEnum):
    COMPLETED = "completed"
    PARTIAL = "partial"
    SKIPPED = "skipped"


class InsightKind(StrEnum):
    STREAK = "streak"
    SLIPPAGE = "slippage"
    STALLED_GOAL = "stalled_goal"
    CONSISTENCY = "consistency"
    MILESTONE = "milestone"


class InsightSeverity(StrEnum):
    INFO = "info"
    NOTICE = "notice"
    WARNING = "warning"


class InsightStatus(StrEnum):
    NEW = "new"
    ACKNOWLEDGED = "acknowledged"
    DISMISSED = "dismissed"


class AIMessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"
    SYSTEM = "system"


class ProposalStatus(StrEnum):
    PENDING_CONFIRMATION = "pending_confirmation"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    EXPIRED = "expired"
    FAILED = "failed"


class ProposalKind(StrEnum):
    CREATE_GOAL = "create_goal"
    CREATE_ACTION = "create_action"
    UPDATE_ACTION = "update_action"


class AuditActor(StrEnum):
    USER = "user"
    AI = "ai"
    SYSTEM = "system"
