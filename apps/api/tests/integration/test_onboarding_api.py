"""Onboarding over HTTP: the full guided flow, resumability, and duplicate-submission
safety, exercised through the real router/service/repository stack.
"""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.integration


def about_you_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {"life_stage": "professional"}
    body.update(overrides)
    return body


def focus_areas_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {"focus_areas": ["health_fitness", "career_growth"]}
    body.update(overrides)
    return body


def challenges_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {"challenges": ["procrastination", "distraction"]}
    body.update(overrides)
    return body


def future_you_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "future_you_statement": "A disciplined professional with strong AI skills.",
        "pride_statement": "I stayed consistent even on hard weeks.",
    }
    body.update(overrides)
    return body


def goal_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "title": f"Become better at AI {uuid.uuid4().hex[:8]}",
        "description": "Level up my AI skills this year.",
        "duration_band": "medium_term",
    }
    body.update(overrides)
    return body


def action_item(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {"title": f"Learn AI for 1 hour {uuid.uuid4().hex[:6]}"}
    body.update(overrides)
    return body


def actions_body(count: int = 3) -> dict[str, object]:
    return {"actions": [action_item() for _ in range(count)]}


async def advance_to_goal_stage(client: AsyncClient) -> None:
    """Walk a fresh profile through Stages 1-4 so the goal stage is reachable."""
    await client.post("/api/v1/onboarding/start")
    await client.patch("/api/v1/onboarding/about-you", json=about_you_body())
    await client.patch("/api/v1/onboarding/focus-areas", json=focus_areas_body())
    await client.patch("/api/v1/onboarding/challenges", json=challenges_body())
    await client.patch("/api/v1/onboarding/future-you", json=future_you_body())


async def advance_to_actions_stage(client: AsyncClient) -> dict:
    await advance_to_goal_stage(client)
    response = await client.post("/api/v1/onboarding/goal", json=goal_body())
    assert response.status_code == 200, response.text
    return response.json()["goal"]


# --------------------------------------------------------------------------- #
# Get / start / resume
# --------------------------------------------------------------------------- #


async def test_get_before_starting_is_404(auth_client: AsyncClient) -> None:
    response = await auth_client.get("/api/v1/onboarding")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_get_requires_authentication(client: AsyncClient) -> None:
    response = await client.get("/api/v1/onboarding")
    assert response.status_code == 401


async def test_start_creates_a_fresh_profile(auth_client: AsyncClient) -> None:
    response = await auth_client.post("/api/v1/onboarding/start")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "not_started"
    assert body["current_stage"] == "about_you"
    assert body["focus_areas"] == []
    assert body["challenges"] == []
    assert body["primary_goal_id"] is None


async def test_start_requires_authentication(client: AsyncClient) -> None:
    response = await client.post("/api/v1/onboarding/start")
    assert response.status_code == 401


async def test_start_is_idempotent_and_get_then_succeeds(auth_client: AsyncClient) -> None:
    first = await auth_client.post("/api/v1/onboarding/start")
    second = await auth_client.post("/api/v1/onboarding/start")
    assert first.json()["id"] == second.json()["id"]

    fetched = await auth_client.get("/api/v1/onboarding")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == first.json()["id"]


# --------------------------------------------------------------------------- #
# Stage 1: About You
# --------------------------------------------------------------------------- #


async def test_about_you_saves_life_stage_and_advances(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/about-you", json=about_you_body(life_stage="student")
    )
    assert response.status_code == 200
    body = response.json()
    assert body["life_stage"] == "student"
    assert body["current_stage"] == "what_matters"
    assert body["status"] == "in_progress"


async def test_about_you_without_starting_first_still_works(auth_client: AsyncClient) -> None:
    """PATCH endpoints get-or-create - a client need not call /start first."""
    response = await auth_client.patch("/api/v1/onboarding/about-you", json=about_you_body())
    assert response.status_code == 200


async def test_about_you_rejects_invalid_life_stage(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/about-you", json={"life_stage": "astronaut"}
    )
    assert response.status_code == 422


async def test_about_you_rejects_unknown_fields(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/about-you", json=about_you_body(user_id=str(uuid.uuid4()))
    )
    assert response.status_code == 422


async def test_about_you_requires_authentication(client: AsyncClient) -> None:
    response = await client.patch("/api/v1/onboarding/about-you", json=about_you_body())
    assert response.status_code == 401


# --------------------------------------------------------------------------- #
# Stage 2 & 3: focus areas / challenges
# --------------------------------------------------------------------------- #


async def test_focus_areas_accepts_up_to_three(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/focus-areas",
        json=focus_areas_body(focus_areas=["health_fitness", "career_growth", "finance"]),
    )
    assert response.status_code == 200
    body = response.json()
    assert sorted(body["focus_areas"]) == sorted(["health_fitness", "career_growth", "finance"])
    assert body["current_stage"] == "challenges"


async def test_focus_areas_rejects_more_than_three(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/focus-areas",
        json=focus_areas_body(
            focus_areas=["health_fitness", "career_growth", "finance", "business"]
        ),
    )
    assert response.status_code == 422
    assert "at most" in response.json()["error"]["message"]


async def test_focus_areas_rejects_empty_selection(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/focus-areas", json=focus_areas_body(focus_areas=[])
    )
    assert response.status_code == 422


async def test_focus_areas_rejects_duplicates(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/focus-areas",
        json=focus_areas_body(focus_areas=["health_fitness", "health_fitness"]),
    )
    assert response.status_code == 422
    assert "Duplicate" in response.json()["error"]["message"]


async def test_focus_areas_rejects_invalid_enum_value(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/focus-areas", json=focus_areas_body(focus_areas=["not_a_real_area"])
    )
    assert response.status_code == 422


async def test_resubmitting_focus_areas_replaces_rather_than_accumulates(
    auth_client: AsyncClient,
) -> None:
    await auth_client.patch(
        "/api/v1/onboarding/focus-areas",
        json=focus_areas_body(focus_areas=["health_fitness", "finance"]),
    )
    response = await auth_client.patch(
        "/api/v1/onboarding/focus-areas", json=focus_areas_body(focus_areas=["business"])
    )
    assert response.status_code == 200
    assert response.json()["focus_areas"] == ["business"]


async def test_challenges_accepts_up_to_three_and_advances(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/challenges",
        json=challenges_body(challenges=["procrastination", "distraction", "no_tracking"]),
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body["challenges"]) == 3
    assert body["current_stage"] == "future_you"


async def test_challenges_rejects_more_than_three(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/challenges",
        json=challenges_body(
            challenges=["procrastination", "distraction", "no_tracking", "unsure"]
        ),
    )
    assert response.status_code == 422


# --------------------------------------------------------------------------- #
# Stage 4: Future YOU
# --------------------------------------------------------------------------- #


async def test_future_you_saves_and_advances(auth_client: AsyncClient) -> None:
    response = await auth_client.patch("/api/v1/onboarding/future-you", json=future_you_body())
    assert response.status_code == 200
    body = response.json()
    assert body["future_you_statement"] == future_you_body()["future_you_statement"]
    assert body["pride_statement"] == future_you_body()["pride_statement"]
    assert body["current_stage"] == "goal"


async def test_future_you_pride_statement_is_optional(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/future-you",
        json={"future_you_statement": "A calmer, more disciplined version of me."},
    )
    assert response.status_code == 200
    assert response.json()["pride_statement"] is None


async def test_future_you_rejects_blank_statement(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/future-you", json=future_you_body(future_you_statement="   ")
    )
    assert response.status_code == 422


async def test_future_you_rejects_statement_over_service_limit(auth_client: AsyncClient) -> None:
    """Within the schema's sanity ceiling (4000) but over the service's real limit
    (2000) - proves the friendly service-level message is what a client actually sees.
    """
    response = await auth_client.patch(
        "/api/v1/onboarding/future-you", json=future_you_body(future_you_statement="x" * 2500)
    )
    assert response.status_code == 422
    assert "2000" in response.json()["error"]["message"]


async def test_future_you_rejects_payload_over_schema_ceiling(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/future-you", json=future_you_body(future_you_statement="x" * 4001)
    )
    assert response.status_code == 422


async def test_future_you_rejects_pride_statement_over_limit(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/future-you", json=future_you_body(pride_statement="x" * 1500)
    )
    assert response.status_code == 422
    assert "1000" in response.json()["error"]["message"]


# --------------------------------------------------------------------------- #
# Stage 5: primary goal
# --------------------------------------------------------------------------- #


async def test_create_onboarding_goal(auth_client: AsyncClient) -> None:
    await advance_to_goal_stage(auth_client)
    payload = goal_body()
    response = await auth_client.post("/api/v1/onboarding/goal", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["created"] is True
    assert body["goal"]["title"] == payload["title"]
    assert body["goal"]["target_date"] is not None  # medium_term gets a default

    state = await auth_client.get("/api/v1/onboarding")
    assert state.json()["primary_goal_id"] == body["goal"]["id"]
    assert state.json()["current_stage"] == "actions"


async def test_long_term_goal_has_no_target_date(auth_client: AsyncClient) -> None:
    await advance_to_goal_stage(auth_client)
    response = await auth_client.post(
        "/api/v1/onboarding/goal", json=goal_body(duration_band="long_term")
    )
    assert response.status_code == 200
    assert response.json()["goal"]["target_date"] is None


async def test_goal_target_date_can_be_overridden(auth_client: AsyncClient) -> None:
    await advance_to_goal_stage(auth_client)
    response = await auth_client.post(
        "/api/v1/onboarding/goal",
        json=goal_body(duration_band="short_term", target_date="2099-01-01"),
    )
    assert response.status_code == 200
    assert response.json()["goal"]["target_date"] == "2099-01-01"


async def test_retrying_goal_creation_does_not_create_a_second_goal(
    auth_client: AsyncClient,
) -> None:
    """The critical duplicate-submission guarantee for the goal stage."""
    await advance_to_goal_stage(auth_client)
    first = await auth_client.post("/api/v1/onboarding/goal", json=goal_body(title="My AI goal"))
    assert first.json()["created"] is True

    retry = await auth_client.post(
        "/api/v1/onboarding/goal", json=goal_body(title="A different title entirely")
    )
    assert retry.status_code == 200
    assert retry.json()["created"] is False
    assert retry.json()["goal"]["id"] == first.json()["goal"]["id"]
    # The retried title must not have overwritten the original goal.
    assert retry.json()["goal"]["title"] == "My AI goal"

    listing = await auth_client.get("/api/v1/goals")
    assert listing.json()["meta"]["total"] == 1


async def test_goal_creation_fails_when_title_collides_with_an_existing_goal(
    auth_client: AsyncClient,
) -> None:
    """A goal-creation failure (409, from the same `GoalService.create_goal` rule
    `POST /goals` enforces) must leave the profile exactly as it was - no goal linked,
    still resumable at the goal stage, nothing inconsistent for a retry to build on.
    """
    existing = await auth_client.post(
        "/api/v1/goals",
        json={
            "title": "Already taken",
            "start_date": "2026-01-01",
        },
    )
    assert existing.status_code == 201

    await advance_to_goal_stage(auth_client)
    response = await auth_client.post(
        "/api/v1/onboarding/goal", json=goal_body(title="Already taken")
    )
    assert response.status_code == 409

    state = await auth_client.get("/api/v1/onboarding")
    assert state.json()["primary_goal_id"] is None
    assert state.json()["current_stage"] == "goal"

    # A corrected retry with a different title must still succeed normally.
    retry = await auth_client.post(
        "/api/v1/onboarding/goal", json=goal_body(title="A title that is actually free")
    )
    assert retry.status_code == 200
    assert retry.json()["created"] is True


async def test_goal_creation_rejects_invalid_duration_band(auth_client: AsyncClient) -> None:
    await advance_to_goal_stage(auth_client)
    response = await auth_client.post(
        "/api/v1/onboarding/goal", json=goal_body(duration_band="forever")
    )
    assert response.status_code == 422


async def test_goal_creation_rejects_blank_title(auth_client: AsyncClient) -> None:
    await advance_to_goal_stage(auth_client)
    response = await auth_client.post("/api/v1/onboarding/goal", json=goal_body(title="   "))
    assert response.status_code == 422


async def test_goal_creation_rejects_unknown_fields(auth_client: AsyncClient) -> None:
    await advance_to_goal_stage(auth_client)
    response = await auth_client.post(
        "/api/v1/onboarding/goal", json=goal_body(user_id=str(uuid.uuid4()))
    )
    assert response.status_code == 422


async def test_goal_creation_requires_authentication(client: AsyncClient) -> None:
    response = await client.post("/api/v1/onboarding/goal", json=goal_body())
    assert response.status_code == 401


# --------------------------------------------------------------------------- #
# Stage 6: actions
# --------------------------------------------------------------------------- #


async def test_create_onboarding_actions(auth_client: AsyncClient) -> None:
    await advance_to_actions_stage(auth_client)
    response = await auth_client.post("/api/v1/onboarding/actions", json=actions_body(5))
    assert response.status_code == 200
    body = response.json()
    assert body["created"] is True
    assert len(body["actions"]) == 5
    assert all(action["cadence"] == "daily" for action in body["actions"])

    state = await auth_client.get("/api/v1/onboarding")
    assert state.json()["current_stage"] == "check_in_intro"
    assert state.json()["status"] == "in_progress"


async def test_actions_below_minimum_are_rejected(auth_client: AsyncClient) -> None:
    await advance_to_actions_stage(auth_client)
    response = await auth_client.post("/api/v1/onboarding/actions", json=actions_body(2))
    assert response.status_code == 422
    assert "at least" in response.json()["error"]["message"]


async def test_actions_above_maximum_are_rejected(auth_client: AsyncClient) -> None:
    await advance_to_actions_stage(auth_client)
    response = await auth_client.post("/api/v1/onboarding/actions", json=actions_body(8))
    assert response.status_code == 422
    assert "at most" in response.json()["error"]["message"]


async def test_actions_require_a_primary_goal_first(auth_client: AsyncClient) -> None:
    await advance_to_goal_stage(auth_client)  # no goal created yet
    response = await auth_client.post("/api/v1/onboarding/actions", json=actions_body(3))
    assert response.status_code == 422


async def test_actions_reject_unit_without_target_quantity(auth_client: AsyncClient) -> None:
    """Existing ActionCreate/ActionService business rules still apply unchanged."""
    await advance_to_actions_stage(auth_client)
    payload = actions_body(3)
    payload["actions"][0]["unit"] = "km"
    response = await auth_client.post("/api/v1/onboarding/actions", json=payload)
    assert response.status_code == 422


async def test_retrying_actions_creation_does_not_create_duplicates(
    auth_client: AsyncClient,
) -> None:
    """The critical duplicate-submission guarantee for the actions stage."""
    goal = await advance_to_actions_stage(auth_client)
    first = await auth_client.post("/api/v1/onboarding/actions", json=actions_body(3))
    assert first.json()["created"] is True

    retry = await auth_client.post("/api/v1/onboarding/actions", json=actions_body(4))
    assert retry.status_code == 200
    assert retry.json()["created"] is False
    assert {a["id"] for a in retry.json()["actions"]} == {a["id"] for a in first.json()["actions"]}

    listing = await auth_client.get(f"/api/v1/goals/{goal['id']}/actions")
    assert listing.json()["meta"]["total"] == 3


async def test_a_failed_batch_leaves_no_partial_actions_behind(auth_client: AsyncClient) -> None:
    """One bad item in the batch must roll back the whole request."""
    goal = await advance_to_actions_stage(auth_client)
    payload = actions_body(3)
    payload["actions"][2]["unit"] = "km"  # unit without target_quantity -> rejected

    response = await auth_client.post("/api/v1/onboarding/actions", json=payload)
    assert response.status_code == 422

    listing = await auth_client.get(f"/api/v1/goals/{goal['id']}/actions")
    assert listing.json()["meta"]["total"] == 0

    state = await auth_client.get("/api/v1/onboarding")
    assert state.json()["current_stage"] == "actions"


# --------------------------------------------------------------------------- #
# Preferences
# --------------------------------------------------------------------------- #


async def test_preferences_are_fully_optional(auth_client: AsyncClient) -> None:
    response = await auth_client.patch("/api/v1/onboarding/preferences", json={})
    assert response.status_code == 200


async def test_preferences_custom_time_requires_the_custom_preference(
    auth_client: AsyncClient,
) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/preferences",
        json={"reflection_time": "evening", "reflection_time_custom": "22:30"},
    )
    assert response.status_code == 422


async def test_preferences_custom_time_is_saved(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/preferences",
        json={"reflection_time": "custom", "reflection_time_custom": "22:30"},
    )
    assert response.status_code == 200
    assert response.json()["reflection_time_custom"] == "22:30"


async def test_preferences_rejects_invalid_motivation_style(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/preferences", json={"motivation_style": "aggressive"}
    )
    assert response.status_code == 422


async def test_preferences_rejects_a_malformed_custom_time(auth_client: AsyncClient) -> None:
    response = await auth_client.patch(
        "/api/v1/onboarding/preferences",
        json={"reflection_time": "custom", "reflection_time_custom": "6pm"},
    )
    assert response.status_code == 422


async def test_preferences_are_settable_without_ever_calling_start(
    auth_client: AsyncClient,
) -> None:
    """`PATCH /preferences` auto-creates the profile like every other write endpoint -
    it must not require `POST /onboarding/start` first, since it is meant to be
    reachable from a settings screen long after (or entirely without) the wizard."""
    response = await auth_client.patch(
        "/api/v1/onboarding/preferences",
        json={"reflection_time": "before_sleep", "motivation_style": "mixed"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["reflection_time_preference"] == "before_sleep"
    assert body["motivation_style"] == "mixed"
    # Untouched by an endpoint that has nothing to do with the required stages.
    assert body["current_stage"] == "about_you"
    assert body["status"] == "not_started"


# --------------------------------------------------------------------------- #
# Completion
# --------------------------------------------------------------------------- #


async def test_complete_requires_a_goal(auth_client: AsyncClient) -> None:
    await advance_to_goal_stage(auth_client)  # no goal yet
    response = await auth_client.post("/api/v1/onboarding/complete")
    assert response.status_code == 422


async def test_complete_requires_actions_to_actually_exist(auth_client: AsyncClient) -> None:
    """The Phase 4 guarantee: a linked goal alone is not enough. Completion must fail
    until the goal has its 3-7 actions, and the profile must not be left completed.
    """
    await advance_to_actions_stage(auth_client)  # goal exists, no actions yet

    response = await auth_client.post("/api/v1/onboarding/complete")
    assert response.status_code == 422
    assert "at least" in response.json()["error"]["message"]

    state = await auth_client.get("/api/v1/onboarding")
    assert state.json()["status"] != "completed"
    assert state.json()["completed_at"] is None


async def test_complete_succeeds_once_actions_exist(auth_client: AsyncClient) -> None:
    await advance_to_actions_stage(auth_client)
    created = await auth_client.post("/api/v1/onboarding/actions", json=actions_body(3))
    assert created.status_code == 200

    response = await auth_client.post("/api/v1/onboarding/complete")
    assert response.status_code == 200
    assert response.json()["status"] == "completed"


async def test_full_happy_path_reaches_completion(auth_client: AsyncClient) -> None:
    await advance_to_actions_stage(auth_client)
    await auth_client.post("/api/v1/onboarding/actions", json=actions_body(3))

    response = await auth_client.post("/api/v1/onboarding/complete")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["current_stage"] == "complete"
    assert body["completed_at"] is not None


async def test_completing_twice_is_idempotent(auth_client: AsyncClient) -> None:
    await advance_to_actions_stage(auth_client)
    await auth_client.post("/api/v1/onboarding/actions", json=actions_body(3))
    await auth_client.post("/api/v1/onboarding/complete")

    second = await auth_client.post("/api/v1/onboarding/complete")
    assert second.status_code == 200
    assert second.json()["status"] == "completed"


async def test_complete_requires_authentication(client: AsyncClient) -> None:
    response = await client.post("/api/v1/onboarding/complete")
    assert response.status_code == 401


# --------------------------------------------------------------------------- #
# Cross-user ownership
# --------------------------------------------------------------------------- #


async def test_two_users_have_independent_onboarding_state(
    auth_client: AsyncClient,
    client_for,
    user,
    other_user,  # noqa: ANN001
) -> None:
    await auth_client.patch(
        "/api/v1/onboarding/about-you", json=about_you_body(life_stage="entrepreneur")
    )

    other_client = client_for(other_user)
    response = await other_client.get("/api/v1/onboarding")
    assert response.status_code == 404  # the other user has not started their own yet


async def test_a_users_goal_stage_never_reads_another_users_profile(
    auth_client: AsyncClient,
    client_for,
    other_user,  # noqa: ANN001
) -> None:
    """Onboarding has no path id to substitute - `CurrentUser` alone resolves the
    profile - but this proves two independent flows never cross-contaminate.
    """
    goal = await advance_to_actions_stage(auth_client)

    other_client = client_for(other_user)
    await advance_to_actions_stage(other_client)
    other_goal_resp = await other_client.post(
        "/api/v1/onboarding/goal", json=goal_body(title="Someone else's goal")
    )
    assert other_goal_resp.json()["goal"]["id"] != goal["id"]

    listing = await other_client.get("/api/v1/goals")
    ids = [item["id"] for item in listing.json()["items"]]
    assert goal["id"] not in ids


async def test_completion_state_is_isolated_per_user(
    auth_client: AsyncClient,
    client_for,
    other_user,  # noqa: ANN001
) -> None:
    """One user finishing onboarding must never affect another's `status`.

    `client_for` swaps the app's shared `get_current_user` override, so `mine` is read
    *before* switching to `other_client` - reading it afterward would silently read the
    other user's data back through the same `auth_client` object.
    """
    await advance_to_actions_stage(auth_client)
    await auth_client.post("/api/v1/onboarding/actions", json=actions_body(3))
    await auth_client.post("/api/v1/onboarding/complete")
    mine = await auth_client.get("/api/v1/onboarding")

    other_client = client_for(other_user)
    await other_client.post("/api/v1/onboarding/start")
    theirs = await other_client.get("/api/v1/onboarding")

    assert mine.json()["status"] == "completed"
    assert theirs.json()["status"] == "not_started"


# --------------------------------------------------------------------------- #
# Refresh / resume with real persisted data
# --------------------------------------------------------------------------- #


async def test_refreshing_mid_flow_resumes_with_everything_already_entered(
    auth_client: AsyncClient,
) -> None:
    """Simulates a browser refresh: nothing here trusts client-side memory - every
    value asserted below is re-read from the server after the fact, exactly like a
    freshly loaded page would.
    """
    await auth_client.post("/api/v1/onboarding/start")
    await auth_client.patch(
        "/api/v1/onboarding/about-you", json=about_you_body(life_stage="student")
    )
    await auth_client.patch(
        "/api/v1/onboarding/focus-areas",
        json=focus_areas_body(focus_areas=["education", "discipline_time_management"]),
    )
    await auth_client.patch(
        "/api/v1/onboarding/challenges", json=challenges_body(challenges=["procrastination"])
    )
    await auth_client.patch("/api/v1/onboarding/future-you", json=future_you_body())
    goal_response = await auth_client.post(
        "/api/v1/onboarding/goal", json=goal_body(title="Clear my competitive exam")
    )
    assert goal_response.status_code == 200

    # "Refresh": a brand new GET, as a reloaded page would issue.
    resumed = await auth_client.get("/api/v1/onboarding")
    assert resumed.status_code == 200
    body = resumed.json()

    assert body["life_stage"] == "student"
    assert sorted(body["focus_areas"]) == sorted(["education", "discipline_time_management"])
    assert body["challenges"] == ["procrastination"]
    assert body["future_you_statement"] == future_you_body()["future_you_statement"]
    assert body["primary_goal_id"] == goal_response.json()["goal"]["id"]
    assert body["current_stage"] == "actions"

    # And the flow continues normally from exactly this point.
    actions_response = await auth_client.post("/api/v1/onboarding/actions", json=actions_body(3))
    assert actions_response.status_code == 200
    assert actions_response.json()["created"] is True
