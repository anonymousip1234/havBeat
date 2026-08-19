"""Phase G — deterministic action-level analytics through the real database.

Covers `ScoringService.action_trend_report` / `.weekly_action_trend_report`. Log rows
are inserted directly via the ORM (see `test_monthly_aggregation.py`'s module
docstring for why) and dates are anchored to a fixed, safely-past Monday so the
scenarios are reproducible regardless of when this suite actually runs.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.action_log import ActionLog
from app.models.enums import ActionLogStatus
from app.models.user import User
from app.services.scoring_service import ActionTrendClassification, ScoringService
from tests.conftest import create_action, create_goal

pytestmark = pytest.mark.integration

CURRENT_WEEK_START = date(2020, 6, 1)  # a Monday
PREVIOUS_WEEK_START = CURRENT_WEEK_START - timedelta(days=7)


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


async def log_n_days(
    session: AsyncSession,
    user: User,
    action_id: uuid.UUID,
    goal_id: uuid.UUID,
    *,
    week_start: date,
    count: int,
) -> None:
    for offset in range(count):
        await insert_completed_log(
            session, user, action_id, goal_id, on=week_start + timedelta(days=offset)
        )


async def recompute_both_weeks(
    scoring: ScoringService, *, goal_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    await scoring.recompute_range(
        goal_id=goal_id,
        user_id=user_id,
        start=PREVIOUS_WEEK_START,
        end=CURRENT_WEEK_START + timedelta(days=6),
        timezone_name="UTC",
    )


async def test_weekly_action_trend_report_classifies_an_improving_action(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=PREVIOUS_WEEK_START)
    action = await create_action(db_session, goal, start_date=PREVIOUS_WEEK_START, title="Exercise")

    await log_n_days(
        db_session, user, action.id, goal.id, week_start=PREVIOUS_WEEK_START, count=1
    )  # 1/7 previous week
    await log_n_days(
        db_session, user, action.id, goal.id, week_start=CURRENT_WEEK_START, count=6
    )  # 6/7 current week

    scoring = ScoringService(db_session)
    await recompute_both_weeks(scoring, goal_id=goal.id, user_id=user.id)

    report = await scoring.weekly_action_trend_report(
        goal_id=goal.id, user_id=user.id, week_start=CURRENT_WEEK_START, timezone_name="UTC"
    )
    assert report.previous_period_start == PREVIOUS_WEEK_START
    assert len(report.actions) == 1
    entry = report.actions[0]
    assert entry.action_id == action.id
    assert entry.current.completion_rate == Decimal("0.8571")  # 6/7
    assert entry.previous.completion_rate == Decimal("0.1429")  # 1/7
    assert entry.classification is ActionTrendClassification.IMPROVING


async def test_weekly_action_trend_report_new_action_is_insufficient_data(
    db_session: AsyncSession, user: User
) -> None:
    """An action created only in the current week has zero eligible days in the
    previous week — classified INSUFFICIENT_DATA, never a fabricated trend."""
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=CURRENT_WEEK_START)
    action = await create_action(db_session, goal, start_date=CURRENT_WEEK_START, title="New habit")
    await log_n_days(db_session, user, action.id, goal.id, week_start=CURRENT_WEEK_START, count=5)

    scoring = ScoringService(db_session)
    await recompute_both_weeks(scoring, goal_id=goal.id, user_id=user.id)

    report = await scoring.weekly_action_trend_report(
        goal_id=goal.id, user_id=user.id, week_start=CURRENT_WEEK_START, timezone_name="UTC"
    )
    entry = next(e for e in report.actions if e.action_id == action.id)
    assert entry.previous.eligible_days == 0
    assert entry.classification is ActionTrendClassification.INSUFFICIENT_DATA
    assert entry.delta_pp is None


async def test_weekly_action_trend_report_strongest_and_weakest(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=PREVIOUS_WEEK_START)
    strong = await create_action(
        db_session, goal, start_date=PREVIOUS_WEEK_START, title="AI Learning"
    )
    weak = await create_action(db_session, goal, start_date=PREVIOUS_WEEK_START, title="Sleep")

    for week_start in (PREVIOUS_WEEK_START, CURRENT_WEEK_START):
        await log_n_days(db_session, user, strong.id, goal.id, week_start=week_start, count=7)
        await log_n_days(db_session, user, weak.id, goal.id, week_start=week_start, count=1)

    scoring = ScoringService(db_session)
    await recompute_both_weeks(scoring, goal_id=goal.id, user_id=user.id)

    report = await scoring.weekly_action_trend_report(
        goal_id=goal.id, user_id=user.id, week_start=CURRENT_WEEK_START, timezone_name="UTC"
    )
    assert report.strongest is not None
    assert report.strongest.action_id == strong.id
    assert report.weakest is not None
    assert report.weakest.action_id == weak.id


async def test_weekly_action_trend_report_deactivated_action_is_insufficient_data_not_zero(
    db_session: AsyncSession, user: User
) -> None:
    """An action deactivated before the current week starts: zero eligible days now,
    so it is excluded from ranking and classified INSUFFICIENT_DATA - never scored as
    a 0% "declining" action it was never asked to do anything for."""
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=PREVIOUS_WEEK_START)
    action = await create_action(
        db_session,
        goal,
        start_date=PREVIOUS_WEEK_START,
        end_date=PREVIOUS_WEEK_START + timedelta(days=6),
    )
    await log_n_days(db_session, user, action.id, goal.id, week_start=PREVIOUS_WEEK_START, count=7)

    scoring = ScoringService(db_session)
    await recompute_both_weeks(scoring, goal_id=goal.id, user_id=user.id)

    report = await scoring.weekly_action_trend_report(
        goal_id=goal.id, user_id=user.id, week_start=CURRENT_WEEK_START, timezone_name="UTC"
    )
    entry = next(e for e in report.actions if e.action_id == action.id)
    assert entry.current.eligible_days == 0
    assert entry.classification is ActionTrendClassification.INSUFFICIENT_DATA
    # Not scheduled this week -> excluded from ranking entirely.
    assert report.strongest is None or report.strongest.action_id != action.id
    assert report.weakest is None or report.weakest.action_id != action.id
