"""Seed the initial scoring algorithm version.

A data migration rather than application bootstrap, because every ``daily_metrics`` /
``weekly_metrics`` row carries a foreign *value* reference to this registry: the very first
score written must already have a version to record. Seeding here means a freshly migrated
database is immediately usable, and the row is part of the schema's history rather than a
side effect of whichever process happened to start first.

``v1`` is the formula implemented by :mod:`app.services.scoring_service`:

    daily_score = Σ(weight × completion_ratio) / Σ(weight)   over eligible actions

Revision ID: 0002_seed_metric_versions
Revises: 0001_initial_schema
Create Date: 2026-08-17

"""
from __future__ import annotations

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_seed_metric_versions"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

V1_DESCRIPTION = (
    "Weight-weighted mean of per-action completion ratios over the actions eligible on a "
    "date. Missing log on an elapsed eligible day counts as 0. Zero eligible actions means "
    "the score is undefined (NULL) and no row is written. Weekly score is the mean of the "
    "week's defined daily scores."
)


def upgrade() -> None:
    metric_versions = sa.table(
        "metric_versions",
        sa.column("id", sa.UUID()),
        sa.column("version", sa.String()),
        sa.column("is_active", sa.Boolean()),
        sa.column("description", sa.Text()),
    )

    op.bulk_insert(
        metric_versions,
        [
            {
                "id": uuid.uuid4(),
                "version": "v1",
                "is_active": True,
                "description": V1_DESCRIPTION,
            }
        ],
    )


def downgrade() -> None:
    # Only remove the seeded row. Deleting any version that already has metrics attached
    # would orphan those rows' provenance, so this is scoped to exactly what was inserted.
    op.execute(sa.text("DELETE FROM metric_versions WHERE version = 'v1'"))
