"""Metric versioning: a version bump appends new rows and never rewrites old ones.

This is the invariant that lets the product change its scoring formula without silently
rewriting history. Concretely: write metrics under ``v1``, register and activate ``v2``,
recompute, then assert the ``v1`` rows are byte-for-byte unchanged.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.action_log import ActionLog
from app.models.daily_metric import DailyMetric
from app.models.enums import ActionLogStatus
from app.models.metric_version import MetricVersion
from app.models.user import User
from app.models.weekly_metric import WeeklyMetric
from app.repositories.metric import MetricVersionRepository
from app.schemas.action_log import ActionLogCreate
from app.services.action_log_service import ActionLogService
from app.services.scoring_service import ScoringService
from tests.conftest import create_action, create_goal

pytestmark = pytest.mark.integration

# UTC-anchored, not `date.today()` (local wall-clock date): every test in this file
# sets `user.timezone = "UTC"`, so this must match exactly what the server resolves as
# "today" via `current_local_date` — the host machine's local date can disagree with
# UTC's for part of every day, which otherwise makes boundary-sensitive assertions flake.
TODAY = datetime.now(UTC).date()


async def daily_rows(session: AsyncSession, goal_id: uuid.UUID, version: str) -> list[DailyMetric]:
    result = await session.execute(
        select(DailyMetric)
        .where(
            DailyMetric.goal_id == goal_id,
            DailyMetric.scoring_algorithm_version == version,
        )
        .order_by(DailyMetric.metric_date)
    )
    return list(result.scalars().all())


async def register_version(session: AsyncSession, name: str) -> MetricVersion:
    """Add a new version and make it the active one.

    The partial unique index permits only one active row, so the incumbent must be stood
    down first — which is itself part of the invariant being tested.
    """
    repo = MetricVersionRepository(session)
    current = await repo.get_active()
    if current is not None:
        current.is_active = False
    await session.flush()

    version = MetricVersion(version=name, is_active=True, description=f"Test version {name}")
    repo.add(version)
    await session.flush()
    return version


# --------------------------------------------------------------------------- #
# Baseline
# --------------------------------------------------------------------------- #


async def test_metrics_are_written_under_the_active_version(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=TODAY - timedelta(days=5))
    action = await create_action(db_session, goal, start_date=TODAY - timedelta(days=5))

    result = await ActionLogService(db_session).create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=f"k-{uuid.uuid4().hex}",
    )
    assert result.scoring_algorithm_version == "v1"

    rows = await daily_rows(db_session, goal.id, "v1")
    assert len(rows) == 1
    assert rows[0].score == Decimal("1.0000")


# --------------------------------------------------------------------------- #
# The core versioning invariant
# --------------------------------------------------------------------------- #


async def test_version_bump_writes_new_rows_and_leaves_old_ones_untouched(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=TODAY - timedelta(days=3))
    action = await create_action(db_session, goal, start_date=TODAY - timedelta(days=3))
    scoring = ScoringService(db_session)

    # --- Write under v1 ------------------------------------------------
    await ActionLogService(db_session).create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=f"k-{uuid.uuid4().hex}",
    )

    v1_rows = await daily_rows(db_session, goal.id, "v1")
    assert len(v1_rows) == 1
    v1_snapshot = {
        "id": v1_rows[0].id,
        "score": v1_rows[0].score,
        "computed_at": v1_rows[0].computed_at,
        "eligible": v1_rows[0].eligible_action_count,
    }

    # --- Bump the active version --------------------------------------
    await register_version(db_session, "v2")
    assert await scoring.active_version() == "v2"

    # --- Recompute the same day under v2 -------------------------------
    await scoring.recompute_for_date(
        goal_id=goal.id,
        user_id=user.id,
        target_date=TODAY,
        timezone_name=user.timezone,
    )

    # The v1 row must be exactly as it was.
    v1_after = await daily_rows(db_session, goal.id, "v1")
    assert len(v1_after) == 1
    assert v1_after[0].id == v1_snapshot["id"]
    assert v1_after[0].score == v1_snapshot["score"]
    assert v1_after[0].computed_at == v1_snapshot["computed_at"]
    assert v1_after[0].eligible_action_count == v1_snapshot["eligible"]

    # And a *separate* v2 row now exists.
    v2_rows = await daily_rows(db_session, goal.id, "v2")
    assert len(v2_rows) == 1
    assert v2_rows[0].id != v1_snapshot["id"]
    assert v2_rows[0].metric_date == v1_after[0].metric_date


async def test_both_versions_are_readable_side_by_side(
    db_session: AsyncSession, user: User
) -> None:
    """Historical comparison is the whole reason for keeping old rows."""
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=TODAY - timedelta(days=2))
    action = await create_action(db_session, goal, start_date=TODAY - timedelta(days=2))
    scoring = ScoringService(db_session)

    await ActionLogService(db_session).create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=f"k-{uuid.uuid4().hex}",
    )
    await register_version(db_session, "v2")
    await scoring.recompute_for_date(
        goal_id=goal.id, user_id=user.id, target_date=TODAY, timezone_name=user.timezone
    )

    assert len(await daily_rows(db_session, goal.id, "v1")) == 1
    assert len(await daily_rows(db_session, goal.id, "v2")) == 1

    all_rows = await db_session.execute(select(DailyMetric).where(DailyMetric.goal_id == goal.id))
    assert len({row.scoring_algorithm_version for row in all_rows.scalars().all()}) == 2


async def test_recompute_under_the_same_version_refreshes_in_place(
    db_session: AsyncSession, user: User
) -> None:
    """Within one version there is exactly one row per day — updated, not duplicated."""
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=TODAY - timedelta(days=2))
    action = await create_action(db_session, goal, start_date=TODAY - timedelta(days=2))

    service = ActionLogService(db_session)
    await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.SKIPPED),
        idempotency_key=f"k-{uuid.uuid4().hex}",
    )
    first_rows = await daily_rows(db_session, goal.id, "v1")
    assert first_rows[0].score == Decimal("0.0000")
    original_id = first_rows[0].id

    await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=f"k-{uuid.uuid4().hex}",
    )
    second_rows = await daily_rows(db_session, goal.id, "v1")

    assert len(second_rows) == 1
    assert second_rows[0].id == original_id  # same row
    assert second_rows[0].score == Decimal("1.0000")  # new value


async def test_unique_constraint_blocks_a_duplicate_row_for_one_version(
    db_session: AsyncSession, user: User
) -> None:
    """The invariant is enforced by the database, not merely by service logic."""
    goal = await create_goal(db_session, user)
    for _ in range(2):
        db_session.add(
            DailyMetric(
                user_id=user.id,
                goal_id=goal.id,
                metric_date=TODAY,
                score=Decimal("0.5000"),
                eligible_action_count=1,
                completed_action_count=0,
                logged_action_count=1,
                scoring_algorithm_version="v1",
            )
        )
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_weekly_metrics_are_versioned_the_same_way(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=TODAY - timedelta(days=3))
    action = await create_action(db_session, goal, start_date=TODAY - timedelta(days=3))
    scoring = ScoringService(db_session)

    await ActionLogService(db_session).create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=f"k-{uuid.uuid4().hex}",
    )

    v1_weekly = await db_session.execute(
        select(WeeklyMetric).where(
            WeeklyMetric.goal_id == goal.id,
            WeeklyMetric.scoring_algorithm_version == "v1",
        )
    )
    v1_list = list(v1_weekly.scalars().all())
    assert len(v1_list) == 1
    v1_score = v1_list[0].score
    v1_id = v1_list[0].id

    await register_version(db_session, "v2")
    await scoring.recompute_for_date(
        goal_id=goal.id, user_id=user.id, target_date=TODAY, timezone_name=user.timezone
    )

    after = await db_session.execute(select(WeeklyMetric).where(WeeklyMetric.goal_id == goal.id))
    rows = list(after.scalars().all())
    versions = {row.scoring_algorithm_version for row in rows}
    assert versions == {"v1", "v2"}

    original = next(row for row in rows if row.id == v1_id)
    assert original.score == v1_score


# --------------------------------------------------------------------------- #
# Explicit version selection on reads
# --------------------------------------------------------------------------- #


async def test_reads_default_to_the_active_version(db_session: AsyncSession, user: User) -> None:
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=TODAY - timedelta(days=2))
    action = await create_action(db_session, goal, start_date=TODAY - timedelta(days=2))
    scoring = ScoringService(db_session)

    await ActionLogService(db_session).create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=f"k-{uuid.uuid4().hex}",
    )
    await register_version(db_session, "v2")
    await scoring.recompute_for_date(
        goal_id=goal.id, user_id=user.id, target_date=TODAY, timezone_name=user.timezone
    )

    from app.services.metrics_service import MetricsService

    metrics = MetricsService(db_session)
    rows, version = await metrics.daily_metrics(
        goal_id=goal.id, user_id=user.id, start=TODAY, end=TODAY
    )
    assert version == "v2"
    assert all(row.scoring_algorithm_version == "v2" for row in rows)

    old_rows, old_version = await metrics.daily_metrics(
        goal_id=goal.id, user_id=user.id, start=TODAY, end=TODAY, version="v1"
    )
    assert old_version == "v1"
    assert all(row.scoring_algorithm_version == "v1" for row in old_rows)


async def test_only_one_version_can_be_active(db_session: AsyncSession) -> None:
    """Enforced by a partial unique index, so it cannot drift via application bugs."""
    repo = MetricVersionRepository(db_session)
    repo.add(MetricVersion(version="v-conflict", is_active=True))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_unknown_version_on_read_is_a_404(db_session: AsyncSession, user: User) -> None:
    from app.core.exceptions import NotFoundError
    from app.services.metrics_service import MetricsService

    goal = await create_goal(db_session, user)
    with pytest.raises(NotFoundError):
        await MetricsService(db_session).daily_metrics(
            goal_id=goal.id, user_id=user.id, start=TODAY, end=TODAY, version="v-nope"
        )


async def test_backfill_range_writes_every_scored_day_under_the_new_version(
    db_session: AsyncSession, user: User
) -> None:
    """Migrating history to a new formula is a range recompute, not an in-place edit."""
    user.timezone = "UTC"
    start = TODAY - timedelta(days=4)
    goal = await create_goal(db_session, user, start_date=start)
    action = await create_action(db_session, goal, start_date=start)
    service = ActionLogService(db_session)

    for offset in range(5):
        await service.create_log(
            user,
            ActionLogCreate(
                action_id=action.id,
                status=ActionLogStatus.COMPLETED,
                local_date=TODAY - timedelta(days=offset),
            ),
            idempotency_key=f"k-{uuid.uuid4().hex}",
        )

    v1_rows = await daily_rows(db_session, goal.id, "v1")
    assert len(v1_rows) == 5
    v1_ids = {row.id for row in v1_rows}

    await register_version(db_session, "v2")
    written = await ScoringService(db_session).recompute_range(
        goal_id=goal.id,
        user_id=user.id,
        start=start,
        end=TODAY,
        timezone_name=user.timezone,
    )
    assert written == 5

    v2_rows = await daily_rows(db_session, goal.id, "v2")
    assert len(v2_rows) == 5
    # Entirely disjoint row sets.
    assert v1_ids.isdisjoint({row.id for row in v2_rows})
    # v1 still intact.
    assert len(await daily_rows(db_session, goal.id, "v1")) == 5


async def test_action_logs_are_untouched_by_a_version_bump(
    db_session: AsyncSession, user: User
) -> None:
    """Evidence is version-independent: only derived metrics are versioned."""
    user.timezone = "UTC"
    goal = await create_goal(db_session, user, start_date=TODAY - timedelta(days=2))
    action = await create_action(db_session, goal, start_date=TODAY - timedelta(days=2))

    result = await ActionLogService(db_session).create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=f"k-{uuid.uuid4().hex}",
    )
    log_id = result.log.id

    await register_version(db_session, "v2")
    await ScoringService(db_session).recompute_for_date(
        goal_id=goal.id, user_id=user.id, target_date=TODAY, timezone_name=user.timezone
    )

    logs = await db_session.execute(select(ActionLog).where(ActionLog.action_id == action.id))
    rows = list(logs.scalars().all())
    assert len(rows) == 1
    assert rows[0].id == log_id
    assert rows[0].superseded_by_id is None
