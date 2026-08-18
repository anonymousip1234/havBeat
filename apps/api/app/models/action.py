from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import ActionCadence, pg_enum

if TYPE_CHECKING:
    from app.models.goal import Goal


class Action(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """A concrete, daily, checkable behavior belonging to a goal.

    Lifecycle fields are all *dated* rather than merely boolean, because scoring must be
    able to answer "was this action eligible on 2026-03-04?" long after the fact.
    """

    __tablename__ = "actions"
    __table_args__ = (
        CheckConstraint("char_length(title) > 0", name="title_not_blank"),
        CheckConstraint("weight > 0", name="weight_positive"),
        CheckConstraint(
            "target_quantity IS NULL OR target_quantity > 0", name="target_quantity_positive"
        ),
        CheckConstraint("end_date IS NULL OR end_date >= start_date", name="end_after_start"),
        Index("ix_actions_goal_id_start_date", "goal_id", "start_date"),
        Index("ix_actions_user_id_goal_id", "user_id", "goal_id"),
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

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    cadence: Mapped[ActionCadence] = mapped_column(
        pg_enum(ActionCadence, "action_cadence"),
        nullable=False,
        default=ActionCadence.DAILY,
    )

    #: Relative contribution to the goal's daily score. Scores are weight-weighted
    #: means, so only the *ratios* between an action's siblings matter.
    weight: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, default=Decimal("1.00"))

    #: For quantified actions ("run 5 km"). NULL means binary done/not-done.
    target_quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)

    start_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    #: Inclusive last day this action is expected. NULL means open-ended.
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    #: When the user paused the action. Eligibility ends on this local date, so
    #: pausing today does not retroactively erase yesterday's expectation.
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    goal: Mapped[Goal] = relationship(back_populates="actions")

    @property
    def is_active(self) -> bool:
        return self.deleted_at is None and self.deactivated_at is None
