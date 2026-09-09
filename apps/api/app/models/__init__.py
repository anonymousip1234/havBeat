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
from app.models.email_verification_token import EmailVerificationToken
from app.models.enums import (
    ActionCadence,
    ActionLogStatus,
    AIMessageRole,
    AuditActor,
    Challenge,
    FocusArea,
    GoalDurationBand,
    GoalStatus,
    InsightKind,
    InsightSeverity,
    InsightStatus,
    LifeStage,
    MotivationStyle,
    OnboardingStage,
    OnboardingStatus,
    ProposalKind,
    ProposalStatus,
    ReflectionTimePreference,
)
from app.models.goal import Goal
from app.models.insight import Insight
from app.models.metric_version import MetricVersion
from app.models.onboarding_profile import OnboardingProfile
from app.models.password_reset_token import PasswordResetToken
from app.models.reflection import Reflection
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.models.user_challenge import UserChallenge
from app.models.user_focus_area import UserFocusArea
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
    "Challenge",
    "DailyMetric",
    "EmailVerificationToken",
    "FocusArea",
    "Goal",
    "GoalDurationBand",
    "GoalStatus",
    "Insight",
    "InsightKind",
    "InsightSeverity",
    "InsightStatus",
    "LifeStage",
    "MetricVersion",
    "MotivationStyle",
    "OnboardingProfile",
    "OnboardingStage",
    "OnboardingStatus",
    "PasswordResetToken",
    "ProposalKind",
    "ProposalStatus",
    "Reflection",
    "ReflectionTimePreference",
    "RefreshToken",
    "User",
    "UserChallenge",
    "UserFocusArea",
    "WeeklyMetric",
]
