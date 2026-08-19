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


class WeeklyMetric(Base, UUIDPrimaryKeyMixin):
    """A goal's rolled-up score for one ISO week (Monday-anchored).

    The weekly score is the mean of the daily scores that exist for the week — days with
    no eligible actions are excluded from both numerator and denominator rather than
    counted as zero, so a week where a goal simply had not started yet does not drag the
    average down.

    Same versioning invariant as :class:`~app.models.daily_metric.DailyMetric`:
    ``UNIQUE(goal_id, week_start_date, scoring_algorithm_version)``.

    ``eligible_action_count`` through ``net_action_score`` are an **additive** extension
    (METRICS CONTRACT §7-8): the *sum* of the corresponding :class:`DailyMetric` counts
    across the week's days-with-data, and a **sum-based** completion rate — deliberately
    not the mean of the daily ``completion_rate`` values, per the contract's explicit
    "sum(completed)/sum(eligible), not average(daily %)" rule. Nullable for the same
    reason as on ``DailyMetric``: a week whose underlying days have not yet been
    backfilled with the new daily fields has nothing to sum yet.
    """

    __tablename__ = "weekly_metrics"
    __table_args__ = (
        UniqueConstraint(
            "goal_id",
            "week_start_date",
            "scoring_algorithm_version",
            name="uq_weekly_metrics_goal_week_version",
        ),
        CheckConstraint("score >= 0 AND score <= 1", name="score_range"),
        CheckConstraint("days_with_data > 0", name="days_with_data_positive"),
        CheckConstraint(
            "eligible_action_count IS NULL OR eligible_action_count > 0",
            name="eligible_action_count_positive",
        ),
        CheckConstraint("missed_action_count >= 0", name="missed_action_count_non_negative"),
        CheckConstraint("partial_action_count >= 0", name="partial_action_count_non_negative"),
        CheckConstraint(
            "completion_rate IS NULL OR (completion_rate >= 0 AND completion_rate <= 1)",
            name="completion_rate_range",
        ),
        # NULL-safe, same reasoning as DailyMetric.action_count_partition.
        CheckConstraint(
            "completed_action_count + missed_action_count + partial_action_count "
            "= eligible_action_count",
            name="action_count_partition",
        ),
        CheckConstraint(
            "net_action_score IS NULL OR "
            "(net_action_score >= -eligible_action_count "
            "AND net_action_score <= eligible_action_count)",
            name="net_action_score_range",
        ),
        Index(
            "ix_weekly_metrics_user_id_week_start_date_version",
            "user_id",
            "week_start_date",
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

    #: Monday of the ISO week, in the user's local calendar.
    week_start_date: Mapped[date] = mapped_column(Date, nullable=False)

    score: Mapped[Decimal] = mapped_column(Numeric(6, 4), nullable=False)

    #: Number of days in the week that produced a daily score (always > 0).
    days_with_data: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Days in the week that had elapsed at computation time (1-7).
    days_elapsed: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Days scoring a perfect 1.0.
    perfect_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    #: Sum of the week's daily `eligible_action_count`. NULL until every contributing day
    #: has the new daily fields (see class docstring).
    eligible_action_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completed_action_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    missed_action_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    partial_action_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: sum(completion credit) / sum(eligible), unweighted. See class docstring.
    completion_rate: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    #: Σ of the week's `daily_action_score` values.
    net_action_score: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)

    scoring_algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False, index=True)

    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
