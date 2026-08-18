from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import CurrentUser, OwnedAction, Pagination, get_action_service
from app.core.pagination import PageResponse
from app.schemas.action import ActionRead, ActionUpdate
from app.schemas.common import ErrorResponse
from app.services.action_service import ActionService

router = APIRouter(
    prefix="/actions",
    tags=["actions"],
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)

ActionServiceDep = Annotated[ActionService, Depends(get_action_service)]


@router.get("", response_model=PageResponse[ActionRead], summary="List your actions")
async def list_actions(
    user: CurrentUser,
    service: ActionServiceDep,
    params: Pagination,
    goal_id: Annotated[uuid.UUID | None, Query(description="Restrict to one goal.")] = None,
) -> PageResponse[ActionRead]:
    actions, total = await service.list_actions(user.id, params=params, goal_id=goal_id)
    return PageResponse[ActionRead].build(
        [ActionRead.model_validate(action) for action in actions], total=total, params=params
    )


@router.get("/{action_id}", response_model=ActionRead, summary="Get one action")
async def get_action(action: OwnedAction) -> ActionRead:
    """Returns 404 for an action that is not yours — never 403."""
    return ActionRead.model_validate(action)


@router.patch("/{action_id}", response_model=ActionRead, summary="Update an action")
async def update_action(
    payload: ActionUpdate,
    action: OwnedAction,
    service: ActionServiceDep,
) -> ActionRead:
    """Partial update.

    `start_date` is immutable, and a `weight` change is not retroactive: already-computed
    metric rows keep the score they were computed with.
    """
    updated = await service.update_action(action, payload)
    return ActionRead.model_validate(updated)


@router.delete("/{action_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete an action")
async def delete_action(action: OwnedAction, service: ActionServiceDep) -> Response:
    """Soft-delete an action.

    Its logs are kept as evidence. The action stops being eligible from today onward, so
    future scores no longer expect it while past scores are unchanged.
    """
    await service.delete_action(action)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
