"""Password reset endpoints end to end, using real tokens (no dependency overrides)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_secure_token
from app.models.password_reset_token import PasswordResetToken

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


def _reset_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {"token": "irrelevant", "new_password": "BrandNewPassw0rd!"}
    body.update(overrides)
    return body


# --------------------------------------------------------------------------- #
# Request — enumeration protection
# --------------------------------------------------------------------------- #


async def test_request_reset_returns_the_same_response_for_a_real_and_unknown_email(
    client: AsyncClient,
) -> None:
    registered = await register(client)
    real_email = registered["user"]["email"]

    real = await client.post(
        "/api/v1/auth/password-reset/request", json={"email": real_email}
    )
    unknown = await client.post(
        "/api/v1/auth/password-reset/request", json={"email": "nobody-here@example.com"}
    )

    assert real.status_code == unknown.status_code == 200
    assert real.json() == unknown.json()


async def test_request_reset_accepts_a_malformed_email_as_a_normal_validation_error(
    client: AsyncClient,
) -> None:
    """Schema validation (422) is not the same channel as enumeration — a genuinely
    malformed address is fine to reject, since it never round-trips to any account."""
    response = await client.post(
        "/api/v1/auth/password-reset/request", json={"email": "not-an-email"}
    )
    assert response.status_code == 422


# --------------------------------------------------------------------------- #
# Confirm — success path
# --------------------------------------------------------------------------- #


async def _issue_reset_token(db_session: AsyncSession, user_id: uuid.UUID) -> str:
    """Bypasses email delivery entirely — the raw token is generated here directly,
    exactly as `LocalJWTAuthProvider.request_password_reset` would, so the HTTP layer's
    confirm endpoint is exercised without needing to intercept an outbound email."""
    from app.core.security import generate_secure_token

    raw_token = generate_secure_token()
    record = PasswordResetToken(
        user_id=user_id,
        token_hash=hash_secure_token(raw_token),
        expires_at=datetime.now(UTC) + timedelta(minutes=30),
    )
    db_session.add(record)
    await db_session.flush()
    return raw_token


async def test_confirm_reset_changes_the_password_and_allows_login_with_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    registered = await register(client)
    user_id = uuid.UUID(registered["user"]["id"])
    token = await _issue_reset_token(db_session, user_id)

    confirm = await client.post(
        "/api/v1/auth/password-reset/confirm", json=_reset_body(token=token)
    )
    assert confirm.status_code == 200, confirm.text

    old_login = await client.post(
        "/api/v1/auth/login",
        json={"email": registered["user"]["email"], "password": PASSWORD},
    )
    assert old_login.status_code == 401

    new_login = await client.post(
        "/api/v1/auth/login",
        json={"email": registered["user"]["email"], "password": "BrandNewPassw0rd!"},
    )
    assert new_login.status_code == 200


async def test_confirm_reset_revokes_the_old_refresh_token(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    registered = await register(client)
    old_refresh_token = registered["tokens"]["refresh_token"]
    user_id = uuid.UUID(registered["user"]["id"])
    token = await _issue_reset_token(db_session, user_id)

    await client.post("/api/v1/auth/password-reset/confirm", json=_reset_body(token=token))

    refresh_attempt = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": old_refresh_token}
    )
    assert refresh_attempt.status_code == 401


async def test_confirm_reset_rejects_a_reused_token(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    registered = await register(client)
    user_id = uuid.UUID(registered["user"]["id"])
    token = await _issue_reset_token(db_session, user_id)

    first = await client.post(
        "/api/v1/auth/password-reset/confirm", json=_reset_body(token=token)
    )
    assert first.status_code == 200

    second = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json=_reset_body(token=token, new_password="AnotherPassw0rd!"),
    )
    assert second.status_code == 422
    assert second.json()["error"]["code"] == "validation_error"


async def test_confirm_reset_rejects_an_unknown_token(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/password-reset/confirm", json=_reset_body(token="never-issued")
    )
    assert response.status_code == 422


async def test_confirm_reset_rejects_an_expired_token(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    registered = await register(client)
    user_id = uuid.UUID(registered["user"]["id"])
    raw_token = "expired-http-token"
    record = PasswordResetToken(
        user_id=user_id,
        token_hash=hash_secure_token(raw_token),
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    db_session.add(record)
    await db_session.flush()

    response = await client.post(
        "/api/v1/auth/password-reset/confirm", json=_reset_body(token=raw_token)
    )
    assert response.status_code == 422


async def test_confirm_reset_rejects_a_weak_new_password(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    registered = await register(client)
    user_id = uuid.UUID(registered["user"]["id"])
    token = await _issue_reset_token(db_session, user_id)

    response = await client.post(
        "/api/v1/auth/password-reset/confirm", json=_reset_body(token=token, new_password="short")
    )
    assert response.status_code == 422


async def test_user_a_cannot_use_user_bs_reset_token(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    victim = await register(client)
    attacker = await register(client)
    victim_id = uuid.UUID(victim["user"]["id"])
    token = await _issue_reset_token(db_session, victim_id)

    # The attacker cannot substitute anything here — the token itself, not a supplied
    # user id, is what selects whose password changes. This asserts that using the
    # victim's real token from an unrelated (attacker's) session still only ever
    # resets the victim's own password.
    await client.post("/api/v1/auth/password-reset/confirm", json=_reset_body(token=token))

    attacker_login = await client.post(
        "/api/v1/auth/login",
        json={"email": attacker["user"]["email"], "password": PASSWORD},
    )
    assert attacker_login.status_code == 200  # attacker's own password is untouched

    victim_old_login = await client.post(
        "/api/v1/auth/login",
        json={"email": victim["user"]["email"], "password": PASSWORD},
    )
    assert victim_old_login.status_code == 401  # victim's password did change


async def test_password_reset_token_is_never_returned_in_any_api_response(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    registered = await register(client)
    user_id = uuid.UUID(registered["user"]["id"])
    token = await _issue_reset_token(db_session, user_id)

    response = await client.post(
        "/api/v1/auth/password-reset/confirm", json=_reset_body(token=token)
    )
    assert token not in response.text


async def test_reset_password_request_is_rate_limited(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core import ratelimit

    monkeypatch.setattr(ratelimit.settings, "RATE_LIMIT_ENABLED", True)
    ratelimit.auth_limiter.reset()
    try:
        limit = ratelimit.auth_limiter.limit
        responses = [
            await client.post(
                "/api/v1/auth/password-reset/request", json={"email": "someone@example.com"}
            )
            for _ in range(limit + 1)
        ]
        assert responses[-1].status_code == 429
        assert all(r.status_code == 200 for r in responses[:-1])
    finally:
        ratelimit.auth_limiter.reset()


async def test_password_reset_endpoints_never_log_the_raw_token(
    client: AsyncClient, db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    registered = await register(client)
    user_id = uuid.UUID(registered["user"]["id"])
    token = await _issue_reset_token(db_session, user_id)

    with caplog.at_level("DEBUG"):
        await client.post("/api/v1/auth/password-reset/confirm", json=_reset_body(token=token))

    for record in caplog.records:
        assert token not in record.getMessage()
        assert token not in str(getattr(record, "__dict__", {}))
