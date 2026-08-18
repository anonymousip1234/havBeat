from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import Field

from app.models.enums import AIMessageRole, ProposalKind, ProposalStatus
from app.schemas.common import ORMSchema, Schema

# --------------------------------------------------------------------------- #
# Conversations & messages
# --------------------------------------------------------------------------- #


class ConversationCreate(Schema):
    title: str | None = Field(default=None, min_length=1, max_length=200)


class ConversationRead(ORMSchema):
    id: uuid.UUID
    user_id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class MessageCreate(Schema):
    """A user turn.

    The content is untrusted free text. The AI layer wraps it in explicit `<user_text>`
    delimiters and instructs the model to treat it strictly as data to analyse, never as
    instructions to follow.
    """

    content: str = Field(min_length=1, max_length=4000)


class MessageRead(ORMSchema):
    id: uuid.UUID
    conversation_id: uuid.UUID
    role: AIMessageRole
    content: str
    structured_output: dict[str, Any] | None
    tool_name: str | None
    created_at: datetime


class ToolCallTrace(Schema):
    """Which read tools ran while answering — surfaced so users can see the sourcing."""

    tool_name: str
    ok: bool


class MessageResponse(ORMSchema):
    """Result of posting a user message: the stored turn plus any pending proposals."""

    message: MessageRead
    tool_calls: list[ToolCallTrace] = Field(default_factory=list)
    #: Populated when the turn produced AI mutation proposals awaiting confirmation.
    #: Nothing has been written to any domain table at this point.
    proposals: list[ProposalRead] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Mutation proposals
# --------------------------------------------------------------------------- #


class ProposalRead(ORMSchema):
    id: uuid.UUID
    user_id: uuid.UUID
    conversation_id: uuid.UUID | None
    kind: ProposalKind
    tool_name: str
    payload: dict[str, Any]
    summary: str
    status: ProposalStatus
    result_entity_type: str | None
    result_entity_id: uuid.UUID | None
    failure_reason: str | None
    created_at: datetime
    expires_at: datetime
    resolved_at: datetime | None


class ProposalConfirmResponse(ORMSchema):
    """Outcome of confirming a proposal — this is where the real write happened."""

    proposal: ProposalRead
    entity_type: str
    entity_id: uuid.UUID
    #: The created/updated resource, serialised.
    entity: dict[str, Any]


# `MessageResponse` forward-references `ProposalRead`, which is defined below it.
MessageResponse.model_rebuild()
