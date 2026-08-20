"""Action-log endpoint: Idempotency-Key enforcement, supersede, synchronous metrics."""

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


def key() -> str:
    return f"idem-{uuid.uuid4().hex}"


async def setup_goal_and_action(client: AsyncClient, **action_overrides: object) -> tuple[str, str]:
    goal = (
        await client.post(
            "/api/v1/goals",
            json={
                "title": f"Goal {uuid.uuid4().hex[:8]}",
                "start_date": (TODAY - timedelta(days=10)).isoformat(),
            },
        )
    ).json()

    body: dict[str, object] = {
        "title": f"Action {uuid.uuid4().hex[:8]}",
        "start_date": (TODAY - timedelta(days=10)).isoformat(),
        "weight": "1.00",
    }
    body.update(action_overrides)
    action = (await client.post(f"/api/v1/goals/{goal['id']}/actions", json=body)).json()
    return goal["id"], action["id"]


# --------------------------------------------------------------------------- #
# Idempotency-Key requirement
# --------------------------------------------------------------------------- #


async def test_post_without_idempotency_key_is_rejected(auth_client: AsyncClient) -> None:
    """The header is mandatory — that is the whole guard against double-logging."""
    _, action_id = await setup_goal_and_action(auth_client)
    response = await auth_client.post(
        "/api/v1/action-logs", json={"action_id": action_id, "status": "completed"}
    )
    assert response.status_code == 422
    assert "Idempotency-Key" in response.json()["error"]["message"]


async def test_post_with_blank_idempotency_key_is_rejected(auth_client: AsyncClient) -> None:
    _, action_id = await setup_goal_and_action(auth_client)
    response = await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "completed"},
        headers={"Idempotency-Key": "   "},
    )
    assert response.status_code == 422


async def test_repeating_the_same_key_does_not_write_twice(auth_client: AsyncClient) -> None:
    _, action_id = await setup_goal_and_action(auth_client)
    shared = key()
    body = {"action_id": action_id, "status": "completed"}

    first = await auth_client.post(
        "/api/v1/action-logs", json=body, headers={"Idempotency-Key": shared}
    )
    second = await auth_client.post(
        "/api/v1/action-logs", json=body, headers={"Idempotency-Key": shared}
    )

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["log"]["id"] == second.json()["log"]["id"]

    listing = await auth_client.get(
        f"/api/v1/action-logs?action_id={action_id}&include_superseded=true"
    )
    assert listing.json()["meta"]["total"] == 1


# --------------------------------------------------------------------------- #
# Writing and scoring
# --------------------------------------------------------------------------- #


async def test_completed_log_scores_one_immediately(auth_client: AsyncClient) -> None:
    """Metrics are recomputed in the same transaction, so the score is in the response."""
    _, action_id = await setup_goal_and_action(auth_client)
    response = await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "completed"},
        headers={"Idempotency-Key": key()},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["log"]["completion_ratio"] == "1.0000"
    assert body["daily_score"] == "1.0000"
    assert body["scoring_algorithm_version"] == "v1"
    assert body["superseded_log_id"] is None


async def test_skipped_log_scores_zero(auth_client: AsyncClient) -> None:
    _, action_id = await setup_goal_and_action(auth_client)
    response = await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "skipped"},
        headers={"Idempotency-Key": key()},
    )
    assert response.json()["daily_score"] == "0.0000"


async def test_partial_log_scores_the_fraction(auth_client: AsyncClient) -> None:
    _, action_id = await setup_goal_and_action(auth_client, target_quantity="10.000", unit="km")
    response = await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "partial", "quantity": "2.500"},
        headers={"Idempotency-Key": key()},
    )
    assert response.status_code == 201
    assert response.json()["daily_score"] == "0.2500"


async def test_partial_requires_quantity(auth_client: AsyncClient) -> None:
    _, action_id = await setup_goal_and_action(auth_client, target_quantity="10.000")
    response = await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "partial"},
        headers={"Idempotency-Key": key()},
    )
    assert response.status_code == 422


async def test_partial_on_binary_action_is_rejected(auth_client: AsyncClient) -> None:
    _, action_id = await setup_goal_and_action(auth_client)
    response = await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "partial", "quantity": "1"},
        headers={"Idempotency-Key": key()},
    )
    assert response.status_code == 422


async def test_note_is_persisted(auth_client: AsyncClient) -> None:
    _, action_id = await setup_goal_and_action(auth_client)
    response = await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "completed", "note": "Felt good"},
        headers={"Idempotency-Key": key()},
    )
    assert response.json()["log"]["note"] == "Felt good"


# --------------------------------------------------------------------------- #
# local_date rules
# --------------------------------------------------------------------------- #


async def test_local_date_defaults_to_server_computed_today(auth_client: AsyncClient) -> None:
    _, action_id = await setup_goal_and_action(auth_client)
    response = await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "completed"},
        headers={"Idempotency-Key": key()},
    )
    assert response.json()["log"]["local_date"] == TODAY.isoformat()


async def test_backfilling_an_earlier_day_is_allowed(auth_client: AsyncClient) -> None:
    _, action_id = await setup_goal_and_action(auth_client)
    target = TODAY - timedelta(days=3)
    response = await auth_client.post(
        "/api/v1/action-logs",
        json={
            "action_id": action_id,
            "status": "completed",
            "local_date": target.isoformat(),
        },
        headers={"Idempotency-Key": key()},
    )
    assert response.status_code == 201
    assert response.json()["log"]["local_date"] == target.isoformat()


async def test_future_local_date_is_rejected(auth_client: AsyncClient) -> None:
    """A client clock must not be able to place evidence in the future."""
    _, action_id = await setup_goal_and_action(auth_client)
    response = await auth_client.post(
        "/api/v1/action-logs",
        json={
            "action_id": action_id,
            "status": "completed",
            "local_date": (TODAY + timedelta(days=1)).isoformat(),
        },
        headers={"Idempotency-Key": key()},
    )
    assert response.status_code == 422
    assert "future" in response.json()["error"]["message"]


async def test_local_date_far_in_the_past_is_rejected(auth_client: AsyncClient) -> None:
    _, action_id = await setup_goal_and_action(auth_client)
    response = await auth_client.post(
        "/api/v1/action-logs",
        json={
            "action_id": action_id,
            "status": "completed",
            "local_date": (TODAY - timedelta(days=400)).isoformat(),
        },
        headers={"Idempotency-Key": key()},
    )
    assert response.status_code == 422


# --------------------------------------------------------------------------- #
# Supersede over HTTP
# --------------------------------------------------------------------------- #


async def test_second_log_supersedes_the_first(auth_client: AsyncClient) -> None:
    _, action_id = await setup_goal_and_action(auth_client)

    first = await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "skipped"},
        headers={"Idempotency-Key": key()},
    )
    second = await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "completed"},
        headers={"Idempotency-Key": key()},
    )

    assert second.status_code == 201
    assert second.json()["superseded_log_id"] == first.json()["log"]["id"]
    assert second.json()["daily_score"] == "1.0000"


async def test_default_listing_shows_only_live_logs(auth_client: AsyncClient) -> None:
    _, action_id = await setup_goal_and_action(auth_client)
    await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "skipped"},
        headers={"Idempotency-Key": key()},
    )
    second = await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "completed"},
        headers={"Idempotency-Key": key()},
    )

    live = await auth_client.get(f"/api/v1/action-logs?action_id={action_id}")
    assert live.json()["meta"]["total"] == 1
    assert live.json()["items"][0]["id"] == second.json()["log"]["id"]


async def test_full_history_available_with_include_superseded(auth_client: AsyncClient) -> None:
    """The correction trail must remain inspectable — that is the point of append-only."""
    _, action_id = await setup_goal_and_action(auth_client)
    for status in ("skipped", "completed", "skipped"):
        await auth_client.post(
            "/api/v1/action-logs",
            json={"action_id": action_id, "status": status},
            headers={"Idempotency-Key": key()},
        )

    history = await auth_client.get(
        f"/api/v1/action-logs?action_id={action_id}&include_superseded=true"
    )
    assert history.json()["meta"]["total"] == 3
    superseded = [item for item in history.json()["items"] if item["superseded_by_id"]]
    assert len(superseded) == 2


# --------------------------------------------------------------------------- #
# Validation & listing
# --------------------------------------------------------------------------- #


async def test_logging_unknown_action_returns_404(auth_client: AsyncClient) -> None:
    response = await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": str(uuid.uuid4()), "status": "completed"},
        headers={"Idempotency-Key": key()},
    )
    assert response.status_code == 404


async def test_logging_a_deleted_action_is_rejected(auth_client: AsyncClient) -> None:
    _, action_id = await setup_goal_and_action(auth_client)
    await auth_client.delete(f"/api/v1/actions/{action_id}")

    response = await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "completed"},
        headers={"Idempotency-Key": key()},
    )
    assert response.status_code == 422
    assert "deleted" in response.json()["error"]["message"]


async def test_list_logs_filtered_by_date_range(auth_client: AsyncClient) -> None:
    _, action_id = await setup_goal_and_action(auth_client)
    for offset in range(4):
        await auth_client.post(
            "/api/v1/action-logs",
            json={
                "action_id": action_id,
                "status": "completed",
                "local_date": (TODAY - timedelta(days=offset)).isoformat(),
            },
            headers={"Idempotency-Key": key()},
        )

    start = (TODAY - timedelta(days=1)).isoformat()
    response = await auth_client.get(
        f"/api/v1/action-logs?start_date={start}&end_date={TODAY.isoformat()}"
    )
    assert response.json()["meta"]["total"] == 2


async def test_list_logs_rejects_inverted_range(auth_client: AsyncClient) -> None:
    response = await auth_client.get(
        f"/api/v1/action-logs?start_date={TODAY.isoformat()}"
        f"&end_date={(TODAY - timedelta(days=5)).isoformat()}"
    )
    assert response.status_code == 422


async def test_get_single_log(auth_client: AsyncClient) -> None:
    _, action_id = await setup_goal_and_action(auth_client)
    created = await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "completed"},
        headers={"Idempotency-Key": key()},
    )
    log_id = created.json()["log"]["id"]

    response = await auth_client.get(f"/api/v1/action-logs/{log_id}")
    assert response.status_code == 200
    assert response.json()["id"] == log_id


# --------------------------------------------------------------------------- #
# Metrics wiring
# --------------------------------------------------------------------------- #


async def test_daily_metrics_reflect_the_log(auth_client: AsyncClient) -> None:
    goal_id, action_id = await setup_goal_and_action(auth_client)
    await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "completed"},
        headers={"Idempotency-Key": key()},
    )

    response = await auth_client.get(
        f"/api/v1/goals/{goal_id}/metrics/daily"
        f"?start_date={TODAY.isoformat()}&end_date={TODAY.isoformat()}"
    )
    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == 1
    assert rows[0]["score"] == "1.0000"
    assert rows[0]["eligible_action_count"] == 1
    assert rows[0]["scoring_algorithm_version"] == "v1"


async def test_weekly_metrics_are_written_too(auth_client: AsyncClient) -> None:
    goal_id, action_id = await setup_goal_and_action(auth_client)
    await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "completed"},
        headers={"Idempotency-Key": key()},
    )

    response = await auth_client.get(f"/api/v1/goals/{goal_id}/metrics/weekly")
    assert response.status_code == 200
    assert len(response.json()) >= 1


async def test_no_metric_row_for_a_day_with_no_eligible_actions(
    auth_client: AsyncClient,
) -> None:
    """Zero eligible actions means NULL, which is represented as *no row*."""
    goal = (
        await auth_client.post(
            "/api/v1/goals",
            json={"title": f"Empty {uuid.uuid4().hex[:8]}", "start_date": TODAY.isoformat()},
        )
    ).json()

    response = await auth_client.get(f"/api/v1/goals/{goal['id']}/metrics/daily")
    assert response.status_code == 200
    assert response.json() == []


async def test_metrics_summary_includes_the_goal(auth_client: AsyncClient) -> None:
    goal_id, action_id = await setup_goal_and_action(auth_client)
    await auth_client.post(
        "/api/v1/action-logs",
        json={"action_id": action_id, "status": "completed"},
        headers={"Idempotency-Key": key()},
    )

    response = await auth_client.get("/api/v1/metrics/summary")
    assert response.status_code == 200
    body = response.json()
    entry = next(item for item in body["goals"] if item["goal_id"] == goal_id)
    assert entry["days_with_data"] >= 1
    assert entry["perfect_days"] >= 1
    assert body["scoring_algorithm_version"] == "v1"
