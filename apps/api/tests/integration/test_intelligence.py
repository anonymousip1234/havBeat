"""Phase I — Weekly Intelligence, through the real database.

Covers `WeeklyIntelligenceService.weekly_intelligence` — the deterministic evidence
bundle composed from Phases C-G's engines. `WeeklyIntelligenceService` has no `now`
override (like `DashboardService`, unlike `ScoringService`'s `recompute_*` methods), so
— per `test_dashboard.py`'s module docstring — dates here are anchored to the real
`date.today()` rather than a fixed past date. Log rows are inserted directly via the ORM
(see `test_monthly_aggregation.py`'s module docstring for why).
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.action_log import ActionLog
from app.models.enums import ActionLogStatus
from app.models.user import User
from app.services.intelligence_service import WeeklyIntelligenceService
from app.services.scoring_service import ScoringService, week_start_for
from tests.conftest import create_action, create_goal

pytestmark = pytest.mark.integration

# UTC-anchored, not `date.today()` (local wall-clock date): every test in this file
# sets `user.timezone = "UTC"`, so this must match exactly what the server resolves as
# "today" via `current_local_date` — the host machine's local date can disagree with
# UTC's for part of every day, which otherwise makes boundary-sensitive assertions flake.
TODAY = datetime.now(UTC).date()
WEEK_START = week_start_for(TODAY)
PREVIOUS_WEEK_START = WEEK_START - timedelta(days=7)


async def insert_completed_log(
    session: AsyncSession, user: User, action_id: uuid.UUID, goal_id: uuid.UUID, *, on: date
) -> None:
    session.add(
        ActionLog(
            id=uuid.uuid4(),
            user_id=user.id,
            action_id=action_id,
            goal_id=goal_id,
            local_date=on,
            status=ActionLogStatus.COMPLETED,
            completion_ratio=Decimal("1.0000"),
            idempotency_key=f"backfill-{uuid.uuid4().hex}",
        )
    )
    await session.flush()


async def test_weekly_intelligence_matches_the_example_shape(
    db_session: AsyncSession, user: User
) -> None:
    """The exact fields the phase brief's example JSON names, all present and correct.

    Targets the most recently *fully elapsed* ISO week (``TARGET_WEEK_START``, one week
    before the real current week) rather than the real current week, and requests it
    explicitly via ``week_start=``. `action_period_breakdown` correctly excludes
    not-yet-elapsed days from every count (a future day has no defined state), so a
    "this week" scenario asserting an exact 6/7-vs-7/7 tie-break would only actually see
    all 7 of "this week"'s days once the suite happens to run on or after that week's
    Sunday — flaking on every other day it runs. A week that has already fully elapsed is
    deterministic regardless of which day of the week the suite runs on.
    """
    user.timezone = "UTC"
    target_week_start = WEEK_START - timedelta(days=7)
    comparison_week_start = target_week_start - timedelta(days=7)

    goal = await create_goal(db_session, user, start_date=comparison_week_start)
    strong = await create_action(db_session, goal, start_date=comparison_week_start, title="Strong")
    weak = await create_action(db_session, goal, start_date=comparison_week_start, title="Weak")

    scoring = ScoringService(db_session)
    # Strong: fully completed both weeks (stable at 100%, not "improving").
    for week_start in (comparison_week_start, target_week_start):
        for offset in range(7):
            await insert_completed_log(
                db_session, user, strong.id, goal.id, on=week_start + timedelta(days=offset)
            )
    # Weak: 1/7 the comparison week, 6/7 the target week -> clearly improving.
    await insert_completed_log(db_session, user, weak.id, goal.id, on=comparison_week_start)
    for offset in range(6):
        await insert_completed_log(
            db_session, user, weak.id, goal.id, on=target_week_start + timedelta(days=offset)
        )
    await scoring.recompute_range(
        goal_id=goal.id,
        user_id=user.id,
        start=comparison_week_start,
        end=target_week_start + timedelta(days=6),
        timezone_name="UTC",
    )

    intelligence = await WeeklyIntelligenceService(db_session).weekly_intelligence(
        goal=goal, user_id=user.id, timezone_name="UTC", week_start=target_week_start
    )

    assert intelligence.goal_id == goal.id
    assert intelligence.period_start == target_week_start
    assert intelligence.period_end == target_week_start + timedelta(days=6)
    assert intelligence.has_data is True
    assert intelligence.overall_completion_rate is not None
    assert intelligence.net_action_score is not None

    assert intelligence.strongest_action is not None
    assert intelligence.strongest_action.action_id == strong.id
    assert intelligence.weakest_action is not None
    # Weak is 6/7 this week vs strong's 7/7 - still numerically weaker even though improving.
    assert intelligence.weakest_action.action_id == weak.id

    improving_ids = {item.action_id for item in intelligence.improving_actions}
    assert weak.id in improving_ids
    assert strong.id not in improving_ids  # unchanged at 100% -> stable, not improving

    stable_ids = {item.action_id for item in intelligence.stable_actions}
    assert strong.id in stable_ids


async def test_weekly_intelligence_partitions_every_action_exactly_once(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=PREVIOUS_WEEK_START)
    improving = await create_action(
        db_session, goal, start_date=PREVIOUS_WEEK_START, title="Improving"
    )
    declining = await create_action(
        db_session, goal, start_date=PREVIOUS_WEEK_START, title="Declining"
    )
    stable = await create_action(db_session, goal, start_date=PREVIOUS_WEEK_START, title="Stable")
    brand_new = await create_action(db_session, goal, start_date=WEEK_START, title="Brand new")

    scoring = ScoringService(db_session)
    # improving: 0/7 -> 7/7
    for offset in range(7):
        await insert_completed_log(
            db_session, user, improving.id, goal.id, on=WEEK_START + timedelta(days=offset)
        )
    # declining: 7/7 -> 0/7
    for offset in range(7):
        await insert_completed_log(
            db_session, user, declining.id, goal.id, on=PREVIOUS_WEEK_START + timedelta(days=offset)
        )
    # stable: 7/7 -> 7/7
    for week_start in (PREVIOUS_WEEK_START, WEEK_START):
        for offset in range(7):
            await insert_completed_log(
                db_session, user, stable.id, goal.id, on=week_start + timedelta(days=offset)
            )
    # brand_new: only exists this week, 7/7.
    for offset in range(7):
        await insert_completed_log(
            db_session, user, brand_new.id, goal.id, on=WEEK_START + timedelta(days=offset)
        )
    await scoring.recompute_range(
        goal_id=goal.id,
        user_id=user.id,
        start=PREVIOUS_WEEK_START,
        end=WEEK_START + timedelta(days=6),
        timezone_name="UTC",
    )

    intelligence = await WeeklyIntelligenceService(db_session).weekly_intelligence(
        goal=goal, user_id=user.id, timezone_name="UTC"
    )

    all_ids = {improving.id, declining.id, stable.id, brand_new.id}
    bucketed = (
        {item.action_id for item in intelligence.improving_actions}
        | {item.action_id for item in intelligence.declining_actions}
        | {item.action_id for item in intelligence.stable_actions}
        | {item.action_id for item in intelligence.insufficient_data_actions}
    )
    # Every action appears in exactly one bucket - none silently dropped, none doubled.
    assert bucketed == all_ids
    total_count = (
        len(intelligence.improving_actions)
        + len(intelligence.declining_actions)
        + len(intelligence.stable_actions)
        + len(intelligence.insufficient_data_actions)
    )
    assert total_count == len(all_ids)

    assert improving.id in {item.action_id for item in intelligence.improving_actions}
    assert declining.id in {item.action_id for item in intelligence.declining_actions}
    assert stable.id in {item.action_id for item in intelligence.stable_actions}
    assert brand_new.id in {item.action_id for item in intelligence.insufficient_data_actions}


async def test_weekly_intelligence_evidence_is_self_contained(
    db_session: AsyncSession, user: User
) -> None:
    """Each action's evidence record carries its own current/previous/delta trio -
    an AI interpretation step needs no second lookup to cite it."""
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=PREVIOUS_WEEK_START)
    action = await create_action(db_session, goal, start_date=PREVIOUS_WEEK_START, title="Habit")

    await insert_completed_log(db_session, user, action.id, goal.id, on=PREVIOUS_WEEK_START)
    for offset in range(7):
        await insert_completed_log(
            db_session, user, action.id, goal.id, on=WEEK_START + timedelta(days=offset)
        )
    scoring = ScoringService(db_session)
    await scoring.recompute_range(
        goal_id=goal.id,
        user_id=user.id,
        start=PREVIOUS_WEEK_START,
        end=WEEK_START + timedelta(days=6),
        timezone_name="UTC",
    )

    intelligence = await WeeklyIntelligenceService(db_session).weekly_intelligence(
        goal=goal, user_id=user.id, timezone_name="UTC"
    )
    entry = next(
        item
        for item in intelligence.improving_actions + intelligence.stable_actions
        if item.action_id == action.id
    )
    assert entry.completion_rate == Decimal("1.0000")  # 7/7 this week
    assert entry.previous_completion_rate == Decimal("0.1429")  # 1/7 last week
    assert entry.delta_percentage_points == Decimal("85.71")
    assert entry.classification == "IMPROVING"


async def test_weekly_intelligence_no_data_goal_has_no_fabricated_values(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=WEEK_START)

    intelligence = await WeeklyIntelligenceService(db_session).weekly_intelligence(
        goal=goal, user_id=user.id, timezone_name="UTC"
    )

    assert intelligence.has_data is False
    assert intelligence.overall_completion_rate is None
    assert intelligence.net_action_score is None
    assert intelligence.eligible_action_count is None
    assert intelligence.strongest_action is None
    assert intelligence.weakest_action is None
    assert intelligence.improving_actions == []
    assert intelligence.declining_actions == []
    assert intelligence.trend.classification == "INSUFFICIENT_DATA"
    assert intelligence.trend.delta_percentage_points is None


async def test_weekly_intelligence_accepts_an_explicit_past_week(
    db_session: AsyncSession, user: User
) -> None:
    """A caller can ask for a specific prior week's intelligence, not just "this week"."""
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=PREVIOUS_WEEK_START)
    action = await create_action(db_session, goal, start_date=PREVIOUS_WEEK_START)
    for offset in range(7):
        await insert_completed_log(
            db_session, user, action.id, goal.id, on=PREVIOUS_WEEK_START + timedelta(days=offset)
        )
    scoring = ScoringService(db_session)
    await scoring.recompute_range(
        goal_id=goal.id,
        user_id=user.id,
        start=PREVIOUS_WEEK_START,
        end=PREVIOUS_WEEK_START + timedelta(days=6),
        timezone_name="UTC",
    )

    intelligence = await WeeklyIntelligenceService(db_session).weekly_intelligence(
        goal=goal, user_id=user.id, timezone_name="UTC", week_start=PREVIOUS_WEEK_START
    )
    assert intelligence.period_start == PREVIOUS_WEEK_START
    assert intelligence.has_data is True
    assert intelligence.overall_completion_rate == Decimal("1.0000")
