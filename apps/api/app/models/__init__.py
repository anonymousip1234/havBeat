"""SQLAlchemy ORM models.

Importing this package registers every model on ``Base.metadata``, which is what
Alembic autogenerate and the test schema bootstrap both rely on. Keep the
``__all__`` list exhaustive.
"""

from __future__ import annotations

from app.db.base import Base
from app.models.action import Action
from app.models.action_log import ActionLog
from app.models.ai_conversation import AIConversation
from app.models.ai_insight import AIInsight
from app.models.ai_message import AIMessage
from app.models.ai_mutation_proposal import AIMutationProposal
from app.models.audit_log import AuditLog
from app.models.daily_metric import DailyMetric
from app.models.enums import (
    ActionCadence,
    ActionLogStatus,
    AIMessageRole,
    AuditActor,
    GoalStatus,
    InsightKind,
    InsightSeverity,
    InsightStatus,
    ProposalKind,
    ProposalStatus,
)
from app.models.goal import Goal
from app.models.insight import Insight
from app.models.metric_version import MetricVersion
from app.models.reflection import Reflection
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.models.weekly_metric import WeeklyMetric

__all__ = [
    "AIConversation",
    "AIInsight",
    "AIMessage",
    "AIMessageRole",
    "AIMutationProposal",
    "Action",
    "ActionCadence",
    "ActionLog",
    "ActionLogStatus",
    "AuditActor",
    "AuditLog",
    "Base",
    "DailyMetric",
    "Goal",
    "GoalStatus",
    "Insight",
    "InsightKind",
    "InsightSeverity",
    "InsightStatus",
    "MetricVersion",
    "ProposalKind",
    "ProposalStatus",
    "Reflection",
    "RefreshToken",
    "User",
    "WeeklyMetric",
]
