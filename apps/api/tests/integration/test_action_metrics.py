"""Persistence of the new daily/weekly action-metric fields (Phase C).

Covers the additive extension of the ``v1`` formula end to end through the real
database: `ActionLogService.create_log` -> `ScoringService` -> `DailyMetric` /
`WeeklyMetric` rows, including the nullable-column "not yet backfilled" behavior that
lets old rows coexist with the new fields without fabricating zeros for them.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.daily_metric import DailyMetric
from app.models.enums import ActionLogStatus
from app.models.user import User
from app.models.weekly_metric import WeeklyMetric
from app.schemas.action_log import ActionLogCreate
from app.services.action_log_service import ActionLogService
from app.services.scoring_service import ScoringService, week_start_for
from tests.conftest import create_action, create_goal

pytestmark = pytest.mark.integration

# UTC-anchored, not `date.today()` (local wall-clock date): every test in this file
# sets `user.timezone = "UTC"`, so this must match exactly what the server resolves as
# "today" via `current_local_date` — the host machine's local date can disagree with
# UTC's for part of every day, which otherwise makes boundary-sensitive assertions flake.
TODAY = datetime.now(UTC).date()


async def daily_row(session: AsyncSession, goal_id: uuid.UUID, on: date) -> DailyMetric:
    result = await session.execute(
        select(DailyMetric).where(
            DailyMetric.goal_id == goal_id,
            DailyMetric.metric_date == on,
            DailyMetric.scoring_algorithm_version == "v1",
        )
    )
    return result.scalar_one()


async def weekly_row(session: AsyncSession, goal_id: uuid.UUID, week_start: date) -> WeeklyMetric:
    result = await session.execute(
        select(WeeklyMetric).where(
            WeeklyMetric.goal_id == goal_id,
            WeeklyMetric.week_start_date == week_start,
            WeeklyMetric.scoring_algorithm_version == "v1",
        )
    )
    return result.scalar_one()


async def log(
    session: AsyncSession,
    user: User,
    action_id: uuid.UUID,
    *,
    on: date,
    status: ActionLogStatus = ActionLogStatus.COMPLETED,
    quantity: Decimal | str | None = None,
) -> None:
    await ActionLogService(session).create_log(
        user,
        ActionLogCreate(
            action_id=action_id,
            status=status,
            quantity=Decimal(str(quantity)) if quantity is not None else None,
            local_date=on,
        ),
        idempotency_key=f"k-{uuid.uuid4().hex}",
    )


# --------------------------------------------------------------------------- #
# Daily persistence
# --------------------------------------------------------------------------- #


async def test_completed_log_persists_das_and_completion_rate(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=TODAY - timedelta(days=1))
    action = await create_action(db_session, goal, start_date=TODAY - timedelta(days=1))

    await log(db_session, user, action.id, on=TODAY - timedelta(days=1))

    row = await daily_row(db_session, goal.id, TODAY - timedelta(days=1))
    assert row.eligible_action_count == 1
    assert row.completed_action_count == 1
    assert row.missed_action_count == 0
    assert row.partial_action_count == 0
    assert row.completion_rate == Decimal("1.0000")
    assert row.daily_action_score == Decimal("1.0000")
    # The existing weighted `score` is untouched by this feature.
    assert row.score == Decimal("1.0000")


async def test_mixed_completed_and_missed_actions_partition_correctly(
    db_session: AsyncSession, user: User
) -> None:
    """5 actions, 3 completed, 2 missed: the required DAS/rate verification case."""
    user.timezone = "UTC"
    yesterday = TODAY - timedelta(days=1)
    goal = await create_goal(db_session, user, start_date=yesterday)
    actions = [
        await create_action(db_session, goal, start_date=yesterday, title=f"a{i}") for i in range(5)
    ]

    for action in actions[:3]:
        await log(db_session, user, action.id, on=yesterday)
    # actions[3:] are left unlogged -> missed, once the day has elapsed.

    row = await daily_row(db_session, goal.id, yesterday)
    assert row.eligible_action_count == 5
    assert row.completed_action_count == 3
    assert row.missed_action_count == 2
    assert row.partial_action_count == 0
    assert row.completion_rate == Decimal("0.6000")
    assert row.daily_action_score == Decimal("1.0000")  # 2*3-5


async def test_partial_log_contributes_fractional_credit(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    yesterday = TODAY - timedelta(days=1)
    goal = await create_goal(db_session, user, start_date=yesterday)
    action = await create_action(db_session, goal, start_date=yesterday, target_quantity="10")

    await log(
        db_session,
        user,
        action.id,
        on=yesterday,
        status=ActionLogStatus.PARTIAL,
        quantity="5",
    )

    row = await daily_row(db_session, goal.id, yesterday)
    assert row.completed_action_count == 0
    assert row.missed_action_count == 0
    assert row.partial_action_count == 1
    assert row.completion_rate == Decimal("0.5000")
    assert row.daily_action_score == Decimal("0.0000")  # 2*0.5 - 1


async def test_action_count_partition_holds_at_the_database_level(
    db_session: AsyncSession, user: User
) -> None:
    """The `action_count_partition` CHECK constraint is a real safety net, not just a
    Python-side invariant: completed + missed + partial must equal eligible in the row
    actually persisted."""
    user.timezone = "UTC"
    yesterday = TODAY - timedelta(days=1)
    goal = await create_goal(db_session, user, start_date=yesterday)
    action = await create_action(db_session, goal, start_date=yesterday)
    await log(db_session, user, action.id, on=yesterday, status=ActionLogStatus.SKIPPED)

    row = await daily_row(db_session, goal.id, yesterday)
    assert (
        row.completed_action_count + row.missed_action_count + row.partial_action_count
        == row.eligible_action_count
    )


# --------------------------------------------------------------------------- #
# Weekly persistence — sum-based, not average-of-daily-rates
# --------------------------------------------------------------------------- #


async def test_weekly_completion_rate_is_summed_across_the_week(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    monday = week_start_for(TODAY) - timedelta(days=7)  # a fully-elapsed prior week
    goal = await create_goal(db_session, user, start_date=monday)
    action = await create_action(db_session, goal, start_date=monday)

    # Complete Mon-Thu, miss Fri. (Sat/Sun are also eligible+missed since the action has
    # no end date, but stay unlogged — they still count via the daily recompute below.)
    for offset in range(4):
        await log(db_session, user, action.id, on=monday + timedelta(days=offset))

    # Explicitly (re)recompute the whole week so every day, including the unlogged ones,
    # has a persisted (and therefore summable) daily row.
    scoring = ScoringService(db_session)
    for offset in range(7):
        await scoring.recompute_for_date(
            goal_id=goal.id,
            user_id=user.id,
            target_date=monday + timedelta(days=offset),
            timezone_name=user.timezone,
        )

    row = await weekly_row(db_session, goal.id, monday)
    assert row.eligible_action_count == 7
    assert row.completed_action_count == 4
    assert row.missed_action_count == 3
    assert row.completion_rate == Decimal("0.5714")  # 4/7
    assert row.net_action_score == Decimal("1.0000")  # 2*4 - 7


# --------------------------------------------------------------------------- #
# Nullable / not-yet-backfilled rows
# --------------------------------------------------------------------------- #


async def test_legacy_row_without_new_fields_is_excluded_from_weekly_sums(
    db_session: AsyncSession, user: User
) -> None:
    """A `DailyMetric` row written before this feature shipped has NULL new fields.

    Weekly aggregation must skip that day entirely rather than treating the NULLs as
    zero - the same "absence is not failure" rule the codebase applies everywhere else.
    """
    user.timezone = "UTC"
    monday = week_start_for(TODAY) - timedelta(days=7)
    goal = await create_goal(db_session, user, start_date=monday)
    action = await create_action(db_session, goal, start_date=monday)

    # Monday: a real, fully-computed row via the normal path.
    await log(db_session, user, action.id, on=monday)

    # Tuesday: simulate a pre-migration row by inserting one directly with the new
    # columns left NULL, exactly as an unbackfilled historical row would look.
    db_session.add(
        DailyMetric(
            user_id=user.id,
            goal_id=goal.id,
            metric_date=monday + timedelta(days=1),
            score=Decimal("1.0000"),
            eligible_action_count=1,
            completed_action_count=1,
            logged_action_count=1,
            # missed_action_count / partial_action_count / completion_rate /
            # daily_action_score deliberately omitted -> NULL.
            scoring_algorithm_version="v1",
        )
    )
    await db_session.flush()

    scoring = ScoringService(db_session)
    await scoring.recompute_weekly(
        goal_id=goal.id, user_id=user.id, target_date=monday, timezone_name=user.timezone
    )

    row = await weekly_row(db_session, goal.id, monday)
    # Only Monday (the backfilled day) contributes to the new sums.
    assert row.eligible_action_count == 1
    assert row.completed_action_count == 1
    assert row.completion_rate == Decimal("1.0000")
    # The existing weighted `score`, unaffected by any of this, still averages both days.
    assert row.score == Decimal("1.0000")
    assert row.days_with_data == 2
