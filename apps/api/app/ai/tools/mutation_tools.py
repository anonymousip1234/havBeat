"""Mutation tools — which do not mutate.

Every tool in this module writes exactly one row, to ``ai_mutation_proposals``, with
``status=pending_confirmation``. **No domain table is touched.** The real write happens
only in ``POST /api/v1/ai/proposals/{id}/confirm``, an ordinary authenticated endpoint the
model cannot call, which re-validates every rule and then calls the same service function a
REST client would.

Why a proposal table rather than a confirmation flag on the request: the model's intent has
to survive across HTTP requests (the user may confirm minutes later), and it has to be
auditable afterwards. A row is the natural representation of both.

`suggest_action_plan` is read/compose-only and writes nothing at all, not even a proposal.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any

from pydantic import Field

from app.ai.tools.registry import (
    ToolDefinition,
    ToolExecutionContext,
    ToolInput,
    ToolOutput,
    registry,
)
from app.core.config import settings
from app.core.pagination import PageParams
from app.models.ai_mutation_proposal import AIMutationProposal
from app.models.enums import AuditActor, ProposalKind, ProposalStatus
from app.repositories.ai import ProposalRepository
from app.services.audit_service import AuditService
from app.services.goal_service import GoalService
from app.services.metrics_service import MetricsService
from app.services.scoring_service import current_local_date, resolve_timezone


def _expiry() -> datetime:
    return datetime.now(UTC) + timedelta(seconds=settings.AI_PROPOSAL_TTL_SECONDS)


async def _record_proposal(
    context: ToolExecutionContext,
    *,
    kind: ProposalKind,
    tool_name: str,
    payload: dict[str, Any],
    summary: str,
) -> AIMutationProposal:
    """Persist a pending proposal and note it on the execution context."""
    proposal = AIMutationProposal(
        user_id=context.user_id,
        conversation_id=context.conversation_id,
        kind=kind,
        tool_name=tool_name,
        payload=payload,
        summary=summary,
        status=ProposalStatus.PENDING_CONFIRMATION,
        expires_at=_expiry(),
    )
    ProposalRepository(context.session).add(proposal)
    await context.session.flush()

    AuditService(context.session).record(
        event="ai_proposal.created",
        entity_type="ai_mutation_proposal",
        entity_id=proposal.id,
        user_id=context.user_id,
        actor=AuditActor.AI,
        context={"kind": kind.value, "tool": tool_name},
    )
    context.mutations_proposed.append(proposal.id)
    return proposal


class ProposalResult(ToolOutput):
    """What a mutation tool returns to the model.

    Note the wording of ``status`` and ``note``: the model is told, in the payload itself,
    that nothing has been written. This matters because the model composes the user-facing
    sentence, and we do not want it claiming a change was saved.
    """

    proposal_id: str
    status: str = ProposalStatus.PENDING_CONFIRMATION.value
    summary: str
    note: str = (
        "Nothing has been created or changed. This is a proposal that the user must "
        "explicitly confirm before it takes effect."
    )


# --------------------------------------------------------------------------- #
# create_goal
# --------------------------------------------------------------------------- #


class CreateGoalInput(ToolInput):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    start_date: date | None = Field(
        default=None, description="Defaults to the user's current local date."
    )
    target_date: date | None = None


async def create_goal(context: ToolExecutionContext, payload: CreateGoalInput) -> ProposalResult:
    """Propose a new goal. Writes only an `ai_mutation_proposals` row."""
    today = current_local_date(resolve_timezone(context.timezone_name))
    start = payload.start_date or today

    # Cheap, obviously-wrong input is rejected here so the user is not asked to confirm
    # something that would fail anyway. The authoritative validation still happens at
    # confirm time, inside `goal_service.create_goal`.
    if payload.target_date is not None and payload.target_date < start:
        raise ValueError("target_date must not be before start_date")

    body = {
        "title": payload.title.strip(),
        "description": (payload.description or None),
        "start_date": start.isoformat(),
        "target_date": payload.target_date.isoformat() if payload.target_date else None,
    }
    summary = f"Create a new goal titled '{body['title']}' starting {start.isoformat()}."
    proposal = await _record_proposal(
        context,
        kind=ProposalKind.CREATE_GOAL,
        tool_name="create_goal",
        payload=body,
        summary=summary,
    )
    return ProposalResult(proposal_id=str(proposal.id), summary=summary)


# --------------------------------------------------------------------------- #
# create_action
# --------------------------------------------------------------------------- #


class CreateActionInput(ToolInput):
    goal_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    weight: Annotated[float, Field(default=1.0, gt=0, le=9999)] = 1.0
    target_quantity: float | None = Field(default=None, gt=0)
    unit: str | None = Field(default=None, max_length=32)
    start_date: date | None = None
    end_date: date | None = None


async def create_action(
    context: ToolExecutionContext, payload: CreateActionInput
) -> ProposalResult:
    """Propose a new action on one of the caller's goals.

    The goal is resolved through the ownership-scoped service *now*, so a proposal is never
    recorded against a goal the user does not own — the model receives a NotFoundError
    instead, exactly as a REST client would.
    """
    goal = await GoalService(context.session).get_goal(payload.goal_id, context.user_id)

    today = current_local_date(resolve_timezone(context.timezone_name))
    start = payload.start_date or max(today, goal.start_date)

    body = {
        "goal_id": str(goal.id),
        "title": payload.title.strip(),
        "description": (payload.description or None),
        "weight": str(Decimal(str(payload.weight))),
        "target_quantity": str(Decimal(str(payload.target_quantity)))
        if payload.target_quantity is not None
        else None,
        "unit": (payload.unit or None),
        "start_date": start.isoformat(),
        "end_date": payload.end_date.isoformat() if payload.end_date else None,
    }
    summary = (
        f"Add a daily action '{body['title']}' to the goal '{goal.title}', "
        f"starting {start.isoformat()}."
    )
    proposal = await _record_proposal(
        context,
        kind=ProposalKind.CREATE_ACTION,
        tool_name="create_action",
        payload=body,
        summary=summary,
    )
    return ProposalResult(proposal_id=str(proposal.id), summary=summary)


# --------------------------------------------------------------------------- #
# update_action
# --------------------------------------------------------------------------- #


class UpdateActionInput(ToolInput):
    action_id: uuid.UUID
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    weight: float | None = Field(default=None, gt=0, le=9999)
    target_quantity: float | None = Field(default=None, gt=0)
    unit: str | None = Field(default=None, max_length=32)
    end_date: date | None = None
    is_active: bool | None = None


async def update_action(
    context: ToolExecutionContext, payload: UpdateActionInput
) -> ProposalResult:
    """Propose a change to one of the caller's actions."""
    from app.services.action_service import ActionService

    action = await ActionService(context.session).get_action(payload.action_id, context.user_id)

    fields = payload.model_dump(exclude_unset=True, exclude={"action_id"})
    if not fields:
        raise ValueError("update_action requires at least one field to change")

    body: dict[str, Any] = {"action_id": str(action.id)}
    for key, value in fields.items():
        if isinstance(value, date):
            body[key] = value.isoformat()
        elif isinstance(value, float):
            body[key] = str(Decimal(str(value)))
        else:
            body[key] = value

    changes = ", ".join(f"{key} -> {value}" for key, value in body.items() if key != "action_id")
    summary = f"Update the action '{action.title}': {changes}."
    proposal = await _record_proposal(
        context,
        kind=ProposalKind.UPDATE_ACTION,
        tool_name="update_action",
        payload=body,
        summary=summary,
    )
    return ProposalResult(proposal_id=str(proposal.id), summary=summary)


# --------------------------------------------------------------------------- #
# suggest_action_plan — read/compose only
# --------------------------------------------------------------------------- #


class SuggestActionPlanInput(ToolInput):
    goal_id: uuid.UUID
    #: How many actions the plan should contain.
    desired_action_count: Annotated[int, Field(default=3, ge=1, le=8)] = 3


class PlanContextOutput(ToolOutput):
    """Context for composing a plan. Writes nothing — not even a proposal.

    Returns what the goal already has, so the model proposes *complementary* steps rather
    than duplicating existing ones. Turning any suggested step into a real action requires a
    separate `create_action` call, which then requires user confirmation.
    """

    goal_title: str
    goal_description: str | None
    start_date: date
    target_date: date | None
    existing_action_titles: list[str]
    recent_average_score: float | None
    desired_action_count: int
    note: str = (
        "This is context for composing a suggestion only. No action has been created. "
        "Each action the user accepts must go through create_action and be confirmed."
    )


async def suggest_action_plan(
    context: ToolExecutionContext, payload: SuggestActionPlanInput
) -> PlanContextOutput:
    """Gather context for suggesting a set of actions for a goal."""
    from app.services.action_service import ActionService

    goal = await GoalService(context.session).get_goal(payload.goal_id, context.user_id)
    actions, _ = await ActionService(context.session).list_actions_for_goal(
        goal.id, context.user_id, params=PageParams(limit=50, offset=0)
    )

    today = current_local_date(resolve_timezone(context.timezone_name))
    metrics = MetricsService(context.session)
    rows, _version = await metrics.daily_metrics(
        goal_id=goal.id,
        user_id=context.user_id,
        start=today - timedelta(days=29),
        end=today,
    )
    average = float(sum(Decimal(row.score) for row in rows) / Decimal(len(rows))) if rows else None

    return PlanContextOutput(
        goal_title=goal.title,
        goal_description=goal.description,
        start_date=goal.start_date,
        target_date=goal.target_date,
        existing_action_titles=[action.title for action in actions],
        recent_average_score=average,
        desired_action_count=payload.desired_action_count,
    )


# --------------------------------------------------------------------------- #
# Registration
# --------------------------------------------------------------------------- #

MUTATION_TOOLS: tuple[ToolDefinition, ...] = (
    ToolDefinition(
        name="create_goal",
        description=(
            "Propose creating a new goal. Records a proposal the user must confirm; "
            "does not create anything."
        ),
        input_model=CreateGoalInput,
        output_model=ProposalResult,
        handler=create_goal,  # type: ignore[arg-type]
        mutating=True,
    ),
    ToolDefinition(
        name="create_action",
        description=(
            "Propose adding a daily action to one of the user's goals. Records a proposal "
            "the user must confirm; does not create anything."
        ),
        input_model=CreateActionInput,
        output_model=ProposalResult,
        handler=create_action,  # type: ignore[arg-type]
        mutating=True,
    ),
    ToolDefinition(
        name="update_action",
        description=(
            "Propose changing one of the user's actions. Records a proposal the user must "
            "confirm; does not change anything."
        ),
        input_model=UpdateActionInput,
        output_model=ProposalResult,
        handler=update_action,  # type: ignore[arg-type]
        mutating=True,
    ),
    ToolDefinition(
        name="suggest_action_plan",
        description=(
            "Gather context for suggesting a set of actions for a goal. Read-only: writes "
            "nothing, not even a proposal."
        ),
        input_model=SuggestActionPlanInput,
        output_model=PlanContextOutput,
        handler=suggest_action_plan,  # type: ignore[arg-type]
        mutating=False,
    ),
)

for _definition in MUTATION_TOOLS:
    registry.register(_definition)

__all__ = ["MUTATION_TOOLS"]
