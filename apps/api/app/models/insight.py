from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import InsightKind, InsightSeverity, InsightStatus, pg_enum


class Insight(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A deterministic, rule-based observation derived from stored metrics.

    These are **not** model output — they come from `insight_service`, are reproducible
    from the same inputs, and always carry machine-readable ``evidence`` naming the
    metric rows that justified them. LLM-generated narrative lives in `ai_insights`.
    """

    __tablename__ = "insights"
    __table_args__ = (
        CheckConstraint("char_length(title) > 0", name="title_not_blank"),
        CheckConstraint("period_end >= period_start", name="period_end_after_start"),
        # One live insight of a given kind per goal per period — recomputation updates
        # in place instead of piling up duplicates.
        Index(
            "uq_insights_user_goal_kind_period",
            "user_id",
            "goal_id",
            "kind",
            "period_start",
            "period_end",
            unique=True,
        ),
        Index("ix_insights_user_id_status", "user_id", "status"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    #: NULL for cross-goal observations.
    goal_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("goals.id", ondelete="CASCADE"), nullable=True, index=True
    )

    kind: Mapped[InsightKind] = mapped_column(
        pg_enum(InsightKind, "insight_kind"),
        nullable=False,
    )
    severity: Mapped[InsightSeverity] = mapped_column(
        pg_enum(InsightSeverity, "insight_severity"),
        nullable=False,
        default=InsightSeverity.INFO,
    )
    status: Mapped[InsightStatus] = mapped_column(
        pg_enum(InsightStatus, "insight_status"),
        nullable=False,
        default=InsightStatus.NEW,
    )

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)

    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)

    #: Structured justification, e.g.
    #: ``{"metric": "daily_score", "dates": [...], "values": [...], "version": "v1"}``.
    evidence: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )

    scoring_algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False)
