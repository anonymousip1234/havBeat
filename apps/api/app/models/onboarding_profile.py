from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import (
    GoalDurationBand,
    LifeStage,
    MotivationStyle,
    OnboardingStage,
    OnboardingStatus,
    ReflectionTimePreference,
    pg_enum,
)

if TYPE_CHECKING:
    from app.models.user import User

#: Length limits enforced twice: here as a database CHECK (the last line of defense
#: against anything that bypasses the service, e.g. a data migration or a bug), and in
#: `app.services.onboarding_service` (the first, so a bad request never reaches SQL).
FUTURE_YOU_MAX_LENGTH = 2000
PRIDE_STATEMENT_MAX_LENGTH = 1000


class OnboardingProfile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One row per user: onboarding progress plus the personalization it collects.

    Deliberately not a JSON blob - every field here is a real, independently-queryable
    domain concept, which is what makes future segmentation possible without parsing
    free-form JSON. The two multi-select answers (focus areas, challenges) live in
    their own tables (:class:`~app.models.user_focus_area.UserFocusArea`,
    :class:`~app.models.user_challenge.UserChallenge`) because "up to 3, no duplicates"
    is exactly what a normalized child table with a unique constraint enforces for
    free, at the database level, rather than as an application-only rule.

    `primary_goal_id` is the resumability anchor for the goal-creation step: once set,
    re-submitting that step is a no-op rather than a second `GoalService.create_goal`
    call, which is what stops a page refresh or a retried request from creating a
    duplicate onboarding goal.

    `future_you_statement` / `pride_statement` are user-authored, untrusted free text -
    stored as-is here, and wrapped via `app.ai.prompts.wrap_user_text` only at the
    point an AI feature actually consumes them (not implemented in this phase).
    """

    __tablename__ = "onboarding_profiles"
    __table_args__ = (
        CheckConstraint(
            "future_you_statement IS NULL OR "
            f"char_length(future_you_statement) BETWEEN 1 AND {FUTURE_YOU_MAX_LENGTH}",
            name="future_you_statement_length",
        ),
        CheckConstraint(
            "pride_statement IS NULL OR "
            f"char_length(pride_statement) BETWEEN 1 AND {PRIDE_STATEMENT_MAX_LENGTH}",
            name="pride_statement_length",
        ),
    )

    #: One profile per user. `unique=True, index=True` mirrors `User.email` - a unique
    #: index rather than a bare unique constraint, so it doubles as the lookup index.
    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    status: Mapped[OnboardingStatus] = mapped_column(
        pg_enum(OnboardingStatus, "onboarding_status"),
        nullable=False,
        default=OnboardingStatus.NOT_STARTED,
    )
    #: Which stage the user should resume at. Monotonic - see OnboardingStage.
    current_stage: Mapped[OnboardingStage] = mapped_column(
        pg_enum(OnboardingStage, "onboarding_stage"),
        nullable=False,
        default=OnboardingStage.ABOUT_YOU,
    )

    #: Life stage / role. Never demographic, never exclusive with anything else about
    #: the person - see LifeStage's docstring.
    life_stage: Mapped[LifeStage | None] = mapped_column(
        pg_enum(LifeStage, "life_stage"), nullable=True
    )

    future_you_statement: Mapped[str | None] = mapped_column(Text, nullable=True)
    pride_statement: Mapped[str | None] = mapped_column(Text, nullable=True)

    #: The user's stated duration intent for their onboarding goal. Recorded here
    #: rather than on `Goal` itself, since goals created outside onboarding (directly
    #: via REST, or via an AI-confirmed proposal) have no such concept - see
    #: `app.services.onboarding_service.default_target_date` for how it maps onto the
    #: goal's `target_date`.
    primary_goal_duration_band: Mapped[GoalDurationBand | None] = mapped_column(
        pg_enum(GoalDurationBand, "goal_duration_band"), nullable=True
    )
    #: Set once the onboarding goal is created, via the existing GoalService. NULL means
    #: "not created yet". `SET NULL` on goal deletion so a stale reference is impossible;
    #: it does not cascade-delete the profile, since onboarding history should survive
    #: the user later deleting that goal.
    primary_goal_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("goals.id", ondelete="SET NULL"), nullable=True
    )

    reflection_time_preference: Mapped[ReflectionTimePreference | None] = mapped_column(
        pg_enum(ReflectionTimePreference, "reflection_time_preference"), nullable=True
    )
    #: A 24-hour "HH:MM" **local** wall-clock time (e.g. "22:30") - a plain string, not
    #: a `Time`/`DateTime` column, precisely so nothing here ever bakes in a UTC offset.
    #: Like `action_logs.local_date`, it is always interpreted against the user's own
    #: `User.timezone` at the point it is used, and changing that timezone later never
    #: rewrites this value. Only meaningful when `reflection_time_preference is CUSTOM`;
    #: both that pairing rule and the HH:MM format are enforced in the service rather
    #: than a cross-column CHECK, matching how `ActionCreate` validates the analogous
    #: `unit` / `target_quantity` pairing in the schema layer instead.
    reflection_time_custom: Mapped[str | None] = mapped_column(String(64), nullable=True)
    motivation_style: Mapped[MotivationStyle | None] = mapped_column(
        pg_enum(MotivationStyle, "motivation_style"), nullable=True
    )

    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User] = relationship(back_populates="onboarding_profile")
