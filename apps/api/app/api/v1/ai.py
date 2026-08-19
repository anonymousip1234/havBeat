"""AI endpoints.

The important boundary is at the bottom of this file: ``POST /ai/proposals/{id}/confirm``
is a normal authenticated, user-triggered endpoint. It is not a tool, it is not reachable
from the model, and it is the only path by which an AI-suggested change is ever written.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.ai.assistant import AssistantService
from app.api.deps import CurrentUser, DbSession, Pagination
from app.core.pagination import PageResponse
from app.models.enums import ProposalStatus
from app.schemas.ai import (
    AIInsightRead,
    ConversationCreate,
    ConversationRead,
    MessageCreate,
    MessageRead,
    MessageResponse,
    ProposalConfirmResponse,
    ProposalRead,
    ToolCallTrace,
    WeeklySummaryResponse,
)
from app.schemas.common import ErrorResponse

router = APIRouter(
    prefix="/ai",
    tags=["ai"],
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse, "description": "The assistant failed closed."},
    },
)


def get_assistant(session: DbSession) -> AssistantService:
    return AssistantService(session)


AssistantDep = Annotated[AssistantService, Depends(get_assistant)]


# --------------------------------------------------------------------------- #
# Conversations
# --------------------------------------------------------------------------- #


@router.post(
    "/conversations",
    response_model=ConversationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Start a conversation",
)
async def create_conversation(
    payload: ConversationCreate, user: CurrentUser, service: AssistantDep
) -> ConversationRead:
    conversation = await service.create_conversation(user, payload)
    return ConversationRead.model_validate(conversation)


@router.get(
    "/conversations",
    response_model=PageResponse[ConversationRead],
    summary="List your conversations",
)
async def list_conversations(
    user: CurrentUser, service: AssistantDep, params: Pagination
) -> PageResponse[ConversationRead]:
    items, total = await service.list_conversations(user.id, params=params)
    return PageResponse[ConversationRead].build(
        [ConversationRead.model_validate(item) for item in items], total=total, params=params
    )


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationRead,
    summary="Get one conversation",
)
async def get_conversation(
    conversation_id: uuid.UUID, user: CurrentUser, service: AssistantDep
) -> ConversationRead:
    conversation = await service.get_conversation(conversation_id, user.id)
    return ConversationRead.model_validate(conversation)


@router.get(
    "/conversations/{conversation_id}/messages",
    response_model=PageResponse[MessageRead],
    summary="List messages",
)
async def list_messages(
    conversation_id: uuid.UUID,
    user: CurrentUser,
    service: AssistantDep,
    params: Pagination,
) -> PageResponse[MessageRead]:
    items, total = await service.list_messages(conversation_id, user.id, params=params)
    return PageResponse[MessageRead].build(
        [MessageRead.model_validate(item) for item in items], total=total, params=params
    )


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Send a message",
)
async def post_message(
    conversation_id: uuid.UUID,
    payload: MessageCreate,
    user: CurrentUser,
    service: AssistantDep,
) -> MessageResponse:
    """Send a turn and get the assistant's answer.

    The assistant reads your data through tools that are scoped to you, and returns a
    structured answer whose interpretations each cite at least one retrieved fact.

    If the turn produced any **proposals**, they are returned in `proposals` with status
    `pending_confirmation`. **Nothing has been written to your goals or actions at that
    point** — confirming is a separate, explicit call.

    Returns 503 if the assistant could not produce a safe, valid answer. Your data is never
    modified by a failed turn.
    """
    message, result, proposals = await service.post_message(user, conversation_id, payload)
    return MessageResponse(
        message=MessageRead.model_validate(message),
        tool_calls=[
            ToolCallTrace(tool_name=call.name, ok=call.ok) for call in result.tool_invocations
        ],
        proposals=[ProposalRead.model_validate(item) for item in proposals],
    )


# --------------------------------------------------------------------------- #
# Weekly Intelligence -> AI narration (Phase I/J)
# --------------------------------------------------------------------------- #


@router.post(
    "/goals/{goal_id}/weekly-summary",
    response_model=WeeklySummaryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate this week's AI narrative for a goal",
)
async def generate_weekly_summary(
    goal_id: uuid.UUID,
    user: CurrentUser,
    service: AssistantDep,
    week_start: Annotated[
        date | None,
        Query(description="Monday of a specific past ISO week. Omit for the current week."),
    ] = None,
) -> WeeklySummaryResponse:
    """A natural-language weekly retrospective, grounded entirely in deterministic
    evidence (`app.services.intelligence_service.WeeklyIntelligenceService`).

    The model interprets; it never calculates. Every fact in the response came from a
    tool call over your own data, and every interpretation cites at least one of those
    facts. Regenerating for the same week replaces nothing — each call stores a new
    `AIInsight` row, so past narratives remain readable even after the underlying data
    changes.

    Returns 404 if the goal is not yours, 503 if the assistant could not produce a safe,
    valid answer (nothing is stored in that case).
    """
    insight, result = await service.weekly_summary(user, goal_id=goal_id, week_start=week_start)
    return WeeklySummaryResponse(
        insight=AIInsightRead.model_validate(insight),
        tool_calls=[
            ToolCallTrace(tool_name=call.name, ok=call.ok) for call in result.tool_invocations
        ],
    )


@router.get(
    "/insights",
    response_model=PageResponse[AIInsightRead],
    summary="List your AI-generated narratives",
)
async def list_ai_insights(
    user: CurrentUser,
    service: AssistantDep,
    params: Pagination,
    goal_id: Annotated[uuid.UUID | None, Query(description="Filter by goal.")] = None,
) -> PageResponse[AIInsightRead]:
    """Previously generated weekly narratives, most recent period first.

    Kept separate from `GET /insights` (the deterministic, rule-based insights) so
    model-authored narrative is never confused with computed truth.
    """
    items, total = await service.list_insights(user.id, params=params, goal_id=goal_id)
    return PageResponse[AIInsightRead].build(
        [AIInsightRead.model_validate(item) for item in items], total=total, params=params
    )


# --------------------------------------------------------------------------- #
# Proposals
# --------------------------------------------------------------------------- #


@router.get("/proposals", response_model=PageResponse[ProposalRead], summary="List AI proposals")
async def list_proposals(
    user: CurrentUser,
    service: AssistantDep,
    params: Pagination,
    status_filter: Annotated[
        ProposalStatus | None, Query(alias="status", description="Filter by status.")
    ] = None,
    conversation_id: Annotated[uuid.UUID | None, Query()] = None,
) -> PageResponse[ProposalRead]:
    """Changes the assistant has proposed, and what became of them."""
    items, total = await service.list_proposals(
        user.id, params=params, status=status_filter, conversation_id=conversation_id
    )
    return PageResponse[ProposalRead].build(
        [ProposalRead.model_validate(item) for item in items], total=total, params=params
    )


@router.get("/proposals/{proposal_id}", response_model=ProposalRead, summary="Get one proposal")
async def get_proposal(
    proposal_id: uuid.UUID, user: CurrentUser, service: AssistantDep
) -> ProposalRead:
    proposal = await service.get_proposal(proposal_id, user.id)
    return ProposalRead.model_validate(proposal)


@router.post(
    "/proposals/{proposal_id}/confirm",
    response_model=ProposalConfirmResponse,
    summary="Confirm and apply a proposal",
    responses={409: {"model": ErrorResponse, "description": "Already resolved, or expired."}},
)
async def confirm_proposal(
    proposal_id: uuid.UUID, user: CurrentUser, service: AssistantDep
) -> ProposalConfirmResponse:
    """Apply a pending proposal. **This is where an AI-suggested change becomes real.**

    Only you can call this — the model has no way to. Every business rule is re-validated
    here against current state, because the world may have changed since the proposal was
    recorded (the goal may have been deleted, a title may now collide, a limit may now be
    exceeded). The write itself goes through exactly the same service function a direct REST
    call would use.

    Returns 409 if the proposal was already confirmed or rejected, or if it has expired.
    """
    proposal, entity_type, entity_id, entity = await service.confirm_proposal(user, proposal_id)
    return ProposalConfirmResponse(
        proposal=ProposalRead.model_validate(proposal),
        entity_type=entity_type,
        entity_id=entity_id,
        entity=entity,
    )


@router.post(
    "/proposals/{proposal_id}/reject",
    response_model=ProposalRead,
    summary="Reject a proposal",
    responses={409: {"model": ErrorResponse}},
)
async def reject_proposal(
    proposal_id: uuid.UUID, user: CurrentUser, service: AssistantDep
) -> ProposalRead:
    """Decline a pending proposal. Nothing is written to your data."""
    proposal = await service.reject_proposal(user, proposal_id)
    return ProposalRead.model_validate(proposal)
