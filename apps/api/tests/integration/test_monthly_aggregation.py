"""Phase F — monthly/goal-period aggregation through the real database.

Covers `MetricsService.calendar_month_report`, `.goal_period_report`, and the shared
`.monthly_report` engine.

Log rows here are inserted **directly via the ORM** rather than through
`ActionLogService.create_log`. That is deliberate, not a shortcut: `create_log`'s
`MAX_BACKFILL_DAYS = 30` window is a live-check-in *authoring* policy (see
`docs/security.md` / `ActionLogService.resolve_local_date`), not a constraint on the
scoring engine — a calendar-month report legitimately needs to read months of history
far older than 30 days, exactly the way it would in production once data has
accumulated over time. `ScoringService.recompute_range` (the same mechanism the
codebase already uses for historical backfills) turns those rows into the
`DailyMetric`/`WeeklyMetric` rows the reports actually read.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.action_log import ActionLog
from app.models.enums import ActionLogStatus
from app.models.user import User
from app.services.metrics_service import MetricsService
from app.services.scoring_service import ScoringService, calendar_month_bounds
from tests.conftest import create_action, create_goal

pytestmark = pytest.mark.integration


async def insert_completed_log(
    session: AsyncSession, user: User, action_id: uuid.UUID, goal_id: uuid.UUID, *, on: date
) -> None:
    """Directly insert a live, completed `ActionLog` row — see module docstring."""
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


async def recompute_range(
    scoring: ScoringService, *, goal_id: uuid.UUID, user_id: uuid.UUID, start: date, end: date
) -> None:
    await scoring.recompute_range(
        goal_id=goal_id, user_id=user_id, start=start, end=end, timezone_name="UTC"
    )


# --------------------------------------------------------------------------- #
# Calendar-month reporting
# --------------------------------------------------------------------------- #


async def test_calendar_month_report_sums_the_whole_month(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    month_start, month_end = calendar_month_bounds(date(2020, 1, 15))
    goal = await create_goal(db_session, user, start_date=month_start)
    action = await create_action(db_session, goal, start_date=month_start)

    day_count = (month_end - month_start).days + 1
    for offset in range(day_count):
        await insert_completed_log(
            db_session, user, action.id, goal.id, on=month_start + timedelta(days=offset)
        )

    scoring = ScoringService(db_session)
    await recompute_range(
        scoring, goal_id=goal.id, user_id=user.id, start=month_start, end=month_end
    )

    report = await MetricsService(db_session).calendar_month_report(
        goal_id=goal.id, user_id=user.id, anchor=month_start, timezone_name="UTC"
    )
    assert report.period_kind == "calendar_month"
    assert report.period_start == month_start
    assert report.period_end == month_end
    assert report.totals is not None
    assert report.totals.eligible_action_count == day_count
    assert report.totals.completed_action_count == day_count
    assert report.totals.completion_rate == Decimal("1.0000")


async def test_calendar_month_report_correct_for_28_29_30_31_day_months(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    cases = [
        (date(2019, 2, 1), 28),  # Feb 2019 - not a leap year
        (date(2020, 2, 1), 29),  # Feb 2020 - leap year
        (date(2019, 4, 1), 30),
        (date(2019, 1, 1), 31),
    ]
    scoring = ScoringService(db_session)
    metrics = MetricsService(db_session)

    for anchor, expected_days in cases:
        start, end = calendar_month_bounds(anchor)
        assert (end - start).days + 1 == expected_days

        goal = await create_goal(db_session, user, start_date=start)
        action = await create_action(db_session, goal, start_date=start)
        for offset in range(expected_days):
            await insert_completed_log(
                db_session, user, action.id, goal.id, on=start + timedelta(days=offset)
            )
        await recompute_range(scoring, goal_id=goal.id, user_id=user.id, start=start, end=end)

        report = await metrics.calendar_month_report(
            goal_id=goal.id, user_id=user.id, anchor=anchor, timezone_name="UTC"
        )
        assert report.totals is not None
        assert report.totals.eligible_action_count == expected_days


async def test_calendar_month_report_goal_created_mid_month(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    month_start, month_end = calendar_month_bounds(date(2020, 6, 1))
    mid_month = month_start + timedelta(days=14)
    goal = await create_goal(db_session, user, start_date=mid_month)
    action = await create_action(db_session, goal, start_date=mid_month)

    scoring = ScoringService(db_session)
    for offset in range((month_end - mid_month).days + 1):
        await insert_completed_log(
            db_session, user, action.id, goal.id, on=mid_month + timedelta(days=offset)
        )
    await recompute_range(scoring, goal_id=goal.id, user_id=user.id, start=mid_month, end=month_end)

    report = await MetricsService(db_session).calendar_month_report(
        goal_id=goal.id, user_id=user.id, anchor=month_start, timezone_name="UTC"
    )
    assert report.totals is not None
    # Only the days from creation onward were ever eligible - never the whole month.
    assert report.totals.eligible_action_count == (month_end - mid_month).days + 1


async def test_calendar_month_report_zero_eligible_actions_is_undefined(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    month_start, _month_end = calendar_month_bounds(date(2020, 6, 1))
    # A goal that does not start until well after the queried month.
    goal = await create_goal(db_session, user, start_date=month_start + timedelta(days=90))

    report = await MetricsService(db_session).calendar_month_report(
        goal_id=goal.id, user_id=user.id, anchor=month_start, timezone_name="UTC"
    )
    assert report.totals is None


async def test_calendar_month_report_weekly_breakdown_matches_persisted_weekly_rows(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    month_start, month_end = calendar_month_bounds(date(2020, 6, 1))
    goal = await create_goal(db_session, user, start_date=month_start)
    action = await create_action(db_session, goal, start_date=month_start)

    day_count = (month_end - month_start).days + 1
    for offset in range(day_count):
        await insert_completed_log(
            db_session, user, action.id, goal.id, on=month_start + timedelta(days=offset)
        )

    scoring = ScoringService(db_session)
    await recompute_range(
        scoring, goal_id=goal.id, user_id=user.id, start=month_start, end=month_end
    )

    report = await MetricsService(db_session).calendar_month_report(
        goal_id=goal.id, user_id=user.id, anchor=month_start, timezone_name="UTC"
    )
    assert len(report.weekly_breakdown) >= 4  # every month spans at least 4 ISO weeks
    for _week_start, weekly in report.weekly_breakdown:
        assert weekly is not None
        assert weekly.completion_rate == Decimal("1.0000")


async def test_calendar_month_report_incomplete_month_excludes_future_days(
    db_session: AsyncSession, user: User
) -> None:
    """A month that has not fully elapsed yet: only the days up to `today_local` count,
    even though the month's own bounds span the whole month."""
    user.timezone = "UTC"
    today = datetime.now(UTC).date()
    month_start, month_end = calendar_month_bounds(today)
    goal = await create_goal(db_session, user, start_date=month_start)
    action = await create_action(db_session, goal, start_date=month_start)

    elapsed_days = (today - month_start).days + 1
    for offset in range(elapsed_days):
        await insert_completed_log(
            db_session, user, action.id, goal.id, on=month_start + timedelta(days=offset)
        )
    scoring = ScoringService(db_session)
    await recompute_range(scoring, goal_id=goal.id, user_id=user.id, start=month_start, end=today)

    report = await MetricsService(db_session).calendar_month_report(
        goal_id=goal.id, user_id=user.id, anchor=month_start, timezone_name="UTC"
    )
    assert report.period_end == month_end  # the period's own bounds still span the full month
    assert report.totals is not None
    assert report.totals.eligible_action_count == elapsed_days  # but totals stop at today


# --------------------------------------------------------------------------- #
# Goal-period reporting
# --------------------------------------------------------------------------- #


async def test_goal_period_report_uses_the_goals_own_target_date(
    db_session: AsyncSession, user: User
) -> None:
    """A goal spanning less than a full month gets exactly its own window, not a
    calendar month's."""
    user.timezone = "UTC"
    start = date(2020, 3, 10)
    target = start + timedelta(days=20)  # a 3-week goal
    goal = await create_goal(db_session, user, start_date=start, target_date=target)
    action = await create_action(db_session, goal, start_date=start, end_date=target)

    scoring = ScoringService(db_session)
    for offset in range(21):
        await insert_completed_log(
            db_session, user, action.id, goal.id, on=start + timedelta(days=offset)
        )
    await recompute_range(scoring, goal_id=goal.id, user_id=user.id, start=start, end=target)

    report = await MetricsService(db_session).goal_period_report(
        goal_id=goal.id, user_id=user.id, timezone_name="UTC"
    )
    assert report.period_kind == "goal_period"
    assert report.period_start == start
    assert report.period_end == target
    assert report.totals is not None
    assert report.totals.eligible_action_count == 21

    # A calendar-month report for the same goal uses a completely different (and here,
    # wrong-for-the-goal) boundary - proving the two modes are not silently interchangeable.
    calendar_report = await MetricsService(db_session).calendar_month_report(
        goal_id=goal.id, user_id=user.id, anchor=start, timezone_name="UTC"
    )
    assert calendar_report.period_kind == "calendar_month"
    assert (calendar_report.period_start, calendar_report.period_end) != (
        report.period_start,
        report.period_end,
    )


async def test_goal_period_report_open_ended_goal_uses_today_as_end(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    start = datetime.now(UTC).date() - timedelta(days=5)
    goal = await create_goal(db_session, user, start_date=start, target_date=None)
    await create_action(db_session, goal, start_date=start)

    report = await MetricsService(db_session).goal_period_report(
        goal_id=goal.id, user_id=user.id, timezone_name="UTC"
    )
    assert report.period_start == start
    assert report.period_end == datetime.now(UTC).date()


# --------------------------------------------------------------------------- #
# Shared engine guardrails
# --------------------------------------------------------------------------- #


async def test_monthly_report_rejects_an_invalid_period_kind(
    db_session: AsyncSession, user: User
) -> None:
    goal = await create_goal(db_session, user)
    with pytest.raises(ValidationError):
        await MetricsService(db_session).monthly_report(
            goal_id=goal.id,
            user_id=user.id,
            period_start=datetime.now(UTC).date() - timedelta(days=5),
            period_end=datetime.now(UTC).date(),
            period_kind="quarterly",  # not a real period kind
            timezone_name="UTC",
        )


async def test_monthly_report_never_silently_mixes_calendar_and_goal_period(
    db_session: AsyncSession, user: User
) -> None:
    """The same underlying goal, reported both ways, must carry an explicit and
    differing `period_kind` - never inferred, never defaulted from one to the other."""
    user.timezone = "UTC"
    start = datetime.now(UTC).date() - timedelta(days=10)
    target = datetime.now(UTC).date() + timedelta(days=10)
    goal = await create_goal(db_session, user, start_date=start, target_date=target)

    metrics = MetricsService(db_session)
    calendar_report = await metrics.calendar_month_report(
        goal_id=goal.id, user_id=user.id, anchor=start, timezone_name="UTC"
    )
    period_report = await metrics.goal_period_report(
        goal_id=goal.id, user_id=user.id, timezone_name="UTC"
    )
    assert calendar_report.period_kind == "calendar_month"
    assert period_report.period_kind == "goal_period"
    assert calendar_report.period_kind != period_report.period_kind
