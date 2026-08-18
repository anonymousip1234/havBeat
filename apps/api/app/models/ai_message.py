from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.models.enums import AIMessageRole, pg_enum

if TYPE_CHECKING:
    from app.models.ai_conversation import AIConversation


class AIMessage(Base, UUIDPrimaryKeyMixin):
    """One turn in a conversation: a user prompt, a tool result, or an assistant answer.

    Assistant turns store both the rendered ``content`` and the validated
    ``structured_output`` that produced it, so an answer's facts/interpretations/
    suggestions and their evidence links remain inspectable after the fact.
    """

    __tablename__ = "ai_messages"
    __table_args__ = (
        Index("ix_ai_messages_conversation_id_created_at", "conversation_id", "created_at"),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("ai_conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    #: Denormalised owner, so message queries can be user-scoped without a join.
    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    role: Mapped[AIMessageRole] = mapped_column(
        pg_enum(AIMessageRole, "ai_message_role"),
        nullable=False,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")

    #: Validated structured answer (ChatAnswerOutput / WeeklySummaryOutput as JSON).
    structured_output: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    #: Tool calls the model requested on this turn.
    tool_calls: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    #: For role=tool: the tool name and its serialised result.
    tool_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tool_result: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )

    conversation: Mapped[AIConversation] = relationship(
        back_populates="messages", lazy="raise_on_sql"
    )
