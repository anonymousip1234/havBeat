from __future__ import annotations

import uuid
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import GoalStatus, pg_enum

if TYPE_CHECKING:
    from app.models.action import Action
    from app.models.user import User


class Goal(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """A durable intention, scored by the actions that roll up into it."""

    __tablename__ = "goals"
    __table_args__ = (
        CheckConstraint("char_length(title) > 0", name="title_not_blank"),
        CheckConstraint(
            "target_date IS NULL OR target_date >= start_date", name="target_after_start"
        ),
        Index("ix_goals_user_id_status", "user_id", "status"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[GoalStatus] = mapped_column(
        pg_enum(GoalStatus, "goal_status"),
        nullable=False,
        default=GoalStatus.ACTIVE,
    )

    #: Goal-level window. Individual actions carry their own start/end dates, which is
    #: what scoring eligibility actually keys off.
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    user: Mapped[User] = relationship(back_populates="goals")
    actions: Mapped[list[Action]] = relationship(
        back_populates="goal", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def is_scoreable(self) -> bool:
        """Archived goals stop accruing metrics; paused goals keep their history."""
        return self.deleted_at is None and self.status is not GoalStatus.ARCHIVED
