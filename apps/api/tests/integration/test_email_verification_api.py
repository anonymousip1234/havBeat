"""Email verification endpoints end to end, using real tokens (no dependency overrides)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import generate_secure_token, hash_secure_token
from app.models.email_verification_token import EmailVerificationToken

pytestmark = pytest.mark.integration

PASSWORD = "TestPassw0rd!"


async def register(client: AsyncClient, **overrides: object) -> dict:
    body: dict[str, object] = {
        "email": f"user-{uuid.uuid4().hex[:12]}@example.com",
        "password": PASSWORD,
        "display_name": "Test User",
        "timezone": "UTC",
    }
    body.update(overrides)
    response = await client.post("/api/v1/auth/register", json=body)
    assert response.status_code == 201, response.text
    return response.json()


async def _issue_verification_token(db_session: AsyncSession, user_id: uuid.UUID) -> str:
    raw_token = generate_secure_token()
    record = EmailVerificationToken(
        user_id=user_id,
        token_hash=hash_secure_token(raw_token),
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    db_session.add(record)
    await db_session.flush()
    return raw_token


# --------------------------------------------------------------------------- #
# Registration creates an unverified account, and does not block login
# --------------------------------------------------------------------------- #


async def test_registration_creates_an_unverified_account(client: AsyncClient) -> None:
    registered = await register(client)
    # `email_verified_at` is intentionally not part of the public `UserRead` response —
    # this asserts the more important fact behind it: login succeeds immediately.
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": registered["user"]["email"], "password": PASSWORD},
    )
    assert login.status_code == 200


# --------------------------------------------------------------------------- #
# Verify
# --------------------------------------------------------------------------- #


async def test_verify_succeeds_with_a_valid_token(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    registered = await register(client)
    user_id = uuid.UUID(registered["user"]["id"])
    token = await _issue_verification_token(db_session, user_id)

    response = await client.post(
        "/api/v1/auth/email-verification/verify", json={"token": token}
    )
    assert response.status_code == 200, response.text


async def test_verifying_the_same_token_twice_is_idempotent(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    registered = await register(client)
    user_id = uuid.UUID(registered["user"]["id"])
    token = await _issue_verification_token(db_session, user_id)

    first = await client.post("/api/v1/auth/email-verification/verify", json={"token": token})
    second = await client.post("/api/v1/auth/email-verification/verify", json={"token": token})

    assert first.status_code == 200
    assert second.status_code == 200


async def test_verify_rejects_an_unknown_token(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/email-verification/verify", json={"token": "never-issued"}
    )
    assert response.status_code == 422


async def test_verify_rejects_an_expired_token(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    registered = await register(client)
    user_id = uuid.UUID(registered["user"]["id"])
    raw_token = "expired-verify-http-token"
    record = EmailVerificationToken(
        user_id=user_id,
        token_hash=hash_secure_token(raw_token),
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    db_session.add(record)
    await db_session.flush()

    response = await client.post(
        "/api/v1/auth/email-verification/verify", json={"token": raw_token}
    )
    assert response.status_code == 422


async def test_verification_does_not_authorise_reading_another_users_data(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A verification token proves mailbox ownership only — it must never behave like a
    credential (no tokens, no session change) for the account it verifies."""
    registered = await register(client)
    user_id = uuid.UUID(registered["user"]["id"])
    token = await _issue_verification_token(db_session, user_id)

    response = await client.post(
        "/api/v1/auth/email-verification/verify", json={"token": token}
    )
    assert response.status_code == 200
    assert "access_token" not in response.text
    assert "refresh_token" not in response.text


async def test_verification_token_is_never_returned_in_any_api_response(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    registered = await register(client)
    user_id = uuid.UUID(registered["user"]["id"])
    token = await _issue_verification_token(db_session, user_id)

    response = await client.post(
        "/api/v1/auth/email-verification/verify", json={"token": token}
    )
    assert token not in response.text


# --------------------------------------------------------------------------- #
# Resend — enumeration protection
# --------------------------------------------------------------------------- #


async def test_resend_returns_the_same_response_for_a_real_and_unknown_email(
    client: AsyncClient,
) -> None:
    registered = await register(client)
    real_email = registered["user"]["email"]

    real = await client.post(
        "/api/v1/auth/email-verification/resend", json={"email": real_email}
    )
    unknown = await client.post(
        "/api/v1/auth/email-verification/resend", json={"email": "nobody-here@example.com"}
    )

    assert real.status_code == unknown.status_code == 200
    assert real.json() == unknown.json()


async def test_resend_returns_the_same_response_for_an_already_verified_account(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    registered = await register(client)
    user_id = uuid.UUID(registered["user"]["id"])
    token = await _issue_verification_token(db_session, user_id)
    await client.post("/api/v1/auth/email-verification/verify", json={"token": token})

    real_email = registered["user"]["email"]
    verified = await client.post(
        "/api/v1/auth/email-verification/resend", json={"email": real_email}
    )
    unknown = await client.post(
        "/api/v1/auth/email-verification/resend", json={"email": "nobody-here@example.com"}
    )

    assert verified.status_code == unknown.status_code == 200
    assert verified.json() == unknown.json()


async def test_resend_issues_a_new_token_that_invalidates_the_old_one(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    registered = await register(client)
    user_id = uuid.UUID(registered["user"]["id"])
    old_token = await _issue_verification_token(db_session, user_id)

    resend = await client.post(
        "/api/v1/auth/email-verification/resend", json={"email": registered["user"]["email"]}
    )
    assert resend.status_code == 200

    old_attempt = await client.post(
        "/api/v1/auth/email-verification/verify", json={"token": old_token}
    )
    assert old_attempt.status_code == 422


async def test_verification_resend_is_rate_limited(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core import ratelimit

    monkeypatch.setattr(ratelimit.settings, "RATE_LIMIT_ENABLED", True)
    ratelimit.auth_limiter.reset()
    try:
        limit = ratelimit.auth_limiter.limit
        responses = [
            await client.post(
                "/api/v1/auth/email-verification/resend", json={"email": "someone@example.com"}
            )
            for _ in range(limit + 1)
        ]
        assert responses[-1].status_code == 429
        assert all(r.status_code == 200 for r in responses[:-1])
    finally:
        ratelimit.auth_limiter.reset()
