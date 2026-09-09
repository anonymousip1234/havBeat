from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.goal import Goal
    from app.models.onboarding_profile import OnboardingProfile
    from app.models.refresh_token import RefreshToken


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An account. Every other user-owned row scopes to this table's id."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("char_length(email) > 2", name="email_not_trivial"),
        CheckConstraint("char_length(timezone) > 0", name="timezone_not_blank"),
    )

    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    #: Set once the owner has proven access to this mailbox by consuming a verification
    #: token. NULL means unverified. Verification is ownership confirmation only — it
    #: does not gate login (see docs/security.md); nothing in this codebase currently
    #: reads this column to restrict access.
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    #: IANA timezone name (e.g. "Europe/Berlin"). Authoritative source for computing
    #: `local_date` at write time. Validated against zoneinfo before persistence.
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    refresh_tokens: Mapped[list[RefreshToken]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    goals: Mapped[list[Goal]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    onboarding_profile: Mapped[OnboardingProfile | None] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
        uselist=False,
    )
