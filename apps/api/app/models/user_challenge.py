from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.models.enums import Challenge, pg_enum


class UserChallenge(UUIDPrimaryKeyMixin, Base):
    """One of a user's up-to-3 selected challenges from onboarding Stage 3.

    Self-reported friction, not a diagnosis - see `Challenge`'s docstring. Mirrors
    `UserFocusArea` exactly: a normalized child table with `UNIQUE(user_id, challenge)`
    so "no duplicates" is a database guarantee, "at most 3" is enforced in
    `app.services.onboarding_service`, and edits replace the row set wholesale.
    """

    __tablename__ = "user_challenges"
    __table_args__ = (
        UniqueConstraint("user_id", "challenge", name="uq_user_challenges_user_value"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    challenge: Mapped[Challenge] = mapped_column(pg_enum(Challenge, "challenge"), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )
