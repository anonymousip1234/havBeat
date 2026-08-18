"""Auth endpoints end to end, using real tokens (no dependency overrides)."""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.integration

PASSWORD = "TestPassw0rd!"


def registration_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "email": f"user-{uuid.uuid4().hex[:12]}@example.com",
        "password": PASSWORD,
        "display_name": "Test User",
        "timezone": "Europe/Berlin",
    }
    body.update(overrides)
    return body


async def register(client: AsyncClient, **overrides: object) -> dict:
    response = await client.post("/api/v1/auth/register", json=registration_body(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


# --------------------------------------------------------------------------- #
# Registration
# --------------------------------------------------------------------------- #


async def test_register_returns_user_and_tokens(client: AsyncClient) -> None:
    payload = await register(client)

    assert payload["user"]["email"].endswith("@example.com")
    assert payload["user"]["timezone"] == "Europe/Berlin"
    assert payload["tokens"]["token_type"] == "bearer"
    assert payload["tokens"]["access_token"]
    assert payload["tokens"]["refresh_token"]
    assert payload["tokens"]["expires_in"] > 0
    # The hash must never be serialised.
    assert "password" not in payload["user"]
    assert "password_hash" not in payload["user"]


async def test_register_rejects_duplicate_email(client: AsyncClient) -> None:
    body = registration_body()
    first = await client.post("/api/v1/auth/register", json=body)
    assert first.status_code == 201

    second = await client.post("/api/v1/auth/register", json=body)
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "conflict"


async def test_register_treats_email_case_insensitively(client: AsyncClient) -> None:
    """`A@x.com` and `a@x.com` must not become two accounts."""
    email = f"Mixed-{uuid.uuid4().hex[:8]}@Example.COM"
    first = await client.post("/api/v1/auth/register", json=registration_body(email=email))
    assert first.status_code == 201

    second = await client.post("/api/v1/auth/register", json=registration_body(email=email.lower()))
    assert second.status_code == 409


async def test_register_rejects_invalid_timezone(client: AsyncClient) -> None:
    """local_date correctness depends on this being a real IANA zone."""
    response = await client.post(
        "/api/v1/auth/register", json=registration_body(timezone="Mars/Olympus_Mons")
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_register_rejects_short_password(client: AsyncClient) -> None:
    response = await client.post("/api/v1/auth/register", json=registration_body(password="abc"))
    assert response.status_code == 422


async def test_register_rejects_malformed_email(client: AsyncClient) -> None:
    response = await client.post("/api/v1/auth/register", json=registration_body(email="nope"))
    assert response.status_code == 422


async def test_register_rejects_unknown_fields(client: AsyncClient) -> None:
    """`extra="forbid"` turns a client typo into a clear error, not a silent no-op."""
    response = await client.post("/api/v1/auth/register", json=registration_body(is_admin=True))
    assert response.status_code == 422


# --------------------------------------------------------------------------- #
# Login
# --------------------------------------------------------------------------- #


async def test_login_succeeds_with_correct_credentials(client: AsyncClient) -> None:
    body = registration_body()
    await client.post("/api/v1/auth/register", json=body)

    response = await client.post(
        "/api/v1/auth/login", json={"email": body["email"], "password": PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["tokens"]["access_token"]


async def test_login_is_case_insensitive_on_email(client: AsyncClient) -> None:
    body = registration_body()
    await client.post("/api/v1/auth/register", json=body)

    response = await client.post(
        "/api/v1/auth/login",
        json={"email": str(body["email"]).upper(), "password": PASSWORD},
    )
    assert response.status_code == 200


async def test_login_rejects_wrong_password(client: AsyncClient) -> None:
    body = registration_body()
    await client.post("/api/v1/auth/register", json=body)

    response = await client.post(
        "/api/v1/auth/login", json={"email": body["email"], "password": "WrongPassw0rd!"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


async def test_login_response_is_identical_for_unknown_email_and_wrong_password(
    client: AsyncClient,
) -> None:
    """Account enumeration guard: the two failures must be indistinguishable."""
    body = registration_body()
    await client.post("/api/v1/auth/register", json=body)

    wrong_password = await client.post(
        "/api/v1/auth/login", json={"email": body["email"], "password": "WrongPassw0rd!"}
    )
    unknown_email = await client.post(
        "/api/v1/auth/login",
        json={"email": f"ghost-{uuid.uuid4().hex[:8]}@example.com", "password": PASSWORD},
    )

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json()["error"]["message"] == unknown_email.json()["error"]["message"]


# --------------------------------------------------------------------------- #
# Authenticated access
# --------------------------------------------------------------------------- #


async def test_me_returns_the_authenticated_user(client: AsyncClient) -> None:
    payload = await register(client)
    token = payload["tokens"]["access_token"]

    response = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["id"] == payload["user"]["id"]


async def test_me_requires_a_token(client: AsyncClient) -> None:
    response = await client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert response.headers.get("WWW-Authenticate") == "Bearer"


@pytest.mark.parametrize(
    "header",
    ["Bearer not-a-jwt", "Basic dXNlcjpwYXNz", "Bearer ", "garbage"],
)
async def test_me_rejects_malformed_authorization_headers(client: AsyncClient, header: str) -> None:
    response = await client.get("/api/v1/auth/me", headers={"Authorization": header})
    assert response.status_code == 401


async def test_refresh_token_cannot_be_used_as_an_access_token(client: AsyncClient) -> None:
    payload = await register(client)
    refresh = payload["tokens"]["refresh_token"]

    response = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {refresh}"})
    assert response.status_code == 401


# --------------------------------------------------------------------------- #
# Refresh rotation
# --------------------------------------------------------------------------- #


async def test_refresh_issues_a_new_pair(client: AsyncClient) -> None:
    payload = await register(client)
    original = payload["tokens"]["refresh_token"]

    response = await client.post("/api/v1/auth/refresh", json={"refresh_token": original})
    assert response.status_code == 200
    rotated = response.json()["tokens"]
    assert rotated["refresh_token"] != original
    assert rotated["access_token"]


async def test_refresh_revokes_the_presented_token(client: AsyncClient) -> None:
    """Rotation: the old refresh token must stop working immediately."""
    payload = await register(client)
    original = payload["tokens"]["refresh_token"]

    first = await client.post("/api/v1/auth/refresh", json={"refresh_token": original})
    assert first.status_code == 200

    replay = await client.post("/api/v1/auth/refresh", json={"refresh_token": original})
    assert replay.status_code == 401


async def test_refresh_reuse_revokes_every_session(client: AsyncClient) -> None:
    """Replaying a revoked token is treated as theft: all sessions die."""
    payload = await register(client)
    original = payload["tokens"]["refresh_token"]

    rotated = await client.post("/api/v1/auth/refresh", json={"refresh_token": original})
    new_refresh = rotated.json()["tokens"]["refresh_token"]

    # Replay the already-used token.
    replay = await client.post("/api/v1/auth/refresh", json={"refresh_token": original})
    assert replay.status_code == 401

    # The legitimately rotated token is now revoked too.
    after = await client.post("/api/v1/auth/refresh", json={"refresh_token": new_refresh})
    assert after.status_code == 401


async def test_refresh_rejects_unknown_token(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": "totally-made-up-token"}
    )
    assert response.status_code == 401


# --------------------------------------------------------------------------- #
# Logout
# --------------------------------------------------------------------------- #


async def test_logout_revokes_the_session(client: AsyncClient) -> None:
    payload = await register(client)
    token = payload["tokens"]["access_token"]
    refresh = payload["tokens"]["refresh_token"]

    response = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": refresh},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200

    reuse = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    assert reuse.status_code == 401


async def test_logout_is_idempotent(client: AsyncClient) -> None:
    payload = await register(client)
    token = payload["tokens"]["access_token"]
    refresh = payload["tokens"]["refresh_token"]
    headers = {"Authorization": f"Bearer {token}"}

    first = await client.post(
        "/api/v1/auth/logout", json={"refresh_token": refresh}, headers=headers
    )
    second = await client.post(
        "/api/v1/auth/logout", json={"refresh_token": refresh}, headers=headers
    )
    assert first.status_code == second.status_code == 200


async def test_logout_all_sessions(client: AsyncClient) -> None:
    payload = await register(client)
    body = {"email": payload["user"]["email"], "password": PASSWORD}

    second_session = await client.post("/api/v1/auth/login", json=body)
    second_refresh = second_session.json()["tokens"]["refresh_token"]

    token = payload["tokens"]["access_token"]
    response = await client.post(
        "/api/v1/auth/logout",
        json={"all_sessions": True},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200

    for refresh in (payload["tokens"]["refresh_token"], second_refresh):
        assert (
            await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
        ).status_code == 401


async def test_logout_cannot_revoke_another_users_token(client: AsyncClient) -> None:
    """A token belonging to someone else must be ignored, not revoked."""
    victim = await register(client)
    attacker = await register(client)

    response = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": victim["tokens"]["refresh_token"]},
        headers={"Authorization": f"Bearer {attacker['tokens']['access_token']}"},
    )
    assert response.status_code == 200
    assert "0 session" in response.json()["message"]

    # The victim's session still works.
    still_valid = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": victim["tokens"]["refresh_token"]}
    )
    assert still_valid.status_code == 200


# --------------------------------------------------------------------------- #
# Profile & password
# --------------------------------------------------------------------------- #


async def test_update_profile_changes_display_name_and_timezone(client: AsyncClient) -> None:
    payload = await register(client)
    headers = {"Authorization": f"Bearer {payload['tokens']['access_token']}"}

    response = await client.patch(
        "/api/v1/users/me",
        json={"display_name": "Renamed", "timezone": "Asia/Tokyo"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["display_name"] == "Renamed"
    assert response.json()["timezone"] == "Asia/Tokyo"


async def test_update_profile_rejects_invalid_timezone(client: AsyncClient) -> None:
    payload = await register(client)
    headers = {"Authorization": f"Bearer {payload['tokens']['access_token']}"}

    response = await client.patch(
        "/api/v1/users/me", json={"timezone": "Nowhere/Nothing"}, headers=headers
    )
    assert response.status_code == 422


async def test_change_password_revokes_sessions_and_updates_credentials(
    client: AsyncClient,
) -> None:
    payload = await register(client)
    email = payload["user"]["email"]
    headers = {"Authorization": f"Bearer {payload['tokens']['access_token']}"}
    new_password = "BrandNewPassw0rd!"

    response = await client.post(
        "/api/v1/users/me/change-password",
        json={"current_password": PASSWORD, "new_password": new_password},
        headers=headers,
    )
    assert response.status_code == 200

    # Old refresh token is dead.
    assert (
        await client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": payload["tokens"]["refresh_token"]},
        )
    ).status_code == 401

    # Old password no longer works; new one does.
    assert (
        await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    ).status_code == 401
    assert (
        await client.post("/api/v1/auth/login", json={"email": email, "password": new_password})
    ).status_code == 200


async def test_change_password_requires_the_current_password(client: AsyncClient) -> None:
    payload = await register(client)
    headers = {"Authorization": f"Bearer {payload['tokens']['access_token']}"}

    response = await client.post(
        "/api/v1/users/me/change-password",
        json={"current_password": "NotTheRightOne1", "new_password": "AnotherPassw0rd!"},
        headers=headers,
    )
    assert response.status_code == 401


async def test_change_password_rejects_reusing_the_same_password(client: AsyncClient) -> None:
    payload = await register(client)
    headers = {"Authorization": f"Bearer {payload['tokens']['access_token']}"}

    response = await client.post(
        "/api/v1/users/me/change-password",
        json={"current_password": PASSWORD, "new_password": PASSWORD},
        headers=headers,
    )
    assert response.status_code == 422


# --------------------------------------------------------------------------- #
# Envelope & correlation id
# --------------------------------------------------------------------------- #


async def test_errors_use_the_standard_envelope(client: AsyncClient) -> None:
    response = await client.get("/api/v1/auth/me")
    body = response.json()
    assert set(body) == {"error"}
    assert {"code", "message", "correlation_id"} <= set(body["error"])
    assert body["error"]["correlation_id"]


async def test_correlation_id_is_echoed_back(client: AsyncClient) -> None:
    supplied = "my-trace-id-1234"
    response = await client.get("/health", headers={"X-Request-ID": supplied})
    assert response.headers["X-Request-ID"] == supplied


async def test_correlation_id_is_generated_when_absent(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.headers.get("X-Request-ID")
