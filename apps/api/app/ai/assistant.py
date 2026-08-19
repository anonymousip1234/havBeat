"""Application-level AI coordination: conversations, turns, and proposal confirmation.

This lives in ``app/ai/`` rather than ``app/services/`` on purpose. The layering rule is
one-directional — ``app/ai`` may import ``app/services``, never the reverse — so the
coordinator that needs both the orchestrator *and* the domain services has to sit on the
AI side of the line. Putting it in ``app/services`` would invert the dependency and let the
domain reach into the AI layer.

Confirmation is the important part of this module. :meth:`AssistantService.confirm_proposal`
is the only place an AI-originated change becomes real, and it re-validates everything at
confirm time by calling the same service functions the REST routers call.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import prompts
from app.ai.orchestrator import Orchestrator, OrchestratorResult
from app.ai.provider import LLMMessage
from app.ai.schemas import ChatAnswerOutput, WeeklySummaryOutput
from app.ai.tools.registry import ToolExecutionContext
from app.core.exceptions import AIUnavailableError, ConflictError, NotFoundError, ValidationError
from app.core.logging import get_correlation_id, get_logger
from app.core.pagination import PageParams
from app.models.ai_conversation import AIConversation
from app.models.ai_insight import AIInsight
from app.models.ai_message import AIMessage
from app.models.ai_mutation_proposal import AIMutationProposal
from app.models.enums import (
    AIMessageRole,
    AuditActor,
    ProposalKind,
    ProposalStatus,
)
from app.models.user import User
from app.repositories.ai import (
    AIInsightRepository,
    AIMessageRepository,
    ConversationRepository,
    ProposalRepository,
)
from app.repositories.goal import GoalRepository
from app.schemas.action import ActionCreate, ActionRead, ActionUpdate
from app.schemas.ai import ConversationCreate, MessageCreate
from app.schemas.goal import GoalCreate, GoalRead
from app.services.action_service import ActionService
from app.services.audit_service import AuditService
from app.services.goal_service import GoalService
from app.services.scoring_service import current_local_date, resolve_timezone, week_start_for

logger = get_logger(__name__)

#: How many prior turns to replay into the prompt.
HISTORY_TURNS = 12


class AssistantService:
    def __init__(self, session: AsyncSession, *, orchestrator: Orchestrator | None = None) -> None:
        self.session = session
        self.conversations = ConversationRepository(session)
        self.messages = AIMessageRepository(session)
        self.proposals = ProposalRepository(session)
        self.insights = AIInsightRepository(session)
        self.goals = GoalRepository(session)
        self.audit = AuditService(session)
        self.orchestrator = orchestrator or Orchestrator()

    # ------------------------------------------------------------------ #
    # Conversations
    # ------------------------------------------------------------------ #

    async def create_conversation(self, user: User, payload: ConversationCreate) -> AIConversation:
        conversation = AIConversation(user_id=user.id, title=(payload.title or "New conversation"))
        self.conversations.add(conversation)
        await self.session.flush()
        return conversation

    async def list_conversations(
        self, user_id: uuid.UUID, *, params: PageParams
    ) -> tuple[list[AIConversation], int]:
        total = await self.conversations.count_owned(user_id)
        items = await self.conversations.list_for_user(
            user_id, limit=params.limit, offset=params.offset
        )
        return items, total

    async def get_conversation(
        self, conversation_id: uuid.UUID, user_id: uuid.UUID
    ) -> AIConversation:
        conversation = await self.conversations.get_owned(conversation_id, user_id)
        if conversation is None:
            raise NotFoundError("Conversation not found.")
        return conversation

    async def list_messages(
        self, conversation_id: uuid.UUID, user_id: uuid.UUID, *, params: PageParams
    ) -> tuple[list[AIMessage], int]:
        await self.get_conversation(conversation_id, user_id)
        total = await self.messages.count_for_conversation(conversation_id, user_id)
        items = await self.messages.list_for_conversation(
            conversation_id, user_id, limit=params.limit, offset=params.offset
        )
        return items, total

    # ------------------------------------------------------------------ #
    # Chat turn
    # ------------------------------------------------------------------ #

    async def post_message(
        self,
        user: User,
        conversation_id: uuid.UUID,
        payload: MessageCreate,
        *,
        include_mutation_tools: bool = True,
    ) -> tuple[AIMessage, OrchestratorResult, list[AIMutationProposal]]:
        """Store the user's turn, run the orchestrator, store the assistant's turn.

        Raises :class:`AIUnavailableError` when the run fails closed — the user's message is
        still stored, so the conversation is not silently lost, but no assistant text is
        fabricated.
        """
        conversation = await self.get_conversation(conversation_id, user.id)

        user_message = AIMessage(
            conversation_id=conversation.id,
            user_id=user.id,
            role=AIMessageRole.USER,
            content=payload.content,
        )
        self.messages.add(user_message)
        await self.session.flush()

        transcript = await self._build_transcript(user, conversation, payload.content)

        context = ToolExecutionContext(
            session=self.session,
            user=user,
            correlation_id=get_correlation_id(),
            conversation_id=conversation.id,
        )

        result = await self.orchestrator.run(
            context=context,
            messages=transcript,
            response_model=ChatAnswerOutput,
            include_mutation_tools=include_mutation_tools,
        )

        if not result.ok or result.answer is None:
            reason = result.unavailable.reason if result.unavailable else "unknown"
            logger.warning("ai_turn_unavailable", extra={"reason": reason})
            # The proposals (if any) were already recorded and stay pending; they are inert
            # until confirmed, so leaving them is safe and lets the user retry.
            raise AIUnavailableError(
                result.unavailable.message
                if result.unavailable
                else "The assistant is temporarily unavailable."
            )

        answer = result.answer
        assert isinstance(answer, ChatAnswerOutput)

        assistant_message = AIMessage(
            conversation_id=conversation.id,
            user_id=user.id,
            role=AIMessageRole.ASSISTANT,
            content=answer.answer,
            structured_output=answer.model_dump(mode="json"),
            tool_calls=[{"name": call.name, "ok": call.ok} for call in result.tool_invocations]
            or None,
            provider=result.provider,
            model=result.model,
            latency_ms=result.latency_ms,
        )
        self.messages.add(assistant_message)

        conversation.updated_at = datetime.now(UTC)
        if conversation.title == "New conversation":
            conversation.title = payload.content[:80].strip() or "New conversation"

        await self.session.flush()

        # Attach any proposals this turn produced to the assistant message.
        proposals: list[AIMutationProposal] = []
        for proposal_id in result.proposal_ids:
            proposal = await self.proposals.get_owned(proposal_id, user.id)
            if proposal is not None:
                proposal.message_id = assistant_message.id
                proposals.append(proposal)
        await self.session.flush()

        return assistant_message, result, proposals

    async def _build_transcript(
        self, user: User, conversation: AIConversation, content: str
    ) -> list[LLMMessage]:
        """Assemble system prompt, orientation context, history, and the new turn."""
        today = current_local_date(resolve_timezone(user.timezone))
        goals = await self.goals.list_for_user(user.id)

        transcript: list[LLMMessage] = [
            LLMMessage(role="system", content=prompts.system_message()),
            LLMMessage(
                role="system",
                content=prompts.chat_context(
                    today=today,
                    timezone_name=user.timezone,
                    goal_titles=[goal.title for goal in goals],
                ),
            ),
        ]

        history = await self.messages.recent_history(conversation.id, user.id, limit=HISTORY_TURNS)
        for message in history:
            if message.role is AIMessageRole.USER:
                # Historic user text is untrusted too, so it is wrapped as well.
                transcript.append(
                    LLMMessage(role="user", content=prompts.chat_user_message(message.content))
                )
            elif message.role is AIMessageRole.ASSISTANT:
                transcript.append(LLMMessage(role="assistant", content=message.content))

        transcript.append(LLMMessage(role="user", content=prompts.chat_user_message(content)))
        return transcript

    # ------------------------------------------------------------------ #
    # Weekly Intelligence -> AI narration (Phase I/J)
    # ------------------------------------------------------------------ #

    async def weekly_summary(
        self, user: User, *, goal_id: uuid.UUID, week_start: date | None = None
    ) -> tuple[AIInsight, OrchestratorResult]:
        """A natural-language weekly retrospective for one goal, grounded in
        `WeeklyIntelligenceService`'s deterministic evidence.

        ``Action Logs -> Deterministic Metrics -> Structured Evidence -> AI -> Natural
        Language Insight``. The model is given exactly one tool
        (`get_weekly_intelligence`) and no mutation tools at all — a narration flow has
        no legitimate reason to propose a write. Every number the model states must come
        from that tool; nothing here asks it to calculate, and the safety layer's
        evidence-linkage and UUID-leak checks apply exactly as they do to chat.

        Persists the validated answer as an `AIInsight` row — kept separate from the
        rule-based `insights` table so model output is never confused with computed
        truth (see that model's docstring) — and returns it alongside the raw
        orchestrator result, so the caller can also show which tools actually ran.

        Raises :class:`NotFoundError` if the goal is not the caller's, and
        :class:`AIUnavailableError` if the run fails closed (no `AIInsight` is written
        in that case).
        """
        goal = await self.goals.get_owned(goal_id, user.id)
        if goal is None:
            raise NotFoundError("Goal not found.")

        tz = resolve_timezone(user.timezone)
        today = current_local_date(tz)
        target_week_start = week_start or week_start_for(today)
        period_start = target_week_start
        period_end = target_week_start + timedelta(days=6)

        transcript = [
            LLMMessage(role="system", content=prompts.system_message()),
            LLMMessage(
                role="system",
                content=prompts.weekly_summary_context(
                    period_start=period_start, period_end=period_end, timezone_name=user.timezone
                ),
            ),
            LLMMessage(role="user", content=prompts.weekly_summary_request(goal.id)),
        ]

        context = ToolExecutionContext(
            session=self.session,
            user=user,
            correlation_id=get_correlation_id(),
        )

        result = await self.orchestrator.run(
            context=context,
            messages=transcript,
            response_model=WeeklySummaryOutput,
            include_mutation_tools=False,
        )

        if not result.ok or result.answer is None:
            reason = result.unavailable.reason if result.unavailable else "unknown"
            logger.warning(
                "ai_weekly_summary_unavailable", extra={"goal_id": str(goal_id), "reason": reason}
            )
            raise AIUnavailableError(
                result.unavailable.message
                if result.unavailable
                else "The assistant is temporarily unavailable."
            )

        answer = result.answer
        assert isinstance(answer, WeeklySummaryOutput)

        insight = AIInsight(
            user_id=user.id,
            goal_id=goal.id,
            period_start=answer.period_start,
            period_end=answer.period_end,
            headline=answer.headline,
            summary=answer.summary,
            facts=[fact.model_dump(mode="json") for fact in answer.facts],
            interpretations=[item.model_dump(mode="json") for item in answer.interpretations],
            suggestions=[item.model_dump(mode="json") for item in answer.suggestions],
            provider=result.provider,
            model=result.model,
        )
        self.insights.add(insight)
        await self.session.flush()

        return insight, result

    async def list_insights(
        self,
        user_id: uuid.UUID,
        *,
        params: PageParams,
        goal_id: uuid.UUID | None = None,
    ) -> tuple[list[AIInsight], int]:
        """Previously generated AI narratives, most recent period first."""
        items = await self.insights.list_for_user(
            user_id, goal_id=goal_id, limit=params.limit, offset=params.offset
        )
        total = await self.insights.count_for_user(user_id, goal_id=goal_id)
        return items, total

    # ------------------------------------------------------------------ #
    # Proposals
    # ------------------------------------------------------------------ #

    async def list_proposals(
        self,
        user_id: uuid.UUID,
        *,
        params: PageParams,
        status: ProposalStatus | None = None,
        conversation_id: uuid.UUID | None = None,
    ) -> tuple[list[AIMutationProposal], int]:
        filters = []
        if status is not None:
            filters.append(AIMutationProposal.status == status)
        if conversation_id is not None:
            filters.append(AIMutationProposal.conversation_id == conversation_id)
        total = await self.proposals.count_owned(user_id, filters=filters)
        items = await self.proposals.list_for_user(
            user_id,
            status=status,
            conversation_id=conversation_id,
            limit=params.limit,
            offset=params.offset,
        )
        return items, total

    async def get_proposal(self, proposal_id: uuid.UUID, user_id: uuid.UUID) -> AIMutationProposal:
        proposal = await self.proposals.get_owned(proposal_id, user_id)
        if proposal is None:
            raise NotFoundError("Proposal not found.")
        return proposal

    async def confirm_proposal(
        self, user: User, proposal_id: uuid.UUID
    ) -> tuple[AIMutationProposal, str, uuid.UUID, dict[str, Any]]:
        """Apply a pending proposal. **The only place an AI-suggested write happens.**

        Every business rule is re-validated here by delegating to the same service function
        a REST client would hit, because the proposal payload is a record of *intent* and
        the world may have changed since it was recorded (the goal may have been deleted,
        a title may now collide, limits may now be exceeded).

        The row is fetched ``FOR UPDATE`` so two concurrent confirms cannot both apply.
        """
        proposal = await self.proposals.get_owned_for_update(proposal_id, user.id)
        if proposal is None:
            raise NotFoundError("Proposal not found.")

        if proposal.status is not ProposalStatus.PENDING_CONFIRMATION:
            raise ConflictError(
                f"This proposal has already been {proposal.status.value.replace('_', ' ')}."
            )
        if proposal.expires_at <= datetime.now(UTC):
            proposal.status = ProposalStatus.EXPIRED
            proposal.resolved_at = datetime.now(UTC)
            await self.session.flush()
            raise ConflictError("This proposal has expired. Ask the assistant again.")

        try:
            entity_type, entity_id, serialised = await self._apply(user, proposal)
        except Exception as exc:
            # Record why it failed so the user sees a real reason rather than a dead row.
            proposal.status = ProposalStatus.FAILED
            proposal.failure_reason = str(exc)[:500]
            proposal.resolved_at = datetime.now(UTC)
            await self.session.flush()
            raise

        proposal.status = ProposalStatus.CONFIRMED
        proposal.result_entity_type = entity_type
        proposal.result_entity_id = entity_id
        proposal.resolved_at = datetime.now(UTC)
        await self.session.flush()

        self.audit.record(
            event="ai_proposal.confirmed",
            entity_type="ai_mutation_proposal",
            entity_id=proposal.id,
            user_id=user.id,
            # The *user* confirmed, but the change originated with the AI. Recording the
            # AI as actor keeps that provenance visible in the trail.
            actor=AuditActor.AI,
            context={
                "kind": proposal.kind.value,
                "entity_type": entity_type,
                "entity_id": str(entity_id),
            },
        )
        return proposal, entity_type, entity_id, serialised

    async def reject_proposal(self, user: User, proposal_id: uuid.UUID) -> AIMutationProposal:
        proposal = await self.proposals.get_owned_for_update(proposal_id, user.id)
        if proposal is None:
            raise NotFoundError("Proposal not found.")
        if proposal.status is not ProposalStatus.PENDING_CONFIRMATION:
            raise ConflictError(
                f"This proposal has already been {proposal.status.value.replace('_', ' ')}."
            )
        proposal.status = ProposalStatus.REJECTED
        proposal.resolved_at = datetime.now(UTC)
        await self.session.flush()

        self.audit.record(
            event="ai_proposal.rejected",
            entity_type="ai_mutation_proposal",
            entity_id=proposal.id,
            user_id=user.id,
            actor=AuditActor.USER,
            context={"kind": proposal.kind.value},
        )
        return proposal

    async def _apply(
        self, user: User, proposal: AIMutationProposal
    ) -> tuple[str, uuid.UUID, dict[str, Any]]:
        """Dispatch to the domain service that owns this kind of write."""
        payload = proposal.payload

        if proposal.kind is ProposalKind.CREATE_GOAL:
            goal = await GoalService(self.session).create_goal(
                user.id,
                GoalCreate.model_validate(
                    {
                        "title": payload["title"],
                        "description": payload.get("description"),
                        "start_date": payload["start_date"],
                        "target_date": payload.get("target_date"),
                    }
                ),
                actor=AuditActor.AI,
            )
            return "goal", goal.id, GoalRead.model_validate(goal).model_dump(mode="json")

        if proposal.kind is ProposalKind.CREATE_ACTION:
            goal_id = uuid.UUID(str(payload["goal_id"]))
            # Re-check ownership *and* existence now: the goal may have been deleted
            # between the proposal and the confirmation.
            target_goal = await self.goals.get_owned(goal_id, user.id)
            if target_goal is None:
                raise NotFoundError("The goal this action belongs to no longer exists.")

            action = await ActionService(self.session).create_action(
                target_goal,
                ActionCreate.model_validate(
                    {
                        "title": payload["title"],
                        "description": payload.get("description"),
                        "weight": Decimal(str(payload.get("weight", "1"))),
                        "target_quantity": (
                            Decimal(str(payload["target_quantity"]))
                            if payload.get("target_quantity") is not None
                            else None
                        ),
                        "unit": payload.get("unit"),
                        "start_date": payload["start_date"],
                        "end_date": payload.get("end_date"),
                    }
                ),
                actor=AuditActor.AI,
            )
            return "action", action.id, ActionRead.model_validate(action).model_dump(mode="json")

        if proposal.kind is ProposalKind.UPDATE_ACTION:
            action_id = uuid.UUID(str(payload["action_id"]))
            service = ActionService(self.session)
            action = await service.get_action(action_id, user.id)

            fields: dict[str, Any] = {}
            for key in ("title", "description", "unit", "end_date", "is_active"):
                if key in payload:
                    fields[key] = payload[key]
            for key in ("weight", "target_quantity"):
                if payload.get(key) is not None:
                    fields[key] = Decimal(str(payload[key]))

            if not fields:
                raise ValidationError("This proposal contains no changes to apply.")

            updated = await service.update_action(
                action, ActionUpdate.model_validate(fields), actor=AuditActor.AI
            )
            return (
                "action",
                updated.id,
                ActionRead.model_validate(updated).model_dump(mode="json"),
            )

        raise ValidationError(f"Unsupported proposal kind '{proposal.kind.value}'.")
