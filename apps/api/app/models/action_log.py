from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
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
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.models.enums import ActionLogStatus, pg_enum

if TYPE_CHECKING:
    from app.models.action import Action


class ActionLog(Base, UUIDPrimaryKeyMixin):
    """An append-only record that something was (or was not) done on a local date.

    **These rows are never UPDATEd after creation**, with exactly one exception: setting
    ``superseded_by_id`` on an old row when a correction is inserted. That is what makes
    the log an auditable evidence trail rather than mutable state — a score can always
    be re-derived, and the history of corrections is preserved.

    A partial unique index enforces at most one *non-superseded* log per
    ``(action_id, local_date)``, so "what is the current truth for this day" has exactly
    one answer at the database level.
    """

    __tablename__ = "action_logs"
    __table_args__ = (
        CheckConstraint(
            "completion_ratio >= 0 AND completion_ratio <= 1", name="completion_ratio_range"
        ),
        CheckConstraint("quantity IS NULL OR quantity >= 0", name="quantity_non_negative"),
        CheckConstraint(
            "superseded_by_id IS NULL OR superseded_by_id <> id", name="no_self_supersede"
        ),
        # At most one live log per action per local day.
        Index(
            "uq_action_logs_active_action_date",
            "action_id",
            "local_date",
            unique=True,
            postgresql_where=text("superseded_by_id IS NULL"),
        ),
        # Idempotency-Key replay protection, scoped per user.
        Index(
            "uq_action_logs_user_idempotency_key",
            "user_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index("ix_action_logs_user_id_local_date", "user_id", "local_date"),
        Index("ix_action_logs_goal_id_local_date", "goal_id", "local_date"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    action_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("actions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    #: Denormalised from the action so metric queries need no join. Enforced equal to
    #: ``action.goal_id`` by the service layer at write time.
    goal_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("goals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    #: The user's local calendar day this log applies to. Computed server-side from
    #: `user.timezone` at write time and **frozen** — never recomputed if the user later
    #: moves timezone, because that would silently rewrite history.
    local_date: Mapped[date] = mapped_column(Date, nullable=False)

    #: Absolute instant of the write, in UTC. Together with `local_date` this records
    #: both "when did this happen in wall-clock terms" and "when was it recorded".
    logged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    status: Mapped[ActionLogStatus] = mapped_column(
        pg_enum(ActionLogStatus, "action_log_status"),
        nullable=False,
    )

    #: Raw amount for quantified actions (e.g. 3.5 km). NULL for binary actions.
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)

    #: Derived [0, 1] contribution, persisted so a stored metric can always be explained
    #: from the rows that produced it. Recomputed by the scoring service, never trusted
    #: from the client.
    completion_ratio: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)

    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    #: Points at the log that replaced this one. NULL means "this is the live row".
    #:
    #: The foreign key is DEFERRABLE INITIALLY DEFERRED on purpose. Superseding requires
    #: marking the old row superseded *before* inserting its replacement — otherwise both
    #: rows would momentarily have a NULL `superseded_by_id` and violate the partial
    #: unique index below. Deferring the FK lets the UPDATE reference a row that is
    #: inserted later in the same transaction, with integrity still enforced at COMMIT.
    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey(
            "action_logs.id",
            ondelete="SET NULL",
            deferrable=True,
            initially="DEFERRED",
        ),
        nullable=True,
    )

    #: Client-supplied Idempotency-Key (required on POST /action-logs).
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )

    action: Mapped[Action] = relationship(lazy="raise_on_sql")

    @property
    def is_superseded(self) -> bool:
        return self.superseded_by_id is not None
