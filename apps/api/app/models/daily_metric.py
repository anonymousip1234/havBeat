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

    ``missed_action_count`` / ``partial_action_count`` / ``completion_rate`` /
    ``daily_action_score`` are an **additive** extension of the ``v1`` formula (see
    METRICS CONTRACT, Phase B): they do not change what ``score`` means or how it is
    computed, and they are populated together, by the same ``v1`` pass, from the same
    frozen inputs. They are nullable — not defaulted to 0 — because a pre-existing row
    written before this extension shipped genuinely has not had them computed yet, and
    a `0` there would misrepresent "no momentum" as "not yet computed" would; a row only
    gets them once :func:`~app.services.scoring_service.compute_daily_score` (re)computes
    it, e.g. via :meth:`~app.services.scoring_service.ScoringService.recompute_range`.

    * ``completed_action_count + missed_action_count + partial_action_count =
      eligible_action_count`` whenever the new columns are populated — the three buckets
      exhaustively partition the eligible set (COMPLETED / MISSED / PARTIAL; NOT_SCHEDULED
      actions are excluded from ``eligible_action_count`` entirely, never counted here).
    * ``completion_rate`` is the **unweighted** credit-weighted mean of completion ratios
      over eligible actions — deliberately independent of ``action.weight``, unlike
      ``score``. It reduces to ``completed_action_count / eligible_action_count`` exactly
      whenever no action that day is ``PARTIAL``.
    * ``daily_action_score`` (DAS) is the momentum metric: each eligible action
      contributes ``2 * completion_ratio - 1`` (so a full completion is +1, a miss is -1,
      and a partial log interpolates linearly between them), summed. For an all-or-nothing
      day this is exactly ``completed_action_count - missed_action_count``.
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
        CheckConstraint("missed_action_count >= 0", name="missed_action_count_non_negative"),
        CheckConstraint("partial_action_count >= 0", name="partial_action_count_non_negative"),
        CheckConstraint(
            "completion_rate IS NULL OR (completion_rate >= 0 AND completion_rate <= 1)",
            name="completion_rate_range",
        ),
        # NULL-safe: automatically satisfied while the new columns are unbackfilled on a
        # legacy row, since any operand being NULL makes the whole comparison NULL (and a
        # CHECK constraint only rejects an explicit FALSE).
        CheckConstraint(
            "completed_action_count + missed_action_count + partial_action_count "
            "= eligible_action_count",
            name="action_count_partition",
        ),
        CheckConstraint(
            "daily_action_score IS NULL OR "
            "(daily_action_score >= -eligible_action_count "
            "AND daily_action_score <= eligible_action_count)",
            name="daily_action_score_range",
        ),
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

    #: Eligible actions whose completion ratio is 0 — either an explicit `skipped` log or
    #: no live log at all on an elapsed day. NULL on a row computed before this column
    #: existed and not yet backfilled (see class docstring) — never fabricated as 0.
    missed_action_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: Eligible actions with 0 < completion ratio < 1 (quantified actions logged partially).
    partial_action_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: Unweighted mean completion ratio over eligible actions, in [0, 1]. Independent of
    #: `action.weight` — deliberately a different number from `score`. See class docstring.
    completion_rate: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    #: Momentum: Σ(2 * completion_ratio - 1) over eligible actions. See class docstring.
    daily_action_score: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)

    scoring_algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False, index=True)

    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
