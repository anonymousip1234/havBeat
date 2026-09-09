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


class PasswordResetToken(UUIDPrimaryKeyMixin, Base):
    """A single-use, short-lived credential for setting a new password.

    Mirrors :class:`~app.models.refresh_token.RefreshToken`'s shape deliberately: only the
    HMAC-SHA256 digest of the token is ever stored, the plaintext exists solely in the
    email sent to the user, and ``consumed_at`` (not just ``expires_at``) makes reuse
    impossible even within the token's own lifetime.
    """

    __tablename__ = "password_reset_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    #: Set the moment this token is used to actually change the password. A non-NULL
    #: value means this row can never be used again, regardless of `expires_at`.
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    user: Mapped[User] = relationship()

    def is_usable(self, *, now: datetime | None = None) -> bool:
        moment = now or datetime.now(UTC)
        return self.consumed_at is None and self.expires_at > moment
