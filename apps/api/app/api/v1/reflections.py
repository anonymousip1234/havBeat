from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import CurrentUser, DbSession, Pagination
from app.core.pagination import PageResponse
from app.schemas.common import ErrorResponse
from app.schemas.reflection import ReflectionCreate, ReflectionRead, ReflectionUpdate
from app.services.reflection_service import ReflectionService

router = APIRouter(
    prefix="/reflections",
    tags=["reflections"],
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)


def get_reflection_service(session: DbSession) -> ReflectionService:
    return ReflectionService(session)


ServiceDep = Annotated[ReflectionService, Depends(get_reflection_service)]


@router.post(
    "",
    response_model=ReflectionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Write a reflection",
)
async def create_reflection(
    payload: ReflectionCreate,
    user: CurrentUser,
    service: ServiceDep,
) -> ReflectionRead:
    """Record a free-text note about a day, optionally tied to one goal.

    As with action logs, `local_date` is computed server-side from your timezone and frozen
    once written.
    """
    reflection = await service.create_reflection(user, payload)
    return ReflectionRead.model_validate(reflection)


@router.get("", response_model=PageResponse[ReflectionRead], summary="List reflections")
async def list_reflections(
    user: CurrentUser,
    service: ServiceDep,
    params: Pagination,
    goal_id: Annotated[uuid.UUID | None, Query(description="Filter by goal.")] = None,
    start_date: Annotated[date | None, Query(description="Inclusive lower bound.")] = None,
    end_date: Annotated[date | None, Query(description="Inclusive upper bound.")] = None,
) -> PageResponse[ReflectionRead]:
    items, total = await service.list_reflections(
        user.id, params=params, goal_id=goal_id, start_date=start_date, end_date=end_date
    )
    return PageResponse[ReflectionRead].build(
        [ReflectionRead.model_validate(item) for item in items], total=total, params=params
    )


@router.get("/{reflection_id}", response_model=ReflectionRead, summary="Get one reflection")
async def get_reflection(
    reflection_id: uuid.UUID, user: CurrentUser, service: ServiceDep
) -> ReflectionRead:
    reflection = await service.get_reflection(reflection_id, user.id)
    return ReflectionRead.model_validate(reflection)


@router.patch("/{reflection_id}", response_model=ReflectionRead, summary="Edit a reflection")
async def update_reflection(
    reflection_id: uuid.UUID,
    payload: ReflectionUpdate,
    user: CurrentUser,
    service: ServiceDep,
) -> ReflectionRead:
    """Edit the text or mood.

    Unlike action logs, reflections are mutable — nothing is scored from them, so there is no
    evidence trail to preserve. `local_date` stays frozen.
    """
    reflection = await service.get_reflection(reflection_id, user.id)
    updated = await service.update_reflection(reflection, payload)
    return ReflectionRead.model_validate(updated)


@router.delete(
    "/{reflection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a reflection",
)
async def delete_reflection(
    reflection_id: uuid.UUID, user: CurrentUser, service: ServiceDep
) -> Response:
    reflection = await service.get_reflection(reflection_id, user.id)
    await service.delete_reflection(reflection)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
