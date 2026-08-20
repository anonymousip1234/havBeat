"""Action-log semantics: supersede, idempotency, and server-side local_date resolution.

These use a real database session (the invariants under test are enforced by a partial
unique index and a deferrable foreign key, which only a real PostgreSQL can demonstrate),
but they exercise the service directly rather than going through HTTP.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.models.action_log import ActionLog
from app.models.enums import ActionLogStatus
from app.models.user import User
from app.schemas.action_log import ActionLogCreate
from app.services.action_log_service import MAX_BACKFILL_DAYS, ActionLogService
from tests.conftest import create_action, create_goal, create_user

pytestmark = pytest.mark.integration


def key() -> str:
    return f"idem-{uuid.uuid4().hex}"


async def live_logs(session: AsyncSession, action_id: uuid.UUID) -> list[ActionLog]:
    result = await session.execute(
        select(ActionLog).where(
            ActionLog.action_id == action_id, ActionLog.superseded_by_id.is_(None)
        )
    )
    return list(result.scalars().all())


async def all_logs(session: AsyncSession, action_id: uuid.UUID) -> list[ActionLog]:
    result = await session.execute(
        select(ActionLog).where(ActionLog.action_id == action_id).order_by(ActionLog.created_at)
    )
    return list(result.scalars().all())


# --------------------------------------------------------------------------- #
# local_date resolution
# --------------------------------------------------------------------------- #


async def test_local_date_defaults_to_users_local_today(db_session: AsyncSession) -> None:
    """Server-side computation from the profile timezone, not the client's clock."""
    user = await create_user(db_session, timezone="Pacific/Auckland")
    service = ActionLogService(db_session)

    # 22:00 UTC on the 14th is already the 15th in Auckland.
    moment = datetime(2026, 3, 14, 22, 0, tzinfo=UTC)
    assert service.resolve_local_date(user, None, now=moment) == date(2026, 3, 15)


async def test_local_date_differs_by_user_timezone_for_the_same_instant(
    db_session: AsyncSession,
) -> None:
    moment = datetime(2026, 3, 14, 22, 0, tzinfo=UTC)
    nz_user = await create_user(db_session, timezone="Pacific/Auckland")
    hi_user = await create_user(db_session, timezone="Pacific/Honolulu")
    service = ActionLogService(db_session)

    assert service.resolve_local_date(nz_user, None, now=moment) == date(2026, 3, 15)
    assert service.resolve_local_date(hi_user, None, now=moment) == date(2026, 3, 14)


async def test_future_local_date_is_rejected(db_session: AsyncSession) -> None:
    """A client must not be able to place evidence in a day that has not happened."""
    user = await create_user(db_session, timezone="UTC")
    service = ActionLogService(db_session)
    moment = datetime(2026, 3, 14, 12, 0, tzinfo=UTC)

    with pytest.raises(ValidationError, match="in the future"):
        service.resolve_local_date(user, date(2026, 3, 15), now=moment)


async def test_prior_local_date_within_backfill_window_is_accepted(
    db_session: AsyncSession,
) -> None:
    user = await create_user(db_session, timezone="UTC")
    service = ActionLogService(db_session)
    moment = datetime(2026, 3, 14, 12, 0, tzinfo=UTC)

    assert service.resolve_local_date(user, date(2026, 3, 13), now=moment) == date(2026, 3, 13)
    earliest = date(2026, 3, 14) - timedelta(days=MAX_BACKFILL_DAYS)
    assert service.resolve_local_date(user, earliest, now=moment) == earliest


async def test_local_date_beyond_backfill_window_is_rejected(db_session: AsyncSession) -> None:
    user = await create_user(db_session, timezone="UTC")
    service = ActionLogService(db_session)
    moment = datetime(2026, 3, 14, 12, 0, tzinfo=UTC)
    too_old = date(2026, 3, 14) - timedelta(days=MAX_BACKFILL_DAYS + 1)

    with pytest.raises(ValidationError, match="days"):
        service.resolve_local_date(user, too_old, now=moment)


async def test_local_date_is_frozen_when_the_user_changes_timezone(
    db_session: AsyncSession, user: User
) -> None:
    """The central rule: a stored local_date must never be recomputed.

    Moving the user's timezone after the write must leave the existing row untouched.
    """
    user.timezone = "UTC"
    goal = await create_goal(db_session, user)
    action = await create_action(db_session, goal)
    service = ActionLogService(db_session)

    result = await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=key(),
    )
    original = result.log.local_date

    user.timezone = "Pacific/Kiritimati"  # UTC+14
    await db_session.flush()
    await db_session.refresh(result.log)

    assert result.log.local_date == original


# --------------------------------------------------------------------------- #
# Supersede semantics
# --------------------------------------------------------------------------- #


async def test_first_log_creates_a_single_live_row(db_session: AsyncSession, user: User) -> None:
    goal = await create_goal(db_session, user)
    action = await create_action(db_session, goal)
    service = ActionLogService(db_session)

    result = await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=key(),
    )

    assert result.superseded_log_id is None
    assert result.log.completion_ratio == Decimal("1.0000")
    assert len(await live_logs(db_session, action.id)) == 1


async def test_second_log_for_same_day_supersedes_rather_than_updates(
    db_session: AsyncSession, user: User
) -> None:
    """Editing inserts a new row and marks the old one superseded. Nothing is UPDATEd away."""
    goal = await create_goal(db_session, user)
    action = await create_action(db_session, goal)
    service = ActionLogService(db_session)

    first = await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.SKIPPED),
        idempotency_key=key(),
    )
    first_id = first.log.id

    second = await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=key(),
    )

    assert second.superseded_log_id == first_id
    assert second.log.id != first_id

    # Both rows still exist: the original is evidence, not garbage.
    every = await all_logs(db_session, action.id)
    assert len(every) == 2

    live = await live_logs(db_session, action.id)
    assert len(live) == 1
    assert live[0].id == second.log.id

    superseded = next(row for row in every if row.id == first_id)
    assert superseded.superseded_by_id == second.log.id
    # The original claim is preserved verbatim.
    assert superseded.status is ActionLogStatus.SKIPPED
    assert superseded.completion_ratio == Decimal("0.0000")


async def test_supersede_chain_across_three_writes(db_session: AsyncSession, user: User) -> None:
    """Repeated corrections form a chain, with exactly one live row at the end."""
    goal = await create_goal(db_session, user)
    action = await create_action(db_session, goal, target_quantity="10")
    service = ActionLogService(db_session)

    first = await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.SKIPPED),
        idempotency_key=key(),
    )
    second = await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.PARTIAL, quantity=Decimal("5")),
        idempotency_key=key(),
    )
    third = await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=key(),
    )

    assert len(await all_logs(db_session, action.id)) == 3
    live = await live_logs(db_session, action.id)
    assert [row.id for row in live] == [third.log.id]

    await db_session.refresh(first.log)
    await db_session.refresh(second.log)
    assert first.log.superseded_by_id == second.log.id
    assert second.log.superseded_by_id == third.log.id


async def test_logs_for_different_days_coexist(db_session: AsyncSession, user: User) -> None:
    """The uniqueness constraint is per day, so distinct days must not collide."""
    user.timezone = "UTC"
    goal = await create_goal(db_session, user)
    action = await create_action(db_session, goal)
    service = ActionLogService(db_session)
    # UTC-anchored, not `date.today()` (local wall-clock date): the user's timezone is
    # UTC above, so it must match exactly what the server resolves as "today" — using the
    # host machine's local date would flake whenever local and UTC dates disagree (e.g. a
    # UTC+ timezone shortly after local midnight but before UTC midnight).
    today = datetime.now(UTC).date()

    await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=key(),
    )
    await service.create_log(
        user,
        ActionLogCreate(
            action_id=action.id,
            status=ActionLogStatus.COMPLETED,
            local_date=today - timedelta(days=1),
        ),
        idempotency_key=key(),
    )

    assert len(await live_logs(db_session, action.id)) == 2


async def test_superseding_updates_the_recomputed_score(
    db_session: AsyncSession, user: User
) -> None:
    """A correction must change the stored metric, in the same transaction."""
    user.timezone = "UTC"
    goal = await create_goal(db_session, user)
    action = await create_action(db_session, goal)
    service = ActionLogService(db_session)

    first = await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.SKIPPED),
        idempotency_key=key(),
    )
    assert first.daily_score == Decimal("0.0000")

    second = await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=key(),
    )
    assert second.daily_score == Decimal("1.0000")


# --------------------------------------------------------------------------- #
# Idempotency
# --------------------------------------------------------------------------- #


async def test_same_idempotency_key_returns_the_original_without_writing(
    db_session: AsyncSession, user: User
) -> None:
    goal = await create_goal(db_session, user)
    action = await create_action(db_session, goal)
    service = ActionLogService(db_session)
    shared = key()

    first = await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=shared,
    )
    second = await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=shared,
    )

    assert second.replayed is True
    assert second.log.id == first.log.id
    assert len(await all_logs(db_session, action.id)) == 1


async def test_replay_does_not_supersede_anything(db_session: AsyncSession, user: User) -> None:
    """A retry must not be mistaken for an edit."""
    goal = await create_goal(db_session, user)
    action = await create_action(db_session, goal)
    service = ActionLogService(db_session)
    shared = key()

    await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=shared,
    )
    replay = await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.SKIPPED),
        idempotency_key=shared,
    )

    assert replay.replayed is True
    assert replay.superseded_log_id is None
    # The stored status is the original one; the key wins over the changed body.
    assert replay.log.status is ActionLogStatus.COMPLETED
    assert len(await all_logs(db_session, action.id)) == 1


async def test_different_keys_create_distinct_writes(db_session: AsyncSession, user: User) -> None:
    goal = await create_goal(db_session, user)
    action = await create_action(db_session, goal)
    service = ActionLogService(db_session)

    await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=key(),
    )
    await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.SKIPPED),
        idempotency_key=key(),
    )
    assert len(await all_logs(db_session, action.id)) == 2


async def test_idempotency_keys_are_scoped_per_user(db_session: AsyncSession) -> None:
    """Two users may legitimately use the same key value."""
    shared = key()
    first_user = await create_user(db_session)
    second_user = await create_user(db_session)
    service = ActionLogService(db_session)

    first_action = await create_action(db_session, await create_goal(db_session, first_user))
    second_action = await create_action(db_session, await create_goal(db_session, second_user))

    a = await service.create_log(
        first_user,
        ActionLogCreate(action_id=first_action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=shared,
    )
    b = await service.create_log(
        second_user,
        ActionLogCreate(action_id=second_action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=shared,
    )
    assert a.log.id != b.log.id
    assert b.replayed is False


async def test_blank_idempotency_key_is_rejected(db_session: AsyncSession, user: User) -> None:
    goal = await create_goal(db_session, user)
    action = await create_action(db_session, goal)
    service = ActionLogService(db_session)

    with pytest.raises(ValidationError, match="Idempotency-Key"):
        await service.create_log(
            user,
            ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
            idempotency_key="   ",
        )


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #


async def test_logging_another_users_action_raises_not_found(
    db_session: AsyncSession, user: User
) -> None:
    """404 semantics, not 403 — we never confirm the id exists."""
    stranger = await create_user(db_session)
    their_action = await create_action(db_session, await create_goal(db_session, stranger))
    service = ActionLogService(db_session)

    with pytest.raises(NotFoundError):
        await service.create_log(
            user,
            ActionLogCreate(action_id=their_action.id, status=ActionLogStatus.COMPLETED),
            idempotency_key=key(),
        )


async def test_logging_a_nonexistent_action_raises_not_found(
    db_session: AsyncSession, user: User
) -> None:
    service = ActionLogService(db_session)
    with pytest.raises(NotFoundError):
        await service.create_log(
            user,
            ActionLogCreate(action_id=uuid.uuid4(), status=ActionLogStatus.COMPLETED),
            idempotency_key=key(),
        )


async def test_partial_status_on_binary_action_is_rejected(
    db_session: AsyncSession, user: User
) -> None:
    goal = await create_goal(db_session, user)
    action = await create_action(db_session, goal, target_quantity=None)
    service = ActionLogService(db_session)

    with pytest.raises(ValidationError, match="quantified"):
        await service.create_log(
            user,
            ActionLogCreate(
                action_id=action.id, status=ActionLogStatus.PARTIAL, quantity=Decimal("3")
            ),
            idempotency_key=key(),
        )


async def test_partial_quantity_is_converted_to_a_ratio(
    db_session: AsyncSession, user: User
) -> None:
    goal = await create_goal(db_session, user)
    action = await create_action(db_session, goal, target_quantity="8", unit="km")
    service = ActionLogService(db_session)

    result = await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.PARTIAL, quantity=Decimal("2")),
        idempotency_key=key(),
    )
    assert result.log.completion_ratio == Decimal("0.2500")
    assert result.daily_score == Decimal("0.2500")


async def test_logging_before_the_action_starts_is_rejected(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    today = datetime.now(UTC).date()
    goal = await create_goal(db_session, user, start_date=today - timedelta(days=10))
    action = await create_action(db_session, goal, start_date=today)
    service = ActionLogService(db_session)

    with pytest.raises(ValidationError, match="does not start until"):
        await service.create_log(
            user,
            ActionLogCreate(
                action_id=action.id,
                status=ActionLogStatus.COMPLETED,
                local_date=today - timedelta(days=3),
            ),
            idempotency_key=key(),
        )


async def test_logging_after_the_action_ended_is_rejected(
    db_session: AsyncSession, user: User
) -> None:
    user.timezone = "UTC"
    today = datetime.now(UTC).date()
    goal = await create_goal(db_session, user, start_date=today - timedelta(days=20))
    action = await create_action(
        db_session, goal, start_date=today - timedelta(days=20), end_date=today - timedelta(days=5)
    )
    service = ActionLogService(db_session)

    with pytest.raises(ValidationError, match="ended on"):
        await service.create_log(
            user,
            ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
            idempotency_key=key(),
        )


async def test_logging_a_deleted_action_is_rejected(db_session: AsyncSession, user: User) -> None:
    goal = await create_goal(db_session, user)
    action = await create_action(db_session, goal)
    action.deleted_at = datetime.now(UTC)
    await db_session.flush()
    service = ActionLogService(db_session)

    with pytest.raises(ValidationError, match="deleted"):
        await service.create_log(
            user,
            ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
            idempotency_key=key(),
        )


async def test_goal_id_is_denormalised_consistently(db_session: AsyncSession, user: User) -> None:
    goal = await create_goal(db_session, user)
    action = await create_action(db_session, goal)
    service = ActionLogService(db_session)

    result = await service.create_log(
        user,
        ActionLogCreate(action_id=action.id, status=ActionLogStatus.COMPLETED),
        idempotency_key=key(),
    )
    assert result.log.goal_id == goal.id
    assert result.log.user_id == user.id
