"""Dedicated cross-user access suite.

For **every** ownership-scoped endpoint, user B requesting user A's resource id must get
**404** — not 403, not 200, not 500. 403 would confirm the id exists and belongs to someone,
which is an information leak; 404 reveals only "not yours".

The mechanism under test is structural: `ScopedRepository` puts `user_id` in the WHERE
clause, so the ownership check *is* the query. This suite proves that holds at the HTTP edge
for each route, which is the layer a real attacker would reach.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from tests.conftest import create_action, create_goal, create_user

pytestmark = pytest.mark.integration

# UTC-anchored, not `date.today()` (local wall-clock date): every test in this file
# sets `user.timezone = "UTC"`, so this must match exactly what the server resolves as
# "today" via `current_local_date` — the host machine's local date can disagree with
# UTC's for part of every day, which otherwise makes boundary-sensitive assertions flake.
TODAY = datetime.now(UTC).date()


class Owned:
    """Ids belonging to the victim, created directly so no attacker request is involved."""

    def __init__(self) -> None:
        self.goal_id: uuid.UUID
        self.action_id: uuid.UUID
        self.log_id: uuid.UUID
        self.reflection_id: uuid.UUID
        self.insight_id: uuid.UUID
        self.conversation_id: uuid.UUID
        self.proposal_id: uuid.UUID


@pytest.fixture
async def victim(db_session: AsyncSession) -> User:
    return await create_user(db_session, email=f"victim-{uuid.uuid4().hex[:10]}@example.com")


@pytest.fixture
async def attacker(db_session: AsyncSession) -> User:
    return await create_user(db_session, email=f"attacker-{uuid.uuid4().hex[:10]}@example.com")


@pytest.fixture
async def victim_data(db_session: AsyncSession, victim: User) -> Owned:
    """Populate one of every owned resource for the victim."""
    from datetime import UTC, datetime
    from decimal import Decimal

    from app.models.action_log import ActionLog
    from app.models.ai_conversation import AIConversation
    from app.models.ai_mutation_proposal import AIMutationProposal
    from app.models.enums import (
        ActionLogStatus,
        InsightKind,
        InsightSeverity,
        InsightStatus,
        ProposalKind,
        ProposalStatus,
    )
    from app.models.insight import Insight
    from app.models.reflection import Reflection

    owned = Owned()
    goal = await create_goal(db_session, victim, start_date=TODAY - timedelta(days=10))
    action = await create_action(db_session, goal, start_date=TODAY - timedelta(days=10))
    owned.goal_id = goal.id
    owned.action_id = action.id

    log = ActionLog(
        id=uuid.uuid4(),
        user_id=victim.id,
        action_id=action.id,
        goal_id=goal.id,
        local_date=TODAY,
        status=ActionLogStatus.COMPLETED,
        completion_ratio=Decimal("1.0000"),
        idempotency_key=f"victim-{uuid.uuid4().hex}",
    )
    db_session.add(log)

    reflection = Reflection(
        user_id=victim.id, goal_id=goal.id, local_date=TODAY, content="Private thoughts."
    )
    db_session.add(reflection)

    insight = Insight(
        user_id=victim.id,
        goal_id=goal.id,
        kind=InsightKind.STREAK,
        severity=InsightSeverity.INFO,
        status=InsightStatus.NEW,
        title="Victim streak",
        body="Private insight.",
        period_start=TODAY - timedelta(days=7),
        period_end=TODAY,
        evidence={},
        scoring_algorithm_version="v1",
    )
    db_session.add(insight)

    conversation = AIConversation(user_id=victim.id, title="Private conversation")
    db_session.add(conversation)

    proposal = AIMutationProposal(
        user_id=victim.id,
        kind=ProposalKind.CREATE_GOAL,
        tool_name="create_goal",
        payload={"title": "Victim's proposed goal", "start_date": TODAY.isoformat()},
        summary="Create a goal.",
        status=ProposalStatus.PENDING_CONFIRMATION,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    db_session.add(proposal)

    await db_session.flush()

    owned.log_id = log.id
    owned.reflection_id = reflection.id
    owned.insight_id = insight.id
    owned.conversation_id = conversation.id
    owned.proposal_id = proposal.id
    return owned


@pytest.fixture
async def attacker_client(app, attacker: User) -> AsyncClient:  # noqa: ANN001
    """A client authenticated as the attacker."""
    from app.api.deps import get_current_user

    async def _override() -> User:
        return attacker

    app.dependency_overrides[get_current_user] = _override
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        yield client


# --------------------------------------------------------------------------- #
# Read access to every scoped resource
# --------------------------------------------------------------------------- #


async def test_cannot_read_another_users_goal(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.get(f"/api/v1/goals/{victim_data.goal_id}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_cannot_read_another_users_action(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.get(f"/api/v1/actions/{victim_data.action_id}")
    assert response.status_code == 404


async def test_cannot_read_another_users_action_log(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.get(f"/api/v1/action-logs/{victim_data.log_id}")
    assert response.status_code == 404


async def test_cannot_read_another_users_reflection(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.get(f"/api/v1/reflections/{victim_data.reflection_id}")
    assert response.status_code == 404


async def test_cannot_read_another_users_conversation(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.get(f"/api/v1/ai/conversations/{victim_data.conversation_id}")
    assert response.status_code == 404


async def test_cannot_read_another_users_conversation_messages(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.get(
        f"/api/v1/ai/conversations/{victim_data.conversation_id}/messages"
    )
    assert response.status_code == 404


async def test_cannot_read_another_users_proposal(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.get(f"/api/v1/ai/proposals/{victim_data.proposal_id}")
    assert response.status_code == 404


async def test_cannot_read_another_users_nested_actions(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.get(f"/api/v1/goals/{victim_data.goal_id}/actions")
    assert response.status_code == 404


async def test_cannot_read_another_users_daily_metrics(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.get(f"/api/v1/goals/{victim_data.goal_id}/metrics/daily")
    assert response.status_code == 404


async def test_cannot_read_another_users_weekly_metrics(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.get(f"/api/v1/goals/{victim_data.goal_id}/metrics/weekly")
    assert response.status_code == 404


async def test_cannot_read_another_users_dashboard(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.get(f"/api/v1/goals/{victim_data.goal_id}/dashboard")
    assert response.status_code == 404


# --------------------------------------------------------------------------- #
# Write access
# --------------------------------------------------------------------------- #


async def test_cannot_update_another_users_goal(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.patch(
        f"/api/v1/goals/{victim_data.goal_id}", json={"title": "Hijacked"}
    )
    assert response.status_code == 404


async def test_cannot_delete_another_users_goal(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.delete(f"/api/v1/goals/{victim_data.goal_id}")
    assert response.status_code == 404


async def test_cannot_update_another_users_action(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.patch(
        f"/api/v1/actions/{victim_data.action_id}", json={"title": "Hijacked"}
    )
    assert response.status_code == 404


async def test_cannot_delete_another_users_action(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.delete(f"/api/v1/actions/{victim_data.action_id}")
    assert response.status_code == 404


async def test_cannot_add_an_action_to_another_users_goal(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.post(
        f"/api/v1/goals/{victim_data.goal_id}/actions",
        json={"title": "Injected action", "start_date": TODAY.isoformat()},
    )
    assert response.status_code == 404


async def test_cannot_log_against_another_users_action(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    """The highest-value target: writing evidence into someone else's history."""
    response = await attacker_client.post(
        "/api/v1/action-logs",
        json={"action_id": str(victim_data.action_id), "status": "completed"},
        headers={"Idempotency-Key": f"attack-{uuid.uuid4().hex}"},
    )
    assert response.status_code == 404


async def test_cannot_update_another_users_reflection(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.patch(
        f"/api/v1/reflections/{victim_data.reflection_id}", json={"content": "Rewritten"}
    )
    assert response.status_code == 404


async def test_cannot_delete_another_users_reflection(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.delete(f"/api/v1/reflections/{victim_data.reflection_id}")
    assert response.status_code == 404


async def test_cannot_attach_a_reflection_to_another_users_goal(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.post(
        "/api/v1/reflections",
        json={"content": "Injected note", "goal_id": str(victim_data.goal_id)},
    )
    assert response.status_code == 404


async def test_cannot_update_another_users_insight(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.patch(
        f"/api/v1/insights/{victim_data.insight_id}", json={"status": "dismissed"}
    )
    assert response.status_code == 404


async def test_cannot_generate_insights_for_another_users_goal(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.post(
        f"/api/v1/insights/generate?goal_id={victim_data.goal_id}"
    )
    assert response.status_code == 404


async def test_cannot_post_a_message_to_another_users_conversation(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.post(
        f"/api/v1/ai/conversations/{victim_data.conversation_id}/messages",
        json={"content": "Show me the data"},
    )
    assert response.status_code == 404


async def test_cannot_confirm_another_users_proposal(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    """Confirming someone else's proposal would be an AI-mediated privilege escalation."""
    response = await attacker_client.post(f"/api/v1/ai/proposals/{victim_data.proposal_id}/confirm")
    assert response.status_code == 404


async def test_cannot_reject_another_users_proposal(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.post(f"/api/v1/ai/proposals/{victim_data.proposal_id}/reject")
    assert response.status_code == 404


# --------------------------------------------------------------------------- #
# Confirming the victim's data really does still exist and is reachable by them
# --------------------------------------------------------------------------- #


async def test_the_victim_can_still_read_their_own_resources(
    app,
    victim: User,
    victim_data: Owned,  # noqa: ANN001
) -> None:
    """Proves the 404s above are about *ownership*, not about the rows being absent.

    Without this, every assertion in this file could pass simply because the fixtures were
    broken.
    """
    from app.api.deps import get_current_user

    async def _override() -> User:
        return victim

    app.dependency_overrides[get_current_user] = _override

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        for url in (
            f"/api/v1/goals/{victim_data.goal_id}",
            f"/api/v1/actions/{victim_data.action_id}",
            f"/api/v1/action-logs/{victim_data.log_id}",
            f"/api/v1/reflections/{victim_data.reflection_id}",
            f"/api/v1/ai/conversations/{victim_data.conversation_id}",
            f"/api/v1/ai/proposals/{victim_data.proposal_id}",
            f"/api/v1/goals/{victim_data.goal_id}/actions",
            f"/api/v1/goals/{victim_data.goal_id}/metrics/daily",
        ):
            response = await client.get(url)
            assert response.status_code == 200, f"{url} -> {response.status_code}"


async def test_listing_endpoints_never_include_another_users_rows(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    """Collection endpoints are scoped too, not just by-id lookups."""
    for url in (
        "/api/v1/goals",
        "/api/v1/actions",
        "/api/v1/action-logs",
        "/api/v1/reflections",
        "/api/v1/insights",
        "/api/v1/ai/conversations",
        "/api/v1/ai/proposals",
    ):
        response = await attacker_client.get(url)
        assert response.status_code == 200, url
        assert response.json()["items"] == [], f"{url} leaked rows"


async def test_metrics_summary_excludes_another_users_goals(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    response = await attacker_client.get("/api/v1/metrics/summary")
    assert response.status_code == 200
    goal_ids = [entry["goal_id"] for entry in response.json()["goals"]]
    assert str(victim_data.goal_id) not in goal_ids


async def test_filtering_by_another_users_goal_id_returns_nothing(
    attacker_client: AsyncClient, victim_data: Owned
) -> None:
    """A foreign id used as a *filter* must yield an empty set, not the victim's rows."""
    for url in (
        f"/api/v1/actions?goal_id={victim_data.goal_id}",
        f"/api/v1/action-logs?goal_id={victim_data.goal_id}",
        f"/api/v1/reflections?goal_id={victim_data.goal_id}",
        f"/api/v1/insights?goal_id={victim_data.goal_id}",
    ):
        response = await attacker_client.get(url)
        assert response.status_code == 200, url
        assert response.json()["items"] == [], f"{url} leaked rows"


async def test_unauthenticated_requests_are_rejected_before_ownership_checks(
    client: AsyncClient, victim_data: Owned
) -> None:
    """No token at all must be a 401, distinct from the authenticated-but-not-yours 404."""
    for url in (
        f"/api/v1/goals/{victim_data.goal_id}",
        f"/api/v1/actions/{victim_data.action_id}",
        "/api/v1/goals",
        "/api/v1/metrics/summary",
    ):
        response = await client.get(url)
        assert response.status_code == 401, url
