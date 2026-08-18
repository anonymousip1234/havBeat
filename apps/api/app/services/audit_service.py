"""Append-only audit trail.

Every state-changing service operation records an entry. Entries are written into the
caller's transaction, so an audit row can never survive a rolled-back change (nor a
change survive without its audit row).
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_correlation_id
from app.models.audit_log import AuditLog
from app.models.enums import AuditActor
from app.repositories.audit import AuditLogRepository


class AuditService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = AuditLogRepository(session)

    def record(
        self,
        *,
        event: str,
        entity_type: str,
        entity_id: uuid.UUID | None = None,
        user_id: uuid.UUID | None = None,
        actor: AuditActor = AuditActor.USER,
        context: dict[str, Any] | None = None,
    ) -> AuditLog:
        """Queue an audit entry.

        ``context`` must stay small and free of sensitive material — no passwords, no
        tokens, no full free-text bodies. Ids, counts, and enum values only.
        """
        entry = AuditLog(
            user_id=user_id,
            actor=actor,
            event=event,
            entity_type=entity_type,
            entity_id=entity_id,
            correlation_id=get_correlation_id(),
            context=context or {},
        )
        self.repo.add(entry)
        return entry

    async def list_for_user(
        self, user_id: uuid.UUID, *, event: str | None = None, limit: int = 100, offset: int = 0
    ) -> list[AuditLog]:
        return await self.repo.list_for_user(user_id, event=event, limit=limit, offset=offset)
