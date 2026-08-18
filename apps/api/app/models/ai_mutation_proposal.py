from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.models.enums import ProposalKind, ProposalStatus, pg_enum


class AIMutationProposal(Base, UUIDPrimaryKeyMixin):
    """A *proposed* write, produced by an AI mutation tool. Never an applied write.

    This table is the entire safety boundary for AI-initiated changes. When the model
    calls ``create_goal`` / ``create_action`` / ``update_action``, the tool validates and
    normalises the arguments and then writes **only** a row here with
    ``status=pending_confirmation``. No domain table is touched.

    The write happens exclusively in ``POST /api/v1/ai/proposals/{id}/confirm`` — an
    ordinary authenticated endpoint the model has no way to invoke — which re-validates
    every business rule at confirm time (ownership, existence, field constraints) before
    calling the same service function a REST client would call.
    """

    __tablename__ = "ai_mutation_proposals"
    __table_args__ = (Index("ix_ai_mutation_proposals_user_id_status", "user_id", "status"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("ai_conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("ai_messages.id", ondelete="SET NULL"), nullable=True
    )

    #: Which mutation was proposed.
    kind: Mapped[ProposalKind] = mapped_column(
        pg_enum(ProposalKind, "proposal_kind"),
        nullable=False,
    )
    #: The tool name as exposed to the model (kept alongside `kind` for auditability if
    #: the tool surface is ever renamed).
    tool_name: Mapped[str] = mapped_column(String(64), nullable=False)

    #: Validated, normalised tool arguments. Re-validated again at confirm time; this is
    #: a record of intent, not a trusted payload.
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    #: Human-readable description shown in the confirmation UI.
    summary: Mapped[str] = mapped_column(Text, nullable=False)

    status: Mapped[ProposalStatus] = mapped_column(
        pg_enum(ProposalStatus, "proposal_status"),
        nullable=False,
        default=ProposalStatus.PENDING_CONFIRMATION,
    )

    #: Populated once confirmed: what was actually created or updated.
    result_entity_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    result_entity_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    #: Why a proposal was rejected or failed.
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )
    #: Proposals go stale; a confirm attempt after this instant is refused.
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def is_actionable(self, *, now: datetime | None = None) -> bool:
        moment = now or datetime.now(UTC)
        return self.status is ProposalStatus.PENDING_CONFIRMATION and self.expires_at > moment
