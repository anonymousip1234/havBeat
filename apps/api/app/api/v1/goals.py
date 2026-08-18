from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import (
    CurrentUser,
    OwnedGoal,
    Pagination,
    get_action_service,
    get_goal_service,
)
from app.core.pagination import PageResponse
from app.models.enums import GoalStatus
from app.schemas.action import ActionCreate, ActionRead
from app.schemas.common import ErrorResponse
from app.schemas.goal import GoalCreate, GoalRead, GoalUpdate, GoalWithStats
from app.services.action_service import ActionService
from app.services.goal_service import GoalService

router = APIRouter(
    prefix="/goals",
    tags=["goals"],
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)

GoalServiceDep = Annotated[GoalService, Depends(get_goal_service)]
ActionServiceDep = Annotated[ActionService, Depends(get_action_service)]


@router.post(
    "",
    response_model=GoalRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a goal",
    responses={409: {"model": ErrorResponse}},
)
async def create_goal(payload: GoalCreate, user: CurrentUser, service: GoalServiceDep) -> GoalRead:
    goal = await service.create_goal(user.id, payload)
    return GoalRead.model_validate(goal)


@router.get("", response_model=PageResponse[GoalWithStats], summary="List your goals")
async def list_goals(
    user: CurrentUser,
    service: GoalServiceDep,
    params: Pagination,
    status_filter: Annotated[
        GoalStatus | None, Query(alias="status", description="Filter by lifecycle status.")
    ] = None,
) -> PageResponse[GoalWithStats]:
    """List goals owned by the caller, newest first, with cheap per-goal rollups."""
    goals, total = await service.list_goals(user.id, params=params, status=status_filter)
    counts = await service.action_counts(goals, user.id)

    items = []
    for goal in goals:
        item = GoalWithStats.model_validate(goal)
        item.action_count = counts.get(goal.id, 0)
        items.append(item)
    return PageResponse[GoalWithStats].build(items, total=total, params=params)


@router.get("/{goal_id}", response_model=GoalRead, summary="Get one goal")
async def get_goal(goal: OwnedGoal) -> GoalRead:
    """Returns 404 for a goal that is not yours — never 403."""
    return GoalRead.model_validate(goal)


@router.patch("/{goal_id}", response_model=GoalRead, summary="Update a goal")
async def update_goal(
    payload: GoalUpdate,
    goal: OwnedGoal,
    service: GoalServiceDep,
) -> GoalRead:
    """Partial update. `start_date` is immutable — see the schema for why."""
    updated = await service.update_goal(goal, payload)
    return GoalRead.model_validate(updated)


@router.delete(
    "/{goal_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a goal",
)
async def delete_goal(goal: OwnedGoal, service: GoalServiceDep) -> Response:
    """Soft-delete a goal and its actions.

    Historical metric rows are retained: deletion stops future expectations, it does not
    rewrite the past.
    """
    await service.delete_goal(goal)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- #
# Nested actions
# --------------------------------------------------------------------------- #


@router.post(
    "/{goal_id}/actions",
    response_model=ActionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add an action to a goal",
)
async def create_action(
    payload: ActionCreate,
    goal: OwnedGoal,
    service: ActionServiceDep,
) -> ActionRead:
    action = await service.create_action(goal, payload)
    return ActionRead.model_validate(action)


@router.get(
    "/{goal_id}/actions",
    response_model=PageResponse[ActionRead],
    summary="List a goal's actions",
)
async def list_goal_actions(
    goal: OwnedGoal,
    user: CurrentUser,
    service: ActionServiceDep,
    params: Pagination,
) -> PageResponse[ActionRead]:
    actions, total = await service.list_actions_for_goal(goal.id, user.id, params=params)
    return PageResponse[ActionRead].build(
        [ActionRead.model_validate(action) for action in actions], total=total, params=params
    )
