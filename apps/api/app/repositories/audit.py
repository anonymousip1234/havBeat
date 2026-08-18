from __future__ import annotations

import uuid

from sqlalchemy import Select, select

from app.models.audit_log import AuditLog
from app.repositories.base import BaseRepository


class AuditLogRepository(BaseRepository[AuditLog]):
    """Append-only. `user_id` is nullable (pre-auth events), so this is unscoped;
    the read helper still requires a user id."""

    model = AuditLog

    async def list_for_user(
        self,
        user_id: uuid.UUID,
        *,
        event: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[AuditLog]:
        stmt: Select[tuple[AuditLog]] = (
            select(AuditLog)
            .where(AuditLog.user_id == user_id)
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        if event is not None:
            stmt = stmt.where(AuditLog.event == event)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
