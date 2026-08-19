from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import Select, func, select

from app.models.ai_conversation import AIConversation
from app.models.ai_insight import AIInsight
from app.models.ai_message import AIMessage
from app.models.ai_mutation_proposal import AIMutationProposal
from app.models.enums import ProposalStatus
from app.repositories.base import ScopedRepository


class ConversationRepository(ScopedRepository[AIConversation]):
    model = AIConversation
    soft_delete = True

    async def list_for_user(
        self, user_id: uuid.UUID, *, limit: int | None = None, offset: int = 0
    ) -> list[AIConversation]:
        stmt: Select[tuple[AIConversation]] = (
            select(AIConversation)
            .where(AIConversation.user_id == user_id, AIConversation.deleted_at.is_(None))
            .order_by(AIConversation.updated_at.desc())
        )
        if limit is not None:
            stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class AIMessageRepository(ScopedRepository[AIMessage]):
    model = AIMessage

    async def list_for_conversation(
        self,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[AIMessage]:
        stmt: Select[tuple[AIMessage]] = (
            select(AIMessage)
            .where(AIMessage.user_id == user_id, AIMessage.conversation_id == conversation_id)
            .order_by(AIMessage.created_at.asc())
        )
        if limit is not None:
            stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def count_for_conversation(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(AIMessage)
            .where(AIMessage.user_id == user_id, AIMessage.conversation_id == conversation_id)
        )
        result = await self.session.execute(stmt)
        return int(result.scalar_one())

    async def recent_history(
        self, conversation_id: uuid.UUID, user_id: uuid.UUID, *, limit: int = 20
    ) -> list[AIMessage]:
        """Last N turns, oldest-first, for building prompt context."""
        stmt = (
            select(AIMessage)
            .where(AIMessage.user_id == user_id, AIMessage.conversation_id == conversation_id)
            .order_by(AIMessage.created_at.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(reversed(list(result.scalars().all())))


class ProposalRepository(ScopedRepository[AIMutationProposal]):
    model = AIMutationProposal

    async def list_for_user(
        self,
        user_id: uuid.UUID,
        *,
        status: ProposalStatus | None = None,
        conversation_id: uuid.UUID | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[AIMutationProposal]:
        stmt: Select[tuple[AIMutationProposal]] = (
            select(AIMutationProposal)
            .where(AIMutationProposal.user_id == user_id)
            .order_by(AIMutationProposal.created_at.desc())
        )
        if status is not None:
            stmt = stmt.where(AIMutationProposal.status == status)
        if conversation_id is not None:
            stmt = stmt.where(AIMutationProposal.conversation_id == conversation_id)
        if limit is not None:
            stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_owned_for_update(
        self, proposal_id: uuid.UUID, user_id: uuid.UUID
    ) -> AIMutationProposal | None:
        """Row-locking fetch used by the confirm endpoint.

        ``FOR UPDATE`` serialises concurrent confirms of the same proposal, so a
        double-click cannot create the entity twice.
        """
        stmt = (
            select(AIMutationProposal)
            .where(
                AIMutationProposal.id == proposal_id,
                AIMutationProposal.user_id == user_id,
            )
            .with_for_update()
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()


class AIInsightRepository(ScopedRepository[AIInsight]):
    model = AIInsight

    async def list_for_user(
        self,
        user_id: uuid.UUID,
        *,
        goal_id: uuid.UUID | None = None,
        period_start: date | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[AIInsight]:
        stmt: Select[tuple[AIInsight]] = (
            select(AIInsight)
            .where(AIInsight.user_id == user_id)
            .order_by(AIInsight.period_start.desc())
        )
        if goal_id is not None:
            stmt = stmt.where(AIInsight.goal_id == goal_id)
        if period_start is not None:
            stmt = stmt.where(AIInsight.period_start >= period_start)
        if limit is not None:
            stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def count_for_user(self, user_id: uuid.UUID, *, goal_id: uuid.UUID | None = None) -> int:
        stmt = select(func.count()).select_from(AIInsight).where(AIInsight.user_id == user_id)
        if goal_id is not None:
            stmt = stmt.where(AIInsight.goal_id == goal_id)
        result = await self.session.execute(stmt)
        return int(result.scalar_one())
