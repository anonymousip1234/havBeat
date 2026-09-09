from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header, Request, status

from app.api.deps import AuthProviderDep, CurrentUser
from app.schemas.auth import (
    AuthResponse,
    ForgotPasswordRequest,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    ResendVerificationRequest,
    ResetPasswordRequest,
    VerifyEmailRequest,
)
from app.schemas.common import ErrorResponse, Message
from app.schemas.user import UserCreate, UserRead

#: Identical outward wording regardless of what actually happened server-side — see
#: `LocalJWTAuthProvider.request_password_reset`/`resend_verification` docstrings for why
#: this exact string is returned for both a real and a nonexistent/ineligible account.
_PASSWORD_RESET_REQUESTED_MESSAGE = (
    "If an account exists for that email, you'll receive a password reset link shortly."
)
_VERIFICATION_RESENT_MESSAGE = (
    "If an account exists for that email and needs verifying, you'll receive a link shortly."
)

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


# --------------------------------------------------------------------------- #
# Password reset
# --------------------------------------------------------------------------- #


@router.post(
    "/password-reset/request",
    response_model=Message,
    summary="Request a password reset email",
)
async def request_password_reset(
    payload: ForgotPasswordRequest,
    auth: AuthProviderDep,
    user_agent: UserAgent = None,
) -> Message:
    """Always answers the same way, whether or not the address is registered.

    This is deliberate: revealing which is true would let a caller enumerate accounts.
    If the address exists and is active, an email is sent with a link that expires
    shortly and can be used exactly once.
    """
    await auth.request_password_reset(payload.email, user_agent=user_agent)
    return Message(message=_PASSWORD_RESET_REQUESTED_MESSAGE)


@router.post(
    "/password-reset/confirm",
    response_model=Message,
    summary="Set a new password using a reset token",
    responses={422: {"model": ErrorResponse, "description": "Invalid, expired, or used token."}},
)
async def confirm_password_reset(payload: ResetPasswordRequest, auth: AuthProviderDep) -> Message:
    """Consume a reset token and set a new password.

    Every existing session is revoked, including the one that requested the reset (there
    is no session yet at this point — this endpoint requires no authentication). Log in
    again with the new password to get a fresh token pair.
    """
    await auth.reset_password(payload.token, payload.new_password)
    return Message(message="Your password has been changed. Please sign in again.")


# --------------------------------------------------------------------------- #
# Email verification
# --------------------------------------------------------------------------- #


@router.post(
    "/email-verification/verify",
    response_model=Message,
    summary="Verify an email address",
    responses={422: {"model": ErrorResponse, "description": "Invalid or expired token."}},
)
async def verify_email(payload: VerifyEmailRequest, auth: AuthProviderDep) -> Message:
    """Confirms the caller controls the mailbox on file for their account.

    This does not gate login or any other feature — it is ownership confirmation only.
    Clicking an already-used link for an already-verified account succeeds again rather
    than erroring.
    """
    await auth.verify_email(payload.token)
    return Message(message="Your email address has been verified.")


@router.post(
    "/email-verification/resend",
    response_model=Message,
    summary="Resend the verification email",
)
async def resend_verification(
    payload: ResendVerificationRequest, auth: AuthProviderDep
) -> Message:
    """Always answers the same way, whether or not the address is registered or already
    verified — the same enumeration-safety rule as the password-reset request endpoint.
    """
    await auth.resend_verification(payload.email)
    return Message(message=_VERIFICATION_RESENT_MESSAGE)
