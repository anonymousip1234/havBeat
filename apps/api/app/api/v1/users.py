from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import AuthProviderDep, CurrentUser
from app.schemas.common import ErrorResponse, Message
from app.schemas.user import PasswordChange, UserRead, UserUpdate

router = APIRouter(
    prefix="/users",
    tags=["users"],
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)


@router.get("/me", response_model=UserRead, summary="Get your profile")
async def get_me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)


@router.patch("/me", response_model=UserRead, summary="Update your profile")
async def update_me(
    payload: UserUpdate,
    user: CurrentUser,
    auth: AuthProviderDep,
) -> UserRead:
    """Update display name and/or timezone.

    Changing the timezone affects **future** writes only. Existing `local_date` values on
    action logs and reflections are frozen: recomputing them would move historical evidence
    onto different days and silently change past scores.
    """
    updated = await auth.update_profile(user, payload)
    return UserRead.model_validate(updated)


@router.post(
    "/me/change-password",
    response_model=Message,
    summary="Change your password",
    responses={401: {"model": ErrorResponse}},
)
async def change_password(
    payload: PasswordChange,
    user: CurrentUser,
    auth: AuthProviderDep,
) -> Message:
    """Rotate your password. Every existing session is revoked, including this one."""
    await auth.change_password(user, payload.current_password, payload.new_password)
    return Message(message="Password changed. All sessions have been signed out.")
