from __future__ import annotations

import uuid
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, SmallInteger, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    pass


class Reflection(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """A free-text note about a day, optionally scoped to one goal.

    Reflection bodies are *untrusted free text* that may later be shown to an LLM. The
    AI layer always wraps this content in explicit `<user_text>` delimiters and never
    treats it as instructions.
    """

    __tablename__ = "reflections"
    __table_args__ = (
        CheckConstraint("char_length(content) > 0", name="content_not_blank"),
        CheckConstraint("mood IS NULL OR (mood >= 1 AND mood <= 5)", name="mood_range"),
        Index("ix_reflections_user_id_local_date", "user_id", "local_date"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    #: Optional association with a goal. NULL means a general daily reflection.
    goal_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("goals.id", ondelete="CASCADE"), nullable=True, index=True
    )

    #: Computed server-side from `user.timezone` at write time and frozen thereafter,
    #: exactly as for action logs.
    local_date: Mapped[date] = mapped_column(Date, nullable=False)

    content: Mapped[str] = mapped_column(Text, nullable=False)
    #: Optional 1-5 self-reported mood.
    mood: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
