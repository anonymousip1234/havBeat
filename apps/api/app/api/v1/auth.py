from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header, Request, status

from app.api.deps import AuthProviderDep, CurrentUser
from app.schemas.auth import AuthResponse, LoginRequest, LogoutRequest, RefreshRequest
from app.schemas.common import ErrorResponse, Message
from app.schemas.user import UserCreate, UserRead

router = APIRouter(
    prefix="/auth",
    tags=["auth"],
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)

UserAgent = Annotated[str | None, Header(alias="User-Agent", include_in_schema=False)]


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an account",
)
async def register(
    payload: UserCreate,
    auth: AuthProviderDep,
    user_agent: UserAgent = None,
) -> AuthResponse:
    """Register a new user and return an initial token pair.

    The `timezone` supplied here becomes the authority for computing `local_date` on every
    subsequent action log and reflection, so it is validated against the IANA database.
    """
    user, tokens = await auth.register(payload, user_agent=user_agent)
    return AuthResponse(user=UserRead.model_validate(user), tokens=tokens)


@router.post("/login", response_model=AuthResponse, summary="Exchange credentials for tokens")
async def login(
    payload: LoginRequest,
    auth: AuthProviderDep,
    user_agent: UserAgent = None,
) -> AuthResponse:
    """Authenticate and receive an access/refresh token pair.

    Responses are deliberately identical for an unknown address and a wrong password.
    """
    user, tokens = await auth.login(payload.email, payload.password, user_agent=user_agent)
    return AuthResponse(user=UserRead.model_validate(user), tokens=tokens)


@router.post("/refresh", response_model=AuthResponse, summary="Rotate a refresh token")
async def refresh(
    payload: RefreshRequest,
    auth: AuthProviderDep,
    user_agent: UserAgent = None,
) -> AuthResponse:
    """Exchange a refresh token for a new pair.

    Rotating: the presented token is revoked. Presenting an already-revoked token is treated
    as possible theft and revokes every session for that account.
    """
    user, tokens = await auth.refresh(payload.refresh_token, user_agent=user_agent)
    return AuthResponse(user=UserRead.model_validate(user), tokens=tokens)


@router.post("/logout", response_model=Message, summary="Revoke a session")
async def logout(
    payload: LogoutRequest,
    user: CurrentUser,
    auth: AuthProviderDep,
) -> Message:
    """Revoke the supplied refresh token, or every session when `all_sessions` is true.

    Idempotent — logging out twice is not an error.
    """
    count = await auth.logout(user.id, payload.refresh_token, all_sessions=payload.all_sessions)
    return Message(message=f"Revoked {count} session(s).")


@router.get("/me", response_model=UserRead, summary="The authenticated user")
async def me(user: CurrentUser, request: Request) -> UserRead:
    return UserRead.model_validate(user)
