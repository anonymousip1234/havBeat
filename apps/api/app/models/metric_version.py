from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class MetricVersion(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Registry of scoring-algorithm versions.

    Exactly one row is active at a time (enforced by a partial unique index). Every
    `daily_metrics` / `weekly_metrics` row records the version that produced it, so
    changing the formula is an *append* operation: new rows are written under the new
    version and previously computed rows are never touched.
    """

    __tablename__ = "metric_versions"
    __table_args__ = (
        CheckConstraint("char_length(version) > 0", name="version_not_blank"),
        # At most one active version.
        Index(
            "uq_metric_versions_single_active",
            "is_active",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )

    version: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
