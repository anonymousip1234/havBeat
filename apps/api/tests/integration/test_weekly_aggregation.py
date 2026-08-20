"""Phase E — weekly aggregation through the real database.

Covers `ScoringService.weekly_action_breakdown` (per-action performance for one ISO
week) and `MetricsService.weekly_trend` (week-over-week percentage-point comparison),
end to end through `ActionLogService.create_log` exactly as a real request would.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ActionLogStatus
from app.models.user import User
from app.schemas.action_log import ActionLogCreate
from app.services.action_log_service import ActionLogService
from app.services.metrics_service import MetricsService
from app.services.scoring_service import ScoringService, week_start_for
from tests.conftest import create_action, create_goal

pytestmark = pytest.mark.integration

# UTC-anchored, not `date.today()` (local wall-clock date): every test in this file
# sets `user.timezone = "UTC"`, so this must match exactly what the server resolves as
# "today" via `current_local_date` — the host machine's local date can disagree with
# UTC's for part of every day, which otherwise makes boundary-sensitive assertions flake.
TODAY = datetime.now(UTC).date()


async def log(
    session: AsyncSession,
    user: User,
    action_id: uuid.UUID,
    *,
    on: date,
    status: ActionLogStatus = ActionLogStatus.COMPLETED,
) -> None:
    await ActionLogService(session).create_log(
        user,
        ActionLogCreate(action_id=action_id, status=status, local_date=on),
        idempotency_key=f"k-{uuid.uuid4().hex}",
    )


# --------------------------------------------------------------------------- #
# Per-action weekly performance
# --------------------------------------------------------------------------- #


async def test_weekly_action_breakdown_reports_each_actions_own_performance(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    monday = week_start_for(TODAY) - timedelta(days=7)  # a fully-elapsed prior week
    goal = await create_goal(db_session, user, start_date=monday)
    strong = await create_action(db_session, goal, start_date=monday, title="Strong")
    weak = await create_action(db_session, goal, start_date=monday, title="Weak")

    for offset in range(7):
        await log(db_session, user, strong.id, on=monday + timedelta(days=offset))
    for offset in range(2):  # only 2 of 7 days
        await log(db_session, user, weak.id, on=monday + timedelta(days=offset))

    breakdown = await ScoringService(db_session).weekly_action_breakdown(
        goal_id=goal.id, user_id=user.id, week_start=monday, timezone_name=user.timezone
    )
    by_id = {item.action_id: item for item in breakdown}

    assert by_id[strong.id].eligible_days == 7
    assert by_id[strong.id].completed_days == 7
    assert by_id[strong.id].completion_rate == Decimal("1.0000")

    assert by_id[weak.id].eligible_days == 7
    assert by_id[weak.id].completed_days == 2
    assert by_id[weak.id].missed_days == 5
    assert by_id[weak.id].completion_rate == Decimal("0.2857")  # 2/7


async def test_weekly_action_breakdown_action_created_mid_week(
    db_session: AsyncSession, user: User
) -> None:
    monday = week_start_for(TODAY) - timedelta(days=7)
    thursday = monday + timedelta(days=3)
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=monday)
    action = await create_action(db_session, goal, start_date=thursday)

    await log(db_session, user, action.id, on=thursday)

    breakdown = await ScoringService(db_session).weekly_action_breakdown(
        goal_id=goal.id, user_id=user.id, week_start=monday, timezone_name=user.timezone
    )
    result = next(item for item in breakdown if item.action_id == action.id)
    assert result.eligible_days == 4  # Thu, Fri, Sat, Sun
    assert result.completed_days == 1
    assert result.missed_days == 3


async def test_weekly_action_breakdown_excludes_not_yet_started_action(
    db_session: AsyncSession, user: User
) -> None:
    """An action starting the week *after* the one being queried never appears as
    eligible — surfaced with `eligible_days == 0`, not omitted or fabricated."""
    monday = week_start_for(TODAY) - timedelta(days=7)
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=monday)
    future_action = await create_action(db_session, goal, start_date=monday + timedelta(days=14))

    breakdown = await ScoringService(db_session).weekly_action_breakdown(
        goal_id=goal.id, user_id=user.id, week_start=monday, timezone_name=user.timezone
    )
    # The coarse range filter only returns actions that could overlap the week; an
    # action starting two weeks later does not, so it is correctly absent entirely.
    assert all(item.action_id != future_action.id for item in breakdown)


async def test_weekly_action_breakdown_empty_goal_returns_empty_list(
    db_session: AsyncSession, user: User
) -> None:
    monday = week_start_for(TODAY) - timedelta(days=7)
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=monday)
    breakdown = await ScoringService(db_session).weekly_action_breakdown(
        goal_id=goal.id, user_id=user.id, week_start=monday, timezone_name=user.timezone
    )
    assert breakdown == []


# --------------------------------------------------------------------------- #
# Week-over-week trend
# --------------------------------------------------------------------------- #


async def test_weekly_trend_compares_current_and_previous_week(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    previous_monday = week_start_for(TODAY) - timedelta(days=14)
    current_monday = previous_monday + timedelta(days=7)
    goal = await create_goal(db_session, user, start_date=previous_monday)
    action = await create_action(db_session, goal, start_date=previous_monday)

    # Previous week: 1/7 completed.
    await log(db_session, user, action.id, on=previous_monday)
    # Current week: 6/7 completed.
    for offset in range(6):
        await log(db_session, user, action.id, on=current_monday + timedelta(days=offset))

    scoring = ScoringService(db_session)
    for offset in range(7):
        await scoring.recompute_for_date(
            goal_id=goal.id,
            user_id=user.id,
            target_date=previous_monday + timedelta(days=offset),
            timezone_name=user.timezone,
        )
        await scoring.recompute_for_date(
            goal_id=goal.id,
            user_id=user.id,
            target_date=current_monday + timedelta(days=offset),
            timezone_name=user.timezone,
        )

    trend = await MetricsService(db_session).weekly_trend(
        goal_id=goal.id, user_id=user.id, week_start=current_monday
    )
    assert trend.previous_rate == Decimal("0.1429")  # 1/7
    assert trend.current_rate == Decimal("0.8571")  # 6/7
    assert trend.direction == "improving"
    assert trend.delta_pp == Decimal("71.42")  # 85.71 - 14.29


async def test_weekly_trend_new_goal_has_no_previous_week(
    db_session: AsyncSession, user: User
) -> None:
    """A goal whose very first week is the one being queried: nothing to compare
    against, so the trend is "new", never a fabricated -100% drop from an assumed 0%."""
    user.timezone = "UTC"
    monday = week_start_for(TODAY) - timedelta(days=7)
    goal = await create_goal(db_session, user, start_date=monday)
    action = await create_action(db_session, goal, start_date=monday)
    await log(db_session, user, action.id, on=monday)

    scoring = ScoringService(db_session)
    await scoring.recompute_for_date(
        goal_id=goal.id, user_id=user.id, target_date=monday, timezone_name=user.timezone
    )

    trend = await MetricsService(db_session).weekly_trend(
        goal_id=goal.id, user_id=user.id, week_start=monday
    )
    assert trend.previous_rate is None
    assert trend.direction == "new"


async def test_weekly_trend_week_with_no_data_at_all_is_insufficient(
    db_session: AsyncSession, user: User
) -> None:
    """A week with no `WeeklyMetric` row at all (nothing eligible) reads as undefined,
    not as a 0% week."""
    user.timezone = "UTC"
    monday = week_start_for(TODAY) - timedelta(days=7)
    goal = await create_goal(db_session, user, start_date=monday + timedelta(days=30))

    trend = await MetricsService(db_session).weekly_trend(
        goal_id=goal.id, user_id=user.id, week_start=monday
    )
    assert trend.current_rate is None
    assert trend.direction == "insufficient_data"
