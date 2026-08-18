from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession, IdempotencyKey, Pagination
from app.core.pagination import PageResponse
from app.schemas.action_log import ActionLogCreate, ActionLogRead, ActionLogWithMetric
from app.schemas.common import ErrorResponse
from app.services.action_log_service import ActionLogService

router = APIRouter(
    prefix="/action-logs",
    tags=["action-logs"],
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)


def get_log_service(session: DbSession) -> ActionLogService:
    return ActionLogService(session)


LogServiceDep = Annotated[ActionLogService, Depends(get_log_service)]


@router.post(
    "",
    response_model=ActionLogWithMetric,
    status_code=status.HTTP_201_CREATED,
    summary="Log an action for a day",
)
async def create_action_log(
    payload: ActionLogCreate,
    user: CurrentUser,
    service: LogServiceDep,
    idempotency_key: IdempotencyKey,
) -> ActionLogWithMetric:
    """Record what happened for one action on one local day.

    **An `Idempotency-Key` header is required.** Repeating a request with the same key
    returns the original result without writing anything, so a client retry after a dropped
    connection cannot double-log a day.

    This endpoint is also how you *correct* a day: if a log already exists for the action
    and date, a new row is inserted and the previous one is marked superseded. Logs are
    never edited in place.

    `local_date` is computed server-side from your profile timezone. Supplying it is only
    permitted for backfilling an earlier day.

    The affected daily and weekly metrics are recomputed in the **same transaction**, so
    the `daily_score` in the response is already consistent with the write.
    """
    result = await service.create_log(user, payload, idempotency_key=idempotency_key)
    return ActionLogWithMetric(
        log=ActionLogRead.model_validate(result.log),
        daily_score=result.daily_score,
        scoring_algorithm_version=result.scoring_algorithm_version,
        superseded_log_id=result.superseded_log_id,
    )


@router.get("", response_model=PageResponse[ActionLogRead], summary="List action logs")
async def list_action_logs(
    user: CurrentUser,
    service: LogServiceDep,
    params: Pagination,
    action_id: Annotated[uuid.UUID | None, Query(description="Filter by action.")] = None,
    goal_id: Annotated[uuid.UUID | None, Query(description="Filter by goal.")] = None,
    start_date: Annotated[
        date | None, Query(description="Inclusive lower bound (local date).")
    ] = None,
    end_date: Annotated[
        date | None, Query(description="Inclusive upper bound (local date).")
    ] = None,
    include_superseded: Annotated[
        bool,
        Query(description="Include corrected-away rows. Default false, i.e. current truth only."),
    ] = False,
) -> PageResponse[ActionLogRead]:
    """List your logs, most recent local date first.

    By default only *live* rows are returned. Pass `include_superseded=true` to see the full
    correction history.
    """
    logs, total = await service.list_logs(
        user.id,
        params=params,
        action_id=action_id,
        goal_id=goal_id,
        start_date=start_date,
        end_date=end_date,
        include_superseded=include_superseded,
    )
    return PageResponse[ActionLogRead].build(
        [ActionLogRead.model_validate(log) for log in logs], total=total, params=params
    )


@router.get("/{log_id}", response_model=ActionLogRead, summary="Get one action log")
async def get_action_log(
    log_id: uuid.UUID,
    user: CurrentUser,
    service: LogServiceDep,
) -> ActionLogRead:
    log = await service.get_log(log_id, user.id)
    return ActionLogRead.model_validate(log)
