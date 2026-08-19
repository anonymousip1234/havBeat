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


# --------------------------------------------------------------------------- #
# Onboarding
# --------------------------------------------------------------------------- #


class OnboardingStatus(StrEnum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


class OnboardingStage(StrEnum):
    """Where a user should resume the guided flow.

    Ordered and monotonic: :meth:`~app.services.onboarding_service.OnboardingService`
    only ever moves ``current_stage`` forward, so editing an earlier, already-completed
    stage later never regresses where a resumed session lands.
    """

    ABOUT_YOU = "about_you"
    WHAT_MATTERS = "what_matters"
    CHALLENGES = "challenges"
    FUTURE_YOU = "future_you"
    GOAL = "goal"
    ACTIONS = "actions"
    CHECK_IN_INTRO = "check_in_intro"
    COMPLETE = "complete"


class LifeStage(StrEnum):
    """'What best describes you' - a role, not a demographic.

    Deliberately the *only* axis onboarding uses to segment who a user is. A user can
    simultaneously be a professional, a parent, and an entrepreneur, so this is not
    exclusive with anything else about them, and nothing else about them (e.g. gender,
    if ever collected) is allowed to gate which of these values is available.
    """

    STUDENT = "student"
    PROFESSIONAL = "professional"
    ENTREPRENEUR = "entrepreneur"
    PERSONAL_GROWTH = "personal_growth"
    OTHER = "other"


class FocusArea(StrEnum):
    """'What matters most to you right now' - up to 3 per user, see UserFocusArea."""

    EDUCATION = "education"
    CAREER_GROWTH = "career_growth"
    LEARNING_SKILLS = "learning_skills"
    FINANCE = "finance"
    HEALTH_FITNESS = "health_fitness"
    HEALTHY_LIFESTYLE = "healthy_lifestyle"
    MENTAL_WELLBEING = "mental_wellbeing"
    DISCIPLINE_TIME_MANAGEMENT = "discipline_time_management"
    BUSINESS = "business"
    RELATIONSHIPS_FAMILY = "relationships_family"
    PERSONAL_GROWTH = "personal_growth"
    OTHER = "other"


class Challenge(StrEnum):
    """'What usually gets in the way of your goals' - up to 3 per user.

    Self-reported friction, not a diagnosis: never treated as a psychological or
    medical claim anywhere downstream, and never used to infer sensitive attributes.
    """

    CONSISTENCY = "consistency"
    DISTRACTION = "distraction"
    PROCRASTINATION = "procrastination"
    TOO_MANY_GOALS = "too_many_goals"
    NO_CLEAR_PLAN = "no_clear_plan"
    LOSES_MOTIVATION = "loses_motivation"
    TIME_MANAGEMENT = "time_management"
    NO_TRACKING = "no_tracking"
    UNSURE = "unsure"
    MAINTENANCE = "maintenance"
    OTHER = "other"


class GoalDurationBand(StrEnum):
    """The onboarding duration question, mapped onto ``Goal.target_date``.

    See :func:`app.services.onboarding_service.default_target_date` for the mapping.
    """

    SHORT_TERM = "short_term"
    MEDIUM_TERM = "medium_term"
    LONG_TERM = "long_term"


class ReflectionTimePreference(StrEnum):
    BEFORE_SLEEP = "before_sleep"
    EVENING = "evening"
    CUSTOM = "custom"


class MotivationStyle(StrEnum):
    GENTLE = "gentle"
    DIRECT = "direct"
    DATA_DRIVEN = "data_driven"
    MIXED = "mixed"
