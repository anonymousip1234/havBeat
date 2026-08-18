"""Shared FastAPI dependencies.

The ``get_owned_*`` dependencies are the enforcement point for rule 3: a resource that
does not belong to the caller yields **404, never 403**. Returning 403 would confirm that
the id exists and belongs to somebody, which is an information leak; 404 says only "not
yours to see", which is all a client needs to know.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Header, Path, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import UnauthorizedError, ValidationError
from app.core.pagination import PageParams
from app.db.session import get_db
from app.models.action import Action
from app.models.goal import Goal
from app.models.user import User
from app.services.action_service import ActionService
from app.services.auth_service import LocalJWTAuthProvider
from app.services.goal_service import GoalService

__all__ = [
    "CurrentUser",
    "DbSession",
    "IdempotencyKey",
    "OwnedAction",
    "OwnedGoal",
    "Pagination",
    "get_action_service",
    "get_auth_provider",
    "get_current_user",
    "get_db",
    "get_goal_service",
    "get_owned_action",
    "get_owned_goal",
]

#: ``auto_error=False`` so a missing header raises our own envelope-shaped 401 rather than
#: Starlette's bare ``{"detail": ...}``.
bearer_scheme = HTTPBearer(auto_error=False, description="JWT access token")


async def get_session(session: AsyncSession = Depends(get_db)) -> AsyncIterator[AsyncSession]:
    """Re-export of `get_db` so routers depend only on `app.api.deps`."""
    yield session


DbSession = Annotated[AsyncSession, Depends(get_db)]


def get_auth_provider(session: DbSession) -> LocalJWTAuthProvider:
    return LocalJWTAuthProvider(session)


AuthProviderDep = Annotated[LocalJWTAuthProvider, Depends(get_auth_provider)]


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    auth: AuthProviderDep,
) -> User:
    """Resolve the bearer token to an active user."""
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError("An access token is required.")
    if credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("Authorization scheme must be Bearer.")
    return await auth.authenticate_access_token(credentials.credentials)


CurrentUser = Annotated[User, Depends(get_current_user)]
Pagination = Annotated[PageParams, Depends()]


# --------------------------------------------------------------------------- #
# Ownership-scoped fetches
# --------------------------------------------------------------------------- #


def get_goal_service(session: DbSession) -> GoalService:
    return GoalService(session)


def get_action_service(session: DbSession) -> ActionService:
    return ActionService(session)


async def get_owned_goal(
    goal_id: Annotated[uuid.UUID, Path(description="Goal id.")],
    user: CurrentUser,
    service: Annotated[GoalService, Depends(get_goal_service)],
) -> Goal:
    """Fetch a goal belonging to the caller, else 404.

    The lookup goes through `ScopedRepository.get_owned`, which puts ``user_id`` in the
    WHERE clause — the ownership check *is* the query, so there is no separate comparison
    that could be forgotten.
    """
    return await service.get_goal(goal_id, user.id)


async def get_owned_action(
    action_id: Annotated[uuid.UUID, Path(description="Action id.")],
    user: CurrentUser,
    service: Annotated[ActionService, Depends(get_action_service)],
) -> Action:
    """Fetch an action belonging to the caller, else 404."""
    return await service.get_action(action_id, user.id)


OwnedGoal = Annotated[Goal, Depends(get_owned_goal)]
OwnedAction = Annotated[Action, Depends(get_owned_action)]


# --------------------------------------------------------------------------- #
# Misc
# --------------------------------------------------------------------------- #


async def get_idempotency_key(
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            description="Required. A unique key per logical write, so retries cannot double-log.",
        ),
    ] = None,
) -> str:
    """Require and validate the ``Idempotency-Key`` header."""
    if idempotency_key is None or not idempotency_key.strip():
        raise ValidationError(
            "The Idempotency-Key header is required for this request. Send a unique value "
            "(for example a UUID) per logical write so that a retry cannot create a duplicate."
        )
    key = idempotency_key.strip()
    if len(key) > 128:
        raise ValidationError("Idempotency-Key must not exceed 128 characters.")
    return key


IdempotencyKey = Annotated[str, Depends(get_idempotency_key)]


def client_ip(request: Request) -> str:
    """Best-effort client address for rate limiting."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
