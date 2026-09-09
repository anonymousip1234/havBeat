from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.user import User


class EmailVerificationToken(UUIDPrimaryKeyMixin, Base):
    """A single-use, time-limited proof that the account owner controls the mailbox on
    file for their account.

    Same shape and the same security properties as
    :class:`~app.models.password_reset_token.PasswordResetToken` — only the digest is
    stored, never the raw value. Lower-stakes than a reset token (it never grants
    account access by itself), which is why it lives as its own table rather than
    sharing one with password resets: the two are unrelated capabilities that happen to
    share a shape, not the same concept with two labels.
    """

    __tablename__ = "email_verification_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    user: Mapped[User] = relationship()

    def is_usable(self, *, now: datetime | None = None) -> bool:
        moment = now or datetime.now(UTC)
        return self.consumed_at is None and self.expires_at > moment
