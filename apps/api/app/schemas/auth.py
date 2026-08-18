from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import Schema
from app.schemas.user import UserRead


class LoginRequest(Schema):
    email: EmailStr = Field(max_length=320)
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(Schema):
    refresh_token: str = Field(min_length=1, max_length=512)


class LogoutRequest(Schema):
    """Revokes one session.

    Omit `refresh_token` to revoke every session for the caller (a "log out everywhere").
    """

    refresh_token: str | None = Field(default=None, max_length=512)
    all_sessions: bool = False


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Access-token lifetime in seconds.")


class AuthResponse(BaseModel):
    """Returned by register, login, and refresh."""

    user: UserRead
    tokens: TokenPair
