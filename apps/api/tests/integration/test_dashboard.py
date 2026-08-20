"""Phase H — the Goal Analysis Dashboard service, through the real database.

Covers `DashboardService.goal_analysis` — the composition of Phases C-G's engines into
the five-question dashboard response.

`DashboardService.goal_analysis` has no `now` override (unlike `ScoringService`'s
`recompute_*` methods) — it always resolves "today" from the real wall clock, the same
way a live request would. So, unlike most of this test suite, dates here are anchored
to the **real** `date.today()` rather than a fixed past date: the log rows inserted and
the "today" the service independently computes must agree, and only anchoring both to
the same real "now" guarantees that regardless of when this suite actually runs. Log
rows are inserted directly via the ORM (see `test_monthly_aggregation.py`'s module
docstring for why).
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
from app.services.dashboard_service import DashboardService
from app.services.scoring_service import ScoringService, calendar_month_bounds, week_start_for
from tests.conftest import create_action, create_goal

pytestmark = pytest.mark.integration

# UTC-anchored, not `date.today()` (local wall-clock date): every test in this file
# sets `user.timezone = "UTC"`, so this must match exactly what the server resolves as
# "today" via `current_local_date` — the host machine's local date can disagree with
# UTC's for part of every day, which otherwise makes boundary-sensitive assertions flake.
TODAY = datetime.now(UTC).date()
WEEK_START = week_start_for(TODAY)
MONTH_START, MONTH_END = calendar_month_bounds(TODAY)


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


async def test_dashboard_reflects_a_fully_populated_goal(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=MONTH_START)
    strong = await create_action(db_session, goal, start_date=MONTH_START, title="AI Learning")
    weak = await create_action(db_session, goal, start_date=MONTH_START, title="Sleep")

    scoring = ScoringService(db_session)
    for offset in range((TODAY - MONTH_START).days + 1):
        await insert_completed_log(
            db_session, user, strong.id, goal.id, on=MONTH_START + timedelta(days=offset)
        )
    # `weak` is never logged at all: its completion rate is unambiguously 0 (missed every
    # eligible day), which can never tie with `strong`'s (> 0 by construction) regardless
    # of which real calendar week/month this test happens to run in.
    await scoring.recompute_range(
        goal_id=goal.id, user_id=user.id, start=MONTH_START, end=TODAY, timezone_name="UTC"
    )

    dashboard = await DashboardService(db_session).goal_analysis(
        goal=goal, user_id=user.id, timezone_name="UTC"
    )

    assert dashboard.goal_id == goal.id
    assert dashboard.goal_title == goal.title

    # TODAY
    assert dashboard.today.local_date == TODAY
    assert dashboard.today.has_data is True
    assert dashboard.today.eligible_action_count == 2
    assert dashboard.today.momentum is not None
    assert dashboard.today.achievement is not None

    # THIS WEEK
    assert dashboard.week.week_start == WEEK_START
    assert dashboard.week.has_data is True
    assert dashboard.week.achievement is not None
    assert dashboard.week.net_action_score is not None

    # THIS MONTH
    assert dashboard.month.period_kind == "calendar_month"
    assert dashboard.month.has_data is True
    assert dashboard.month.period_start == MONTH_START
    assert dashboard.month.period_end == MONTH_END
    assert len(dashboard.month.weeks) >= 1
    assert dashboard.month.weeks[0].label == "Week 1"

    # ACTIONS
    assert dashboard.actions.strongest is not None
    assert dashboard.actions.strongest.action_id == strong.id
    assert dashboard.actions.weakest is not None
    assert dashboard.actions.weakest.action_id == weak.id
    assert len(dashboard.actions.items) == 2
    assert {item.title for item in dashboard.actions.items} == {"AI Learning", "Sleep"}

    # TREND
    assert len(dashboard.trend.weeks) >= 1
    assert dashboard.trend.weeks[0].label == "Week 1"


async def test_dashboard_new_goal_has_no_fabricated_data(
    db_session: AsyncSession, user: User
) -> None:
    """A goal created today with no actions yet: every panel must say "no data",
    never a fabricated 0%/0 momentum."""
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=TODAY)

    dashboard = await DashboardService(db_session).goal_analysis(
        goal=goal, user_id=user.id, timezone_name="UTC"
    )

    assert dashboard.today.has_data is False
    assert dashboard.today.momentum is None
    assert dashboard.today.achievement is None

    assert dashboard.week.has_data is False
    assert dashboard.week.achievement is None
    assert dashboard.week.trend.classification == "INSUFFICIENT_DATA"
    assert dashboard.week.trend.delta_percentage_points is None

    assert dashboard.month.has_data is False
    assert dashboard.month.achievement is None

    assert dashboard.actions.strongest is None
    assert dashboard.actions.weakest is None
    assert dashboard.actions.items == []

    assert dashboard.trend.change is None


async def test_dashboard_action_with_insufficient_history_is_labelled_correctly(
    db_session: AsyncSession, user: User
) -> None:
    """An action created only this week: INSUFFICIENT_DATA, not a fabricated trend."""
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=WEEK_START)
    action = await create_action(db_session, goal, start_date=WEEK_START, title="New habit")

    await insert_completed_log(db_session, user, action.id, goal.id, on=WEEK_START)
    scoring = ScoringService(db_session)
    await scoring.recompute_range(
        goal_id=goal.id, user_id=user.id, start=WEEK_START, end=TODAY, timezone_name="UTC"
    )

    dashboard = await DashboardService(db_session).goal_analysis(
        goal=goal, user_id=user.id, timezone_name="UTC"
    )
    entry = next(item for item in dashboard.actions.items if item.action_id == action.id)
    assert entry.classification == "INSUFFICIENT_DATA"
