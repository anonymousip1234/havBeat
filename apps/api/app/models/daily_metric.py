from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin


class DailyMetric(Base, UUIDPrimaryKeyMixin):
    """A goal's computed score for one local date under one algorithm version.

    Invariants:

    * ``UNIQUE(goal_id, metric_date, scoring_algorithm_version)`` — a version bump
      writes *new* rows and never rewrites old ones.
    * A row only exists when the score is meaningful. If a goal had **zero eligible
      actions** on a date, the score is NULL by definition and **no row is written** —
      absence means "not applicable", which is materially different from a score of 0.
    """

    __tablename__ = "daily_metrics"
    __table_args__ = (
        UniqueConstraint(
            "goal_id",
            "metric_date",
            "scoring_algorithm_version",
            name="uq_daily_metrics_goal_date_version",
        ),
        CheckConstraint("score >= 0 AND score <= 1", name="score_range"),
        CheckConstraint("eligible_action_count > 0", name="eligible_action_count_positive"),
        Index(
            "ix_daily_metrics_user_id_metric_date_version",
            "user_id",
            "metric_date",
            "scoring_algorithm_version",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    goal_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("goals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    metric_date: Mapped[date] = mapped_column(Date, nullable=False)

    #: Weight-weighted mean completion ratio in [0, 1].
    score: Mapped[Decimal] = mapped_column(Numeric(6, 4), nullable=False)

    #: Actions eligible on this date (always > 0 for a persisted row).
    eligible_action_count: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Eligible actions with a live log whose completion ratio was 1.
    completed_action_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Eligible actions with any live log at all (complete or partial).
    logged_action_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    scoring_algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False, index=True)

    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
