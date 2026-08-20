"""Goal and action CRUD over HTTP."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.integration

# UTC-anchored, not `date.today()` (local wall-clock date): every test in this file
# sets `user.timezone = "UTC"`, so this must match exactly what the server resolves as
# "today" via `current_local_date` — the host machine's local date can disagree with
# UTC's for part of every day, which otherwise makes boundary-sensitive assertions flake.
TODAY = datetime.now(UTC).date()


def goal_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "title": f"Goal {uuid.uuid4().hex[:8]}",
        "description": "Something worth doing",
        "start_date": (TODAY - timedelta(days=7)).isoformat(),
    }
    body.update(overrides)
    return body


async def make_goal(client: AsyncClient, **overrides: object) -> dict:
    response = await client.post("/api/v1/goals", json=goal_body(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


def action_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "title": f"Action {uuid.uuid4().hex[:8]}",
        "start_date": (TODAY - timedelta(days=7)).isoformat(),
        "weight": "1.00",
    }
    body.update(overrides)
    return body


# --------------------------------------------------------------------------- #
# Create
# --------------------------------------------------------------------------- #


async def test_create_goal(auth_client: AsyncClient) -> None:
    created = await make_goal(auth_client, title="Run regularly")
    assert created["title"] == "Run regularly"
    assert created["status"] == "active"
    assert created["id"]


async def test_create_goal_requires_authentication(client: AsyncClient) -> None:
    response = await client.post("/api/v1/goals", json=goal_body())
    assert response.status_code == 401


async def test_create_goal_rejects_duplicate_title(auth_client: AsyncClient) -> None:
    await make_goal(auth_client, title="Unique Thing")
    response = await auth_client.post("/api/v1/goals", json=goal_body(title="Unique Thing"))
    assert response.status_code == 409


async def test_duplicate_title_check_is_case_insensitive(auth_client: AsyncClient) -> None:
    await make_goal(auth_client, title="Read More")
    response = await auth_client.post("/api/v1/goals", json=goal_body(title="read more"))
    assert response.status_code == 409


async def test_create_goal_rejects_target_before_start(auth_client: AsyncClient) -> None:
    response = await auth_client.post(
        "/api/v1/goals",
        json=goal_body(
            start_date=TODAY.isoformat(), target_date=(TODAY - timedelta(days=1)).isoformat()
        ),
    )
    assert response.status_code == 422


async def test_create_goal_rejects_blank_title(auth_client: AsyncClient) -> None:
    response = await auth_client.post("/api/v1/goals", json=goal_body(title="   "))
    assert response.status_code == 422


async def test_create_goal_rejects_unknown_fields(auth_client: AsyncClient) -> None:
    response = await auth_client.post("/api/v1/goals", json=goal_body(user_id=str(uuid.uuid4())))
    assert response.status_code == 422


# --------------------------------------------------------------------------- #
# Read / list
# --------------------------------------------------------------------------- #


async def test_get_goal(auth_client: AsyncClient) -> None:
    created = await make_goal(auth_client)
    response = await auth_client.get(f"/api/v1/goals/{created['id']}")
    assert response.status_code == 200
    assert response.json()["id"] == created["id"]


async def test_get_nonexistent_goal_returns_404(auth_client: AsyncClient) -> None:
    response = await auth_client.get(f"/api/v1/goals/{uuid.uuid4()}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_get_goal_with_malformed_uuid_returns_422(auth_client: AsyncClient) -> None:
    response = await auth_client.get("/api/v1/goals/not-a-uuid")
    assert response.status_code == 422


async def test_list_goals_uses_pagination_envelope(auth_client: AsyncClient) -> None:
    for index in range(3):
        await make_goal(auth_client, title=f"Goal number {index}")

    response = await auth_client.get("/api/v1/goals")
    assert response.status_code == 200
    body = response.json()
    assert body["meta"]["total"] == 3
    assert len(body["items"]) == 3
    assert body["meta"]["has_more"] is False


async def test_list_goals_respects_limit_and_offset(auth_client: AsyncClient) -> None:
    for index in range(5):
        await make_goal(auth_client, title=f"Paged goal {index}")

    first = await auth_client.get("/api/v1/goals?limit=2&offset=0")
    assert len(first.json()["items"]) == 2
    assert first.json()["meta"]["has_more"] is True

    last = await auth_client.get("/api/v1/goals?limit=2&offset=4")
    assert len(last.json()["items"]) == 1
    assert last.json()["meta"]["has_more"] is False


async def test_list_goals_filters_by_status(auth_client: AsyncClient) -> None:
    active = await make_goal(auth_client, title="Still going")
    paused = await make_goal(auth_client, title="On hold")
    await auth_client.patch(f"/api/v1/goals/{paused['id']}", json={"status": "paused"})

    response = await auth_client.get("/api/v1/goals?status=active")
    ids = [item["id"] for item in response.json()["items"]]
    assert active["id"] in ids
    assert paused["id"] not in ids


async def test_list_goals_reports_action_counts(auth_client: AsyncClient) -> None:
    goal = await make_goal(auth_client)
    for _ in range(2):
        await auth_client.post(f"/api/v1/goals/{goal['id']}/actions", json=action_body())

    response = await auth_client.get("/api/v1/goals")
    item = next(entry for entry in response.json()["items"] if entry["id"] == goal["id"])
    assert item["action_count"] == 2


async def test_invalid_limit_is_rejected(auth_client: AsyncClient) -> None:
    assert (await auth_client.get("/api/v1/goals?limit=0")).status_code == 422
    assert (await auth_client.get("/api/v1/goals?limit=9999")).status_code == 422


# --------------------------------------------------------------------------- #
# Update / delete
# --------------------------------------------------------------------------- #


async def test_update_goal_fields(auth_client: AsyncClient) -> None:
    goal = await make_goal(auth_client)
    response = await auth_client.patch(
        f"/api/v1/goals/{goal['id']}",
        json={"title": "Renamed goal", "status": "paused", "description": "Updated"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Renamed goal"
    assert body["status"] == "paused"


async def test_update_goal_cannot_change_start_date(auth_client: AsyncClient) -> None:
    """start_date is immutable: changing it would rewrite historical eligibility."""
    goal = await make_goal(auth_client)
    response = await auth_client.patch(
        f"/api/v1/goals/{goal['id']}", json={"start_date": TODAY.isoformat()}
    )
    assert response.status_code == 422


async def test_update_goal_rejects_target_before_start(auth_client: AsyncClient) -> None:
    goal = await make_goal(auth_client, start_date=TODAY.isoformat())
    response = await auth_client.patch(
        f"/api/v1/goals/{goal['id']}",
        json={"target_date": (TODAY - timedelta(days=5)).isoformat()},
    )
    assert response.status_code == 422


async def test_update_goal_rejects_title_colliding_with_another_goal(
    auth_client: AsyncClient,
) -> None:
    first = await make_goal(auth_client, title="First title")
    second = await make_goal(auth_client, title="Second title")
    response = await auth_client.patch(
        f"/api/v1/goals/{second['id']}", json={"title": "First title"}
    )
    assert response.status_code == 409
    assert first["id"] != second["id"]


async def test_delete_goal_soft_deletes_and_hides_it(auth_client: AsyncClient) -> None:
    goal = await make_goal(auth_client)
    assert (await auth_client.delete(f"/api/v1/goals/{goal['id']}")).status_code == 204
    assert (await auth_client.get(f"/api/v1/goals/{goal['id']}")).status_code == 404

    listing = await auth_client.get("/api/v1/goals")
    assert goal["id"] not in [item["id"] for item in listing.json()["items"]]


async def test_delete_goal_cascades_to_its_actions(auth_client: AsyncClient) -> None:
    goal = await make_goal(auth_client)
    action = (
        await auth_client.post(f"/api/v1/goals/{goal['id']}/actions", json=action_body())
    ).json()

    await auth_client.delete(f"/api/v1/goals/{goal['id']}")
    assert (await auth_client.get(f"/api/v1/actions/{action['id']}")).status_code == 404


# --------------------------------------------------------------------------- #
# Nested actions
# --------------------------------------------------------------------------- #


async def test_create_action_under_goal(auth_client: AsyncClient) -> None:
    goal = await make_goal(auth_client)
    response = await auth_client.post(
        f"/api/v1/goals/{goal['id']}/actions", json=action_body(title="Run 5km", weight="2.50")
    )
    assert response.status_code == 201
    body = response.json()
    assert body["goal_id"] == goal["id"]
    assert body["title"] == "Run 5km"
    assert body["weight"] == "2.50"
    assert body["cadence"] == "daily"
    assert body["is_active"] is True


async def test_create_quantified_action(auth_client: AsyncClient) -> None:
    goal = await make_goal(auth_client)
    response = await auth_client.post(
        f"/api/v1/goals/{goal['id']}/actions",
        json=action_body(target_quantity="10.000", unit="km"),
    )
    assert response.status_code == 201
    assert response.json()["unit"] == "km"


async def test_unit_without_target_quantity_is_rejected(auth_client: AsyncClient) -> None:
    """A unit with nothing to measure is meaningless."""
    goal = await make_goal(auth_client)
    response = await auth_client.post(
        f"/api/v1/goals/{goal['id']}/actions", json=action_body(unit="km")
    )
    assert response.status_code == 422


async def test_action_cannot_start_before_its_goal(auth_client: AsyncClient) -> None:
    goal = await make_goal(auth_client, start_date=TODAY.isoformat())
    response = await auth_client.post(
        f"/api/v1/goals/{goal['id']}/actions",
        json=action_body(start_date=(TODAY - timedelta(days=5)).isoformat()),
    )
    assert response.status_code == 422


async def test_action_weight_must_be_positive(auth_client: AsyncClient) -> None:
    goal = await make_goal(auth_client)
    for weight in ("0", "-1"):
        response = await auth_client.post(
            f"/api/v1/goals/{goal['id']}/actions", json=action_body(weight=weight)
        )
        assert response.status_code == 422


async def test_list_actions_for_goal(auth_client: AsyncClient) -> None:
    goal = await make_goal(auth_client)
    for _ in range(3):
        await auth_client.post(f"/api/v1/goals/{goal['id']}/actions", json=action_body())

    response = await auth_client.get(f"/api/v1/goals/{goal['id']}/actions")
    assert response.status_code == 200
    assert response.json()["meta"]["total"] == 3


async def test_flat_action_endpoints(auth_client: AsyncClient) -> None:
    goal = await make_goal(auth_client)
    action = (
        await auth_client.post(f"/api/v1/goals/{goal['id']}/actions", json=action_body())
    ).json()

    fetched = await auth_client.get(f"/api/v1/actions/{action['id']}")
    assert fetched.status_code == 200

    updated = await auth_client.patch(
        f"/api/v1/actions/{action['id']}", json={"title": "Adjusted", "weight": "3.00"}
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Adjusted"
    assert updated.json()["weight"] == "3.00"

    assert (await auth_client.delete(f"/api/v1/actions/{action['id']}")).status_code == 204
    assert (await auth_client.get(f"/api/v1/actions/{action['id']}")).status_code == 404


async def test_action_can_be_paused_and_resumed(auth_client: AsyncClient) -> None:
    goal = await make_goal(auth_client)
    action = (
        await auth_client.post(f"/api/v1/goals/{goal['id']}/actions", json=action_body())
    ).json()

    paused = await auth_client.patch(f"/api/v1/actions/{action['id']}", json={"is_active": False})
    assert paused.json()["is_active"] is False

    resumed = await auth_client.patch(f"/api/v1/actions/{action['id']}", json={"is_active": True})
    assert resumed.json()["is_active"] is True


async def test_action_start_date_is_immutable(auth_client: AsyncClient) -> None:
    goal = await make_goal(auth_client)
    action = (
        await auth_client.post(f"/api/v1/goals/{goal['id']}/actions", json=action_body())
    ).json()

    response = await auth_client.patch(
        f"/api/v1/actions/{action['id']}", json={"start_date": TODAY.isoformat()}
    )
    assert response.status_code == 422


async def test_list_actions_filtered_by_goal(auth_client: AsyncClient) -> None:
    first_goal = await make_goal(auth_client)
    second_goal = await make_goal(auth_client)
    await auth_client.post(f"/api/v1/goals/{first_goal['id']}/actions", json=action_body())
    await auth_client.post(f"/api/v1/goals/{second_goal['id']}/actions", json=action_body())

    response = await auth_client.get(f"/api/v1/actions?goal_id={first_goal['id']}")
    assert response.json()["meta"]["total"] == 1
