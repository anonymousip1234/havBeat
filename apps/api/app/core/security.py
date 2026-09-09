"""Password hashing (bcrypt) and JWT encode/decode helpers.

We use the ``bcrypt`` package directly rather than passlib: recent bcrypt releases
removed the private ``__about__`` attribute that passlib's backend probes, which makes
the passlib+bcrypt combination fragile. Direct use is a handful of lines and has no
such coupling.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Final

import bcrypt
from jose import JWTError, jwt

from app.core.config import settings
from app.core.exceptions import UnauthorizedError

# bcrypt truncates at 72 bytes; reject longer input rather than silently ignoring it.
MAX_PASSWORD_BYTES: Final[int] = 72
MIN_PASSWORD_LENGTH: Final[int] = 8


class TokenType(StrEnum):
    ACCESS = "access"  # noqa: S105 - token *type* label, not a secret
    REFRESH = "refresh"  # noqa: S105


# --------------------------------------------------------------------------- #
# Passwords
# --------------------------------------------------------------------------- #


def hash_password(password: str) -> str:
    """Hash a plaintext password with bcrypt, returning the encoded digest."""
    encoded = password.encode("utf-8")
    if len(encoded) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Password must not exceed {MAX_PASSWORD_BYTES} bytes when UTF-8 encoded.")
    salt = bcrypt.gensalt(rounds=settings.BCRYPT_ROUNDS)
    return bcrypt.hashpw(encoded, salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Constant-time verification of a plaintext password against a stored hash.

    Returns ``False`` rather than raising on malformed input, so that a corrupt hash
    behaves like a failed login instead of a 500.
    """
    try:
        encoded = password.encode("utf-8")
        if len(encoded) > MAX_PASSWORD_BYTES:
            return False
        return bcrypt.checkpw(encoded, password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


# --------------------------------------------------------------------------- #
# Opaque refresh tokens
# --------------------------------------------------------------------------- #


def generate_refresh_token() -> str:
    """A high-entropy opaque refresh token (the value handed to the client)."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    """Digest used for storage and lookup.

    SHA-256 keyed with the JWT secret: the token is already high-entropy so a slow
    KDF buys nothing, but we still never store the raw value, and the HMAC key means
    a leaked database alone cannot be used to build a lookup table.
    """
    return hmac.new(
        settings.JWT_SECRET.encode("utf-8"), token.encode("utf-8"), hashlib.sha256
    ).hexdigest()


# --------------------------------------------------------------------------- #
# Generic opaque tokens (password reset, email verification)
# --------------------------------------------------------------------------- #
#
# Same construction as the refresh token above (high-entropy `secrets.token_urlsafe`,
# stored only as an HMAC-SHA256 digest keyed with JWT_SECRET) generalised for any
# single-purpose, single-use, short-lived bearer token this app needs to email out —
# rather than adding a second crypto scheme per new lifecycle flow. Kept as separate
# functions from `generate_refresh_token`/`hash_refresh_token` (not a shared alias) so
# a future change to refresh-token construction cannot silently also change these.


def generate_secure_token() -> str:
    """A cryptographically random, high-entropy opaque token."""
    return secrets.token_urlsafe(32)


def hash_secure_token(token: str) -> str:
    """Digest used for storage and lookup — the raw token itself is never persisted."""
    return hmac.new(
        settings.JWT_SECRET.encode("utf-8"), token.encode("utf-8"), hashlib.sha256
    ).hexdigest()


# --------------------------------------------------------------------------- #
# JWTs
# --------------------------------------------------------------------------- #


def _encode(
    subject: str, token_type: TokenType, ttl_seconds: int, extra_claims: dict[str, Any] | None
) -> str:
    now = datetime.now(UTC)
    claims: dict[str, Any] = {
        "sub": subject,
        "type": token_type.value,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    if extra_claims:
        claims.update(extra_claims)
    return jwt.encode(claims, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def create_access_token(
    subject: str | uuid.UUID,
    *,
    ttl_seconds: int | None = None,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    return _encode(
        str(subject),
        TokenType.ACCESS,
        settings.JWT_ACCESS_TTL if ttl_seconds is None else ttl_seconds,
        extra_claims,
    )


def create_refresh_jwt(
    subject: str | uuid.UUID,
    *,
    ttl_seconds: int | None = None,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    """A JWT-shaped refresh token.

    The API issues *opaque* refresh tokens (see :func:`generate_refresh_token`) so they
    can be revoked server-side; this helper exists for symmetry and for tests.
    """
    return _encode(
        str(subject),
        TokenType.REFRESH,
        settings.JWT_REFRESH_TTL if ttl_seconds is None else ttl_seconds,
        extra_claims,
    )


def decode_token(token: str, *, expected_type: TokenType | None = None) -> dict[str, Any]:
    """Decode and verify a JWT.

    Raises :class:`UnauthorizedError` on any signature, expiry, or claim problem, so
    callers never have to distinguish between failure modes (and we never tell the
    client which one it was).
    """
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require_exp": True, "require_sub": True},
        )
    except JWTError as exc:
        raise UnauthorizedError("Token is invalid or has expired.") from exc

    if expected_type is not None and claims.get("type") != expected_type.value:
        raise UnauthorizedError("Token is not valid for this operation.")
    return claims


def subject_uuid(claims: dict[str, Any]) -> uuid.UUID:
    """Extract the ``sub`` claim as a UUID."""
    try:
        return uuid.UUID(str(claims["sub"]))
    except (KeyError, ValueError) as exc:
        raise UnauthorizedError("Token subject is malformed.") from exc
