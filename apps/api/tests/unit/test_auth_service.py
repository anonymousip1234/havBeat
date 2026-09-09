"""Password hashing and JWT encode/decode/expiry.

Pure crypto/token behaviour — no database needed.
"""

from __future__ import annotations

import time
import uuid

import pytest
from jose import jwt

from app.core.config import settings
from app.core.exceptions import UnauthorizedError
from app.core.security import (
    MAX_PASSWORD_BYTES,
    TokenType,
    create_access_token,
    create_refresh_jwt,
    decode_token,
    generate_refresh_token,
    generate_secure_token,
    hash_password,
    hash_refresh_token,
    hash_secure_token,
    subject_uuid,
    verify_password,
)

# --------------------------------------------------------------------------- #
# Passwords
# --------------------------------------------------------------------------- #


def test_hash_password_produces_verifiable_bcrypt_digest() -> None:
    digest = hash_password("CorrectHorse1")
    assert digest.startswith("$2b$")
    assert verify_password("CorrectHorse1", digest)


def test_hash_password_is_salted() -> None:
    """Two hashes of the same password must differ, or the hashes are not salted."""
    first = hash_password("CorrectHorse1")
    second = hash_password("CorrectHorse1")
    assert first != second
    assert verify_password("CorrectHorse1", first)
    assert verify_password("CorrectHorse1", second)


def test_verify_password_rejects_wrong_password() -> None:
    digest = hash_password("CorrectHorse1")
    assert not verify_password("correcthorse1", digest)
    assert not verify_password("", digest)
    assert not verify_password("CorrectHorse2", digest)


def test_verify_password_returns_false_for_malformed_hash() -> None:
    """A corrupt stored hash should behave like a failed login, not a 500."""
    assert not verify_password("anything", "not-a-bcrypt-hash")
    assert not verify_password("anything", "")


def test_hash_password_rejects_overlong_input() -> None:
    """bcrypt silently truncates past 72 bytes, so we reject rather than mislead."""
    with pytest.raises(ValueError, match="72 bytes"):
        hash_password("a" * (MAX_PASSWORD_BYTES + 1))


def test_verify_password_rejects_overlong_input() -> None:
    digest = hash_password("a" * MAX_PASSWORD_BYTES)
    assert not verify_password("a" * (MAX_PASSWORD_BYTES + 1), digest)


def test_multibyte_password_is_measured_in_bytes() -> None:
    """A 3-byte-per-char password hits the byte limit well before 72 characters."""
    password = "é" * 36  # 72 bytes exactly
    assert verify_password(password, hash_password(password))
    with pytest.raises(ValueError):
        hash_password("é" * 37)  # 74 bytes


# --------------------------------------------------------------------------- #
# Refresh tokens
# --------------------------------------------------------------------------- #


def test_generate_refresh_token_is_high_entropy_and_unique() -> None:
    tokens = {generate_refresh_token() for _ in range(50)}
    assert len(tokens) == 50
    assert all(len(token) >= 40 for token in tokens)


def test_hash_refresh_token_is_deterministic_and_hides_the_value() -> None:
    token = generate_refresh_token()
    digest = hash_refresh_token(token)
    assert digest == hash_refresh_token(token)
    assert token not in digest
    assert len(digest) == 64  # sha256 hex


def test_hash_refresh_token_differs_per_token() -> None:
    assert hash_refresh_token("a") != hash_refresh_token("b")


# --------------------------------------------------------------------------- #
# Generic secure tokens (password reset, email verification)
# --------------------------------------------------------------------------- #


def test_generate_secure_token_is_high_entropy_and_unique() -> None:
    tokens = {generate_secure_token() for _ in range(50)}
    assert len(tokens) == 50
    assert all(len(token) >= 32 for token in tokens)


def test_hash_secure_token_is_deterministic_and_hides_the_value() -> None:
    token = generate_secure_token()
    digest = hash_secure_token(token)
    assert digest == hash_secure_token(token)
    assert token not in digest
    assert len(digest) == 64  # sha256 hex


def test_hash_secure_token_differs_per_token() -> None:
    assert hash_secure_token("a") != hash_secure_token("b")


# --------------------------------------------------------------------------- #
# JWTs
# --------------------------------------------------------------------------- #


def test_access_token_round_trip() -> None:
    subject = uuid.uuid4()
    token = create_access_token(subject)
    claims = decode_token(token, expected_type=TokenType.ACCESS)

    assert claims["sub"] == str(subject)
    assert claims["type"] == "access"
    assert subject_uuid(claims) == subject
    assert claims["exp"] > claims["iat"]


def test_access_token_carries_extra_claims() -> None:
    token = create_access_token(uuid.uuid4(), extra_claims={"email": "[REDACTED_EMAIL_ADDRESS_4]"})
    assert decode_token(token)["email"] == "[REDACTED_EMAIL_ADDRESS_4]"


def test_each_token_has_a_unique_jti() -> None:
    subject = uuid.uuid4()
    first = decode_token(create_access_token(subject))["jti"]
    second = decode_token(create_access_token(subject))["jti"]
    assert first != second


def test_expired_token_is_rejected() -> None:
    token = create_access_token(uuid.uuid4(), ttl_seconds=-1)
    with pytest.raises(UnauthorizedError):
        decode_token(token)


def test_token_expiring_shortly_is_still_valid_now() -> None:
    token = create_access_token(uuid.uuid4(), ttl_seconds=5)
    assert decode_token(token)["type"] == "access"


def test_token_ttl_matches_requested_lifetime() -> None:
    token = create_access_token(uuid.uuid4(), ttl_seconds=120)
    claims = decode_token(token)
    assert 110 <= claims["exp"] - int(time.time()) <= 125


def test_default_access_ttl_comes_from_settings() -> None:
    claims = decode_token(create_access_token(uuid.uuid4()))
    assert claims["exp"] - claims["iat"] == settings.JWT_ACCESS_TTL


def test_refresh_jwt_uses_refresh_ttl_and_type() -> None:
    claims = decode_token(create_refresh_jwt(uuid.uuid4()), expected_type=TokenType.REFRESH)
    assert claims["type"] == "refresh"
    assert claims["exp"] - claims["iat"] == settings.JWT_REFRESH_TTL


def test_token_type_confusion_is_rejected() -> None:
    """A refresh token must not be usable as an access token."""
    refresh = create_refresh_jwt(uuid.uuid4())
    with pytest.raises(UnauthorizedError, match="not valid for this operation"):
        decode_token(refresh, expected_type=TokenType.ACCESS)

    access = create_access_token(uuid.uuid4())
    with pytest.raises(UnauthorizedError):
        decode_token(access, expected_type=TokenType.REFRESH)


def test_tampered_signature_is_rejected() -> None:
    token = create_access_token(uuid.uuid4())
    header, payload, signature = token.split(".")
    tampered = f"{header}.{payload}.{signature[:-4]}AAAA"
    with pytest.raises(UnauthorizedError):
        decode_token(tampered)


def test_token_signed_with_another_secret_is_rejected() -> None:
    """The whole point of signing: a token minted elsewhere must not be accepted."""
    forged = jwt.encode(
        {"sub": str(uuid.uuid4()), "type": "access", "exp": int(time.time()) + 600},
        "a-completely-different-secret",
        algorithm=settings.JWT_ALGORITHM,
    )
    with pytest.raises(UnauthorizedError):
        decode_token(forged)


def test_garbage_token_is_rejected() -> None:
    for value in ("", "not.a.jwt", "aaa", "..."):
        with pytest.raises(UnauthorizedError):
            decode_token(value)


def test_token_without_exp_is_rejected() -> None:
    """`require_exp` means a non-expiring token cannot be smuggled in."""
    forged = jwt.encode(
        {"sub": str(uuid.uuid4()), "type": "access"},
        settings.JWT_SECRET,
        algorithm=settings.JWT_ALGORITHM,
    )
    with pytest.raises(UnauthorizedError):
        decode_token(forged)


def test_subject_uuid_rejects_malformed_subject() -> None:
    token = jwt.encode(
        {"sub": "not-a-uuid", "type": "access", "exp": int(time.time()) + 600},
        settings.JWT_SECRET,
        algorithm=settings.JWT_ALGORITHM,
    )
    claims = decode_token(token)
    with pytest.raises(UnauthorizedError, match="malformed"):
        subject_uuid(claims)
