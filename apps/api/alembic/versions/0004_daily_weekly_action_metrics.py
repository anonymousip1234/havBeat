"""Daily/weekly action metrics: DAS, completion rate, missed/partial counts.

Additive extension of the ``v1`` formula (METRICS CONTRACT, Phase B) — it does **not**
change what the existing ``daily_metrics.score`` / ``weekly_metrics.score`` columns mean
or how they are computed. Every row (existing and future) keeps its current
``scoring_algorithm_version`` value; there is no version bump here, because nothing that
version already describes has changed. See ``app/models/daily_metric.py`` and
``app/models/weekly_metric.py`` for the full field-by-field rationale.

New columns, on both tables:

* ``missed_action_count`` / ``partial_action_count`` - alongside the existing
  ``completed_action_count``, these three exhaustively partition
  ``eligible_action_count`` (COMPLETED / MISSED / PARTIAL). Enforced by the
  ``*_action_count_partition`` check constraint.
* ``completion_rate`` - the new, **unweighted** achievement metric (credit-weighted mean
  of completion ratios), independent of ``action.weight``. Deliberately a different
  number from the existing weighted ``score``.
* ``daily_metrics.daily_action_score`` / ``weekly_metrics.net_action_score`` - the new
  momentum metric (DAS): +1 per fully completed eligible action, -1 per missed one,
  linearly interpolated for a partial one.

All four/six new columns are **nullable, with no default**. A row written before this
migration genuinely has not had them computed yet - a `0` would misrepresent "not yet
computed" as "zero momentum", which is exactly the "absence means not applicable"
mistake this codebase is careful never to make elsewhere (see
``eligible_action_count`` on both tables, and ``daily_metrics`` not existing at all for
a zero-eligible day). Backfilling historical rows is an operational task using the
already-existing ``ScoringService.recompute_range`` - not part of this migration, which
only needs to leave the schema in a state where that backfill is possible and where
freshly-written rows are always fully populated by the application layer.

The ``metric_versions`` row for ``v1`` is not touched: its description still accurately
describes what it always described (the weighted score formula); the new fields are
documented in the model and in the METRICS CONTRACT, not in that row.

Revision ID: 0004_daily_weekly_action_metrics
Revises: 0003_onboarding_profile
Create Date: 2026-08-19

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_daily_weekly_action_metrics"
down_revision: str | None = "0003_onboarding_profile"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- daily_metrics ---------------------------------------------------
    op.add_column("daily_metrics", sa.Column("missed_action_count", sa.Integer(), nullable=True))
    op.add_column("daily_metrics", sa.Column("partial_action_count", sa.Integer(), nullable=True))
    op.add_column("daily_metrics", sa.Column("completion_rate", sa.Numeric(6, 4), nullable=True))
    op.add_column("daily_metrics", sa.Column("daily_action_score", sa.Numeric(8, 4), nullable=True))

    # NOTE: `create_check_constraint`'s first argument goes through the same
    # naming-convention templating as the ORM's `CheckConstraint(name=...)` (both are
    # bound to `Base.metadata`'s convention via `alembic/env.py`) — pass the short name
    # that appears in the model, *not* the fully-qualified `ck_<table>_...` form, or the
    # convention prefixes it a second time.
    op.create_check_constraint(
        "missed_action_count_non_negative",
        "daily_metrics",
        "missed_action_count >= 0",
    )
    op.create_check_constraint(
        "partial_action_count_non_negative",
        "daily_metrics",
        "partial_action_count >= 0",
    )
    op.create_check_constraint(
        "completion_rate_range",
        "daily_metrics",
        "completion_rate IS NULL OR (completion_rate >= 0 AND completion_rate <= 1)",
    )
    op.create_check_constraint(
        "action_count_partition",
        "daily_metrics",
        "completed_action_count + missed_action_count + partial_action_count "
        "= eligible_action_count",
    )
    op.create_check_constraint(
        "daily_action_score_range",
        "daily_metrics",
        "daily_action_score IS NULL OR "
        "(daily_action_score >= -eligible_action_count "
        "AND daily_action_score <= eligible_action_count)",
    )

    # --- weekly_metrics ----------------------------------------------------
    op.add_column("weekly_metrics", sa.Column("eligible_action_count", sa.Integer(), nullable=True))
    op.add_column(
        "weekly_metrics", sa.Column("completed_action_count", sa.Integer(), nullable=True)
    )
    op.add_column("weekly_metrics", sa.Column("missed_action_count", sa.Integer(), nullable=True))
    op.add_column("weekly_metrics", sa.Column("partial_action_count", sa.Integer(), nullable=True))
    op.add_column("weekly_metrics", sa.Column("completion_rate", sa.Numeric(6, 4), nullable=True))
    op.add_column("weekly_metrics", sa.Column("net_action_score", sa.Numeric(8, 4), nullable=True))

    op.create_check_constraint(
        "eligible_action_count_positive",
        "weekly_metrics",
        "eligible_action_count IS NULL OR eligible_action_count > 0",
    )
    op.create_check_constraint(
        "missed_action_count_non_negative",
        "weekly_metrics",
        "missed_action_count >= 0",
    )
    op.create_check_constraint(
        "partial_action_count_non_negative",
        "weekly_metrics",
        "partial_action_count >= 0",
    )
    op.create_check_constraint(
        "completion_rate_range",
        "weekly_metrics",
        "completion_rate IS NULL OR (completion_rate >= 0 AND completion_rate <= 1)",
    )
    op.create_check_constraint(
        "action_count_partition",
        "weekly_metrics",
        "completed_action_count + missed_action_count + partial_action_count "
        "= eligible_action_count",
    )
    op.create_check_constraint(
        "net_action_score_range",
        "weekly_metrics",
        "net_action_score IS NULL OR "
        "(net_action_score >= -eligible_action_count "
        "AND net_action_score <= eligible_action_count)",
    )


def downgrade() -> None:
    # NOTE: like `create_check_constraint`, `drop_constraint`'s name argument is also run
    # through the naming convention here — pass the same short name used above, not the
    # fully-qualified `ck_<table>_...` form.

    # weekly_metrics
    op.drop_constraint("net_action_score_range", "weekly_metrics", type_="check")
    op.drop_constraint("action_count_partition", "weekly_metrics", type_="check")
    op.drop_constraint("completion_rate_range", "weekly_metrics", type_="check")
    op.drop_constraint("partial_action_count_non_negative", "weekly_metrics", type_="check")
    op.drop_constraint("missed_action_count_non_negative", "weekly_metrics", type_="check")
    op.drop_constraint("eligible_action_count_positive", "weekly_metrics", type_="check")
    op.drop_column("weekly_metrics", "net_action_score")
    op.drop_column("weekly_metrics", "completion_rate")
    op.drop_column("weekly_metrics", "partial_action_count")
    op.drop_column("weekly_metrics", "missed_action_count")
    op.drop_column("weekly_metrics", "completed_action_count")
    op.drop_column("weekly_metrics", "eligible_action_count")

    # daily_metrics
    op.drop_constraint("daily_action_score_range", "daily_metrics", type_="check")
    op.drop_constraint("action_count_partition", "daily_metrics", type_="check")
    op.drop_constraint("completion_rate_range", "daily_metrics", type_="check")
    op.drop_constraint("partial_action_count_non_negative", "daily_metrics", type_="check")
    op.drop_constraint("missed_action_count_non_negative", "daily_metrics", type_="check")
    op.drop_column("daily_metrics", "daily_action_score")
    op.drop_column("daily_metrics", "completion_rate")
    op.drop_column("daily_metrics", "partial_action_count")
    op.drop_column("daily_metrics", "missed_action_count")
