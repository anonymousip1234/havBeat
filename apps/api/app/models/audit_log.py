from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.models.enums import AuditActor, pg_enum


class AuditLog(Base, UUIDPrimaryKeyMixin):
    """Append-only trail of state-changing operations.

    Records *who* (actor: the user directly, the AI on their behalf, or the system) did
    *what* to *which* entity, plus the request correlation id so an entry can be tied
    back to application logs.
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_user_id_created_at", "user_id", "created_at"),
        Index("ix_audit_logs_entity_type_entity_id", "entity_type", "entity_id"),
    )

    #: Nullable so failed pre-authentication events (e.g. a login attempt for an unknown
    #: address) can still be recorded.
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    actor: Mapped[AuditActor] = mapped_column(
        pg_enum(AuditActor, "audit_actor"),
        nullable=False,
        default=AuditActor.USER,
    )

    #: Dotted event name, e.g. "goal.created", "action_log.superseded", "auth.login_failed".
    event: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)

    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    #: Small, non-sensitive context. Never store passwords, tokens, or full free text.
    context: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )
