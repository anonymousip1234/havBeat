from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import EmailStr, Field, field_validator

from app.core.security import MAX_PASSWORD_BYTES, MIN_PASSWORD_LENGTH
from app.schemas.common import ORMSchema, Schema, TimezoneName

Password = Annotated[str, Field(min_length=MIN_PASSWORD_LENGTH, max_length=128)]


def _check_password_strength(value: str) -> str:
    if len(value.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Password must not exceed {MAX_PASSWORD_BYTES} bytes when UTF-8 encoded.")
    if value.strip() != value:
        raise ValueError("Password must not begin or end with whitespace.")
    # A single cheap composition rule, deliberately not a maze of requirements: the
    # password must have either mixed case or a digit. Length is the setting that actually
    # matters and is enforced by the `Password` annotation.
    is_single_case = value.lower() == value or value.upper() == value
    if is_single_case and not any(ch.isdigit() for ch in value):
        raise ValueError("Password must contain either mixed case or at least one digit.")
    return value


class UserCreate(Schema):
    email: EmailStr = Field(max_length=320)
    password: Password
    display_name: str | None = Field(default=None, max_length=120)
    timezone: TimezoneName = "UTC"

    _validate_password = field_validator("password")(_check_password_strength)


class UserUpdate(Schema):
    """Partial update of the caller's own profile.

    Changing `timezone` affects only *future* writes: already-stored `local_date` values
    are frozen and are never recomputed.
    """

    display_name: str | None = Field(default=None, max_length=120)
    timezone: TimezoneName | None = None


class PasswordChange(Schema):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: Password

    _validate_password = field_validator("new_password")(_check_password_strength)


class UserRead(ORMSchema):
    id: uuid.UUID
    email: EmailStr
    display_name: str | None
    timezone: str
    is_active: bool
    created_at: datetime
    updated_at: datetime
