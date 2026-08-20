"""The onboarding funnel: eleven product-analytics events, all riding on the existing
`AuditLog`/`AuditService` (see the "Product analytics" section of
`app/services/onboarding_service.py`'s module docstring) - there is no second
event-tracking mechanism to test here, only that these particular rows get written,
written once each, and never carry anything unsafe.

Uses a real database session and the real services directly (`OnboardingService`,
`ActionLogService`), the same way `test_onboarding_service.py` and
`test_action_log_service.py` do, rather than going through HTTP - this file is about
the audit trail those services produce as a side effect, not about the REST contract.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.models.audit_log import AuditLog
from app.models.enums import (
    ActionLogStatus,
    Challenge,
    FocusArea,
    GoalDurationBand,
    LifeStage,
)
from app.models.user import User
from app.schemas.action_log import ActionLogCreate
from app.schemas.onboarding import OnboardingActionItem, OnboardingGoalCreate
from app.services.action_log_service import ActionLogService
from app.services.onboarding_service import OnboardingService
from tests.conftest import create_action, create_goal, create_user

pytestmark = pytest.mark.integration

#: The full funnel vocabulary this phase is responsible for, in emission order for a
#: single clean walkthrough. Mirrors the mapping table in `onboarding_service.py`.
FUNNEL_EVENTS = [
    "onboarding.started",
    "onboarding.about_you_completed",
    "onboarding.goals_selected",
    "onboarding.challenges_selected",
    "onboarding.future_you_completed",
    "onboarding.first_goal_created",
    "onboarding.action_setup_started",
    "onboarding.action_created",  # fires 3x in a minimal walkthrough
    "onboarding.completed",
]

#: Substrings that must never appear anywhere in a recorded `context` - tokens,
#: secrets, and the kind of thing a client accidentally logging a whole request body
#: would leak. Checked against the raw JSON of every context this file records.
FORBIDDEN_CONTEXT_KEYS = {
    "password",
    "password_hash",
    "token",
    "access_token",
    "refresh_token",
    "secret",
    "authorization",
}


async def events_for(session: AsyncSession, user_id: uuid.UUID) -> list[AuditLog]:
    """Every `AuditService.record()` call only *adds* to the session - like every other
    write in this app, it relies on a later flush (ultimately the request's own commit)
    to persist. The test session disables autoflush (see `conftest.db_session`), so an
    explicit flush here is what makes a query immediately after a service call see
    audit rows that have not been committed yet."""
    await session.flush()
    service = OnboardingService(session)
    return await service.audit.list_for_user(user_id, limit=200)


async def run_full_walkthrough(
    session: AsyncSession,
    user: User,
    *,
    action_count: int = 3,
) -> OnboardingService:
    """Everything from a fresh profile through a completed onboarding, via the real
    services - the same sequence `app/api/v1/onboarding.py` drives, minus the HTTP
    layer. Returns the service so callers can inspect `profile`/query more events."""
    service = OnboardingService(session)
    profile = await service.get_or_create_profile(user.id)

    await service.set_life_stage(profile, LifeStage.PROFESSIONAL)
    await service.set_focus_areas(profile, [FocusArea.HEALTH_FITNESS, FocusArea.CAREER_GROWTH])
    await service.set_challenges(profile, [Challenge.CONSISTENCY, Challenge.PROCRASTINATION])
    await service.set_future_you(
        profile,
        "A disciplined professional with strong AI skills.",
        pride_statement="I stayed consistent even on hard weeks.",
    )

    goal, _created = await service.create_primary_goal(
        profile,
        user,
        OnboardingGoalCreate(
            title=f"Become better at AI {uuid.uuid4().hex[:8]}",
            description="Level up my AI skills this year.",
            duration_band=GoalDurationBand.MEDIUM_TERM,
        ),
    )

    items = [
        OnboardingActionItem(title=f"Action {i} {uuid.uuid4().hex[:6]}")
        for i in range(action_count)
    ]
    await service.create_onboarding_actions(profile, user, items)
    await service.complete(profile)
    return service


def assert_no_forbidden_content(
    events: list[AuditLog], *, forbidden_text: str | None = None
) -> None:
    for entry in events:
        blob = json.dumps(entry.context).lower()
        for key in FORBIDDEN_CONTEXT_KEYS:
            assert key not in blob, (
                f"{entry.event} context looks like it leaked a {key}: {entry.context}"
            )
        if forbidden_text:
            assert forbidden_text.lower() not in blob, (
                f"{entry.event} context leaked raw free text: {entry.context}"
            )


# --------------------------------------------------------------------------- #
# The full funnel, end to end
# --------------------------------------------------------------------------- #


async def test_a_full_walkthrough_emits_every_funnel_event_exactly_once(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session)
    await run_full_walkthrough(db_session, user, action_count=3)

    events = await events_for(db_session, user.id)
    by_name: dict[str, int] = {}
    for entry in events:
        by_name[entry.event] = by_name.get(entry.event, 0) + 1

    # Every funnel milestone fires exactly once, except `action_created`, which fires
    # once per action (3, for this walkthrough) - checked separately below.
    for event in FUNNEL_EVENTS:
        expected = 3 if event == "onboarding.action_created" else 1
        assert by_name.get(event) == expected, (
            f"{event}: expected {expected}, got {by_name.get(event)}"
        )

    # No first-check-in pair yet - that only exists once `POST /action-logs` runs.
    assert "onboarding.first_checkin_started" not in by_name
    assert "onboarding.first_checkin_completed" not in by_name


async def test_events_carry_only_small_non_sensitive_context(db_session: AsyncSession) -> None:
    user = await create_user(db_session)
    statement = "A disciplined professional with strong AI skills."
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)
    await service.set_life_stage(profile, LifeStage.PROFESSIONAL)
    await service.set_focus_areas(profile, [FocusArea.HEALTH_FITNESS])
    await service.set_challenges(profile, [Challenge.CONSISTENCY])
    await service.set_future_you(profile, statement, pride_statement="Some pride text nobody logs.")
    goal, _ = await service.create_primary_goal(
        profile,
        user,
        OnboardingGoalCreate(title="Goal title", duration_band=GoalDurationBand.SHORT_TERM),
    )
    await service.create_onboarding_actions(
        profile, user, [OnboardingActionItem(title=f"A{i}") for i in range(3)]
    )
    await service.complete(profile)

    events = await events_for(db_session, user.id)
    assert_no_forbidden_content(events, forbidden_text=statement)
    # The pride statement is equally free text and equally excluded.
    assert_no_forbidden_content(events, forbidden_text="Some pride text nobody logs.")

    future_you_event = next(e for e in events if e.event == "onboarding.future_you_completed")
    # Length-only, exactly like `ReflectionService` treats reflection bodies - never
    # the statement itself.
    assert future_you_event.context == {"length": len(statement), "has_pride_statement": True}


async def test_goals_and_challenges_selected_carry_the_actual_categories(
    db_session: AsyncSession,
) -> None:
    """Answers "which goal/challenge categories are most common" - the count alone,
    from before this phase, could not."""
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    await service.set_focus_areas(profile, [FocusArea.HEALTH_FITNESS, FocusArea.CAREER_GROWTH])
    await service.set_challenges(profile, [Challenge.CONSISTENCY])

    events = await events_for(db_session, user.id)
    goals_event = next(e for e in events if e.event == "onboarding.goals_selected")
    challenges_event = next(e for e in events if e.event == "onboarding.challenges_selected")

    assert sorted(goals_event.context["focus_areas"]) == sorted(["health_fitness", "career_growth"])
    assert goals_event.context["count"] == 2
    assert challenges_event.context["challenges"] == ["consistency"]
    assert challenges_event.context["count"] == 1


async def test_resubmitting_a_stage_does_not_double_count_the_funnel(
    db_session: AsyncSession,
) -> None:
    """A user going Back and changing their answer must not inflate "how many users
    completed this stage" - each funnel event fires once per user, not once per save."""
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    await service.set_focus_areas(profile, [FocusArea.HEALTH_FITNESS])
    await service.set_focus_areas(profile, [FocusArea.CAREER_GROWTH, FocusArea.FINANCE])

    events = await events_for(db_session, user.id)
    goals_events = [e for e in events if e.event == "onboarding.goals_selected"]
    assert len(goals_events) == 1
    # The event that *did* fire reflects the change - it just does not fire twice.
    assert goals_events[0].context["focus_areas"] == ["health_fitness"]


async def test_get_or_create_profile_is_idempotent_for_onboarding_started(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)

    await service.get_or_create_profile(user.id)
    await service.get_or_create_profile(user.id)
    await service.get_or_create_profile(user.id)

    events = await events_for(db_session, user.id)
    assert sum(1 for e in events if e.event == "onboarding.started") == 1


async def test_action_created_fires_once_per_action_not_once_per_batch(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)
    await service.set_focus_areas(profile, [FocusArea.HEALTH_FITNESS])
    await service.set_challenges(profile, [Challenge.CONSISTENCY])
    await service.set_future_you(profile, "Statement.")
    goal, _ = await service.create_primary_goal(
        profile, user, OnboardingGoalCreate(title="G", duration_band=GoalDurationBand.SHORT_TERM)
    )

    created, was_created = await service.create_onboarding_actions(
        profile, user, [OnboardingActionItem(title=f"A{i}") for i in range(5)]
    )
    assert was_created is True

    events = await events_for(db_session, user.id)
    action_created_events = [e for e in events if e.event == "onboarding.action_created"]
    assert len(action_created_events) == 5
    assert {e.entity_id for e in action_created_events} == {a.id for a in created}

    # Replaying the (idempotent) actions step must not create five more events.
    replayed, was_created_again = await service.create_onboarding_actions(
        profile, user, [OnboardingActionItem(title=f"A{i}") for i in range(5)]
    )
    assert was_created_again is False
    events_after_replay = await events_for(db_session, user.id)
    assert sum(1 for e in events_after_replay if e.event == "onboarding.action_created") == 5


async def test_first_goal_created_and_action_setup_started_fire_together_once(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session)
    service = OnboardingService(db_session)
    profile = await service.get_or_create_profile(user.id)

    await service.create_primary_goal(
        profile, user, OnboardingGoalCreate(title="G", duration_band=GoalDurationBand.SHORT_TERM)
    )
    # A retried goal-creation call replays instead of creating a second goal.
    await service.create_primary_goal(
        profile, user, OnboardingGoalCreate(title="G", duration_band=GoalDurationBand.SHORT_TERM)
    )

    events = await events_for(db_session, user.id)
    assert sum(1 for e in events if e.event == "onboarding.first_goal_created") == 1
    assert sum(1 for e in events if e.event == "onboarding.action_setup_started") == 1


# --------------------------------------------------------------------------- #
# First check-in (ActionLogService)
# --------------------------------------------------------------------------- #


async def test_first_checkin_started_and_completed_fire_once_for_the_very_first_log(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session)
    # UTC-anchored, not `date.today()` (local wall-clock date): `create_user` defaults to
    # timezone "UTC", so this must match exactly what the server resolves as "today" — the
    # host machine's local date can disagree with UTC's for part of every day.
    today = datetime.now(UTC).date()
    goal = await create_goal(db_session, user, start_date=today - timedelta(days=5))
    action = await create_action(db_session, goal)
    service = ActionLogService(db_session)

    await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=f"idem-{uuid.uuid4().hex}",
    )

    events = await events_for(db_session, user.id)
    assert sum(1 for e in events if e.event == "onboarding.first_checkin_started") == 1
    assert sum(1 for e in events if e.event == "onboarding.first_checkin_completed") == 1

    # A second, later log by the same user is not anyone's "first" anything.
    action2 = await create_action(db_session, goal, title="Second action")
    await service.create_log(
        user,
        ActionLogCreate(action_id=action2.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=f"idem-{uuid.uuid4().hex}",
    )

    events_after = await events_for(db_session, user.id)
    assert sum(1 for e in events_after if e.event == "onboarding.first_checkin_started") == 1
    assert sum(1 for e in events_after if e.event == "onboarding.first_checkin_completed") == 1


async def test_first_checkin_started_without_completed_on_a_failed_first_attempt(
    db_session: AsyncSession,
) -> None:
    """A genuine first attempt that fails validation (e.g. logging before the action
    even started) is a real "started but abandoned" data point, not a silent no-op."""
    user = await create_user(db_session)
    # UTC-anchored, matching `create_user`'s default timezone — see the comment on the
    # previous test.
    today = datetime.now(UTC).date()
    goal = await create_goal(db_session, user, start_date=today + timedelta(days=10))
    action = await create_action(db_session, goal, start_date=today + timedelta(days=10))
    service = ActionLogService(db_session)

    with pytest.raises(ValidationError, match="does not start until"):
        await service.create_log(
            user,
            ActionLogCreate(
                action_id=action.id, status=ActionLogStatus.COMPLETED, local_date=today
            ),
            idempotency_key=f"idem-{uuid.uuid4().hex}",
        )

    events = await events_for(db_session, user.id)
    assert sum(1 for e in events if e.event == "onboarding.first_checkin_started") == 1
    assert sum(1 for e in events if e.event == "onboarding.first_checkin_completed") == 0


async def test_first_checkin_events_never_fire_for_an_unowned_action(
    db_session: AsyncSession,
) -> None:
    """A 404 probe against someone else's (or a nonexistent) action id is not a user
    "attempting" a check-in at all."""
    user = await create_user(db_session)
    service = ActionLogService(db_session)

    with pytest.raises(NotFoundError):
        await service.create_log(
            user,
            ActionLogCreate(action_id=uuid.uuid4(), status=ActionLogStatus.COMPLETED),
            idempotency_key=f"idem-{uuid.uuid4().hex}",
        )

    events = await events_for(db_session, user.id)
    assert not any(e.event.startswith("onboarding.first_checkin") for e in events)


async def test_idempotency_key_replay_of_the_first_checkin_does_not_refire(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session)
    goal = await create_goal(
        db_session, user, start_date=datetime.now(UTC).date() - timedelta(days=5)
    )
    action = await create_action(db_session, goal)
    service = ActionLogService(db_session)
    same_key = f"idem-{uuid.uuid4().hex}"
    payload = ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED)

    first = await service.create_log(user, payload, idempotency_key=same_key)
    replay = await service.create_log(user, payload, idempotency_key=same_key)

    assert replay.log.id == first.log.id
    assert replay.replayed is True

    events = await events_for(db_session, user.id)
    assert sum(1 for e in events if e.event == "onboarding.first_checkin_started") == 1
    assert sum(1 for e in events if e.event == "onboarding.first_checkin_completed") == 1
