"""Scoring: pure functions plus a thin persistence layer.

The top half of this module is deliberately **pure** — no database, no ORM, no clock.
It operates on frozen snapshot dataclasses so that every branch of the formula is
directly unit-testable, including the awkward ones (DST transitions, an action that
started mid-period, a superseded log changing the effective ratio).

The bottom half loads snapshots from the database and persists results.

Formula (version ``v1``)
------------------------
::

    daily_score(goal, d) = Σ(action.weight × completion_ratio(action, d))
                           ─────────────────────────────────────────────
                                        Σ(action.weight)

over the actions **eligible** on ``d``. Rules that are easy to get wrong:

* A missing log on an elapsed eligible day contributes **0**, not "unknown".
* **Zero eligible actions means the score is NULL** — no ``daily_metrics`` row is
  written at all. Absence means "not applicable"; a 0 would mean "total failure", and
  conflating the two makes every average wrong.
* Only the *live* (non-superseded) log for a day counts.
* Metric rows are keyed by algorithm version, so a formula change writes new rows and
  never mutates existing ones.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.action import Action
from app.models.action_log import ActionLog
from app.models.daily_metric import DailyMetric
from app.models.enums import ActionLogStatus
from app.models.weekly_metric import WeeklyMetric
from app.repositories.action import ActionRepository
from app.repositories.action_log import ActionLogRepository
from app.repositories.metric import (
    DailyMetricRepository,
    MetricVersionRepository,
    WeeklyMetricRepository,
)

#: The version this build of the code implements. Stored on every metric row it writes.
CURRENT_ALGORITHM_VERSION = "v1"

#: Scores and ratios are quantised to 4 decimal places to match the column type.
SCORE_PRECISION = Decimal("0.0001")

ZERO = Decimal("0")
ONE = Decimal("1")


# --------------------------------------------------------------------------- #
# Snapshots — the pure layer's inputs
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class ActionSnapshot:
    """Everything the formula needs to know about an action, resolved to local dates.

    ``deleted_on`` / ``deactivated_on`` are *local dates* rather than timestamps: whether
    an action was expected on a given day is a calendar question in the user's own
    timezone, so the conversion happens once, at load time.
    """

    id: uuid.UUID
    weight: Decimal
    start_date: date
    end_date: date | None = None
    target_quantity: Decimal | None = None
    #: Local date the action was soft-deleted. Ineligible from this date **onward**.
    deleted_on: date | None = None
    #: Local date the action was paused. Ineligible from this date **onward**.
    deactivated_on: date | None = None

    @classmethod
    def from_model(cls, action: Action, tz: ZoneInfo) -> ActionSnapshot:
        return cls(
            id=action.id,
            weight=Decimal(action.weight),
            start_date=action.start_date,
            end_date=action.end_date,
            target_quantity=(
                Decimal(action.target_quantity) if action.target_quantity is not None else None
            ),
            deleted_on=to_local_date(action.deleted_at, tz),
            deactivated_on=to_local_date(action.deactivated_at, tz),
        )


@dataclass(frozen=True, slots=True)
class LogSnapshot:
    """A single live action log, reduced to what scoring needs."""

    action_id: uuid.UUID
    local_date: date
    status: ActionLogStatus
    quantity: Decimal | None = None

    @classmethod
    def from_model(cls, log: ActionLog) -> LogSnapshot:
        return cls(
            action_id=log.action_id,
            local_date=log.local_date,
            status=log.status,
            quantity=Decimal(log.quantity) if log.quantity is not None else None,
        )


@dataclass(frozen=True, slots=True)
class DailyScoreResult:
    score: Decimal
    eligible_action_count: int
    completed_action_count: int
    logged_action_count: int


@dataclass(frozen=True, slots=True)
class WeeklyScoreResult:
    week_start: date
    score: Decimal
    days_with_data: int
    days_elapsed: int
    perfect_days: int


# --------------------------------------------------------------------------- #
# Timezone helpers
# --------------------------------------------------------------------------- #


def resolve_timezone(name: str) -> ZoneInfo:
    """Load a timezone, falling back to UTC for an unresolvable name.

    Profile updates validate the name, so an unresolvable value here means data
    predating that validation or a tzdata change. Failing the whole request would be
    worse than scoring in UTC.
    """
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


def to_local_date(instant: datetime | None, tz: ZoneInfo) -> date | None:
    """Convert an instant to the calendar date it fell on in ``tz``.

    Naive input is assumed UTC — that is how every timestamp in this schema is stored.
    """
    if instant is None:
        return None
    aware = instant if instant.tzinfo is not None else instant.replace(tzinfo=UTC)
    return aware.astimezone(tz).date()


def current_local_date(tz: ZoneInfo, *, now: datetime | None = None) -> date:
    """Today, in the user's timezone.

    Correct across DST boundaries because the conversion goes through an absolute
    instant rather than doing arithmetic on a wall clock.
    """
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(tz).date()


def week_start_for(day: date) -> date:
    """Monday of the ISO week containing ``day``."""
    return day - timedelta(days=day.weekday())


def dates_in_week(week_start: date) -> list[date]:
    return [week_start + timedelta(days=offset) for offset in range(7)]


# --------------------------------------------------------------------------- #
# Pure formula
# --------------------------------------------------------------------------- #


def quantize_score(value: Decimal) -> Decimal:
    return value.quantize(SCORE_PRECISION, rounding=ROUND_HALF_UP)


def is_eligible(action: ActionSnapshot, target_date: date) -> bool:
    """Was ``action`` expected on ``target_date``?

    Eligible when the date is on/after its start, on/before its end (if any), and the
    action had not yet been deleted or paused. Deletion and pausing take effect **from
    their own local date onward**: pausing an action today stops today's expectation but
    leaves yesterday's intact, so history never silently rewrites itself.
    """
    return (
        target_date >= action.start_date
        and (action.end_date is None or target_date <= action.end_date)
        and (action.deleted_on is None or target_date < action.deleted_on)
        and (action.deactivated_on is None or target_date < action.deactivated_on)
    )


def completion_ratio_for(
    status: ActionLogStatus, quantity: Decimal | None, target_quantity: Decimal | None
) -> Decimal:
    """Map one log onto a [0, 1] contribution.

    * ``completed`` → 1, regardless of quantity. The user asserted they did the thing.
    * ``skipped``   → 0.
    * ``partial``   → ``quantity / target_quantity``, clamped to [0, 1].

    A ``partial`` log on a *binary* action (no target quantity) has no meaningful
    fraction; the service layer rejects that combination at write time, and this
    function treats it defensively as 0 rather than inventing a value.

    Every branch is quantised to the column's scale, so a persisted ``completion_ratio`` and
    a freshly computed one are always directly comparable.
    """
    if status is ActionLogStatus.COMPLETED:
        return quantize_score(ONE)
    if status is ActionLogStatus.SKIPPED:
        return quantize_score(ZERO)
    # PARTIAL
    if quantity is None or target_quantity is None or target_quantity <= ZERO:
        return quantize_score(ZERO)
    ratio = Decimal(quantity) / Decimal(target_quantity)
    if ratio <= ZERO:
        return quantize_score(ZERO)
    if ratio >= ONE:
        return quantize_score(ONE)
    return quantize_score(ratio)


def ratio_for_action_on(
    action: ActionSnapshot, log: LogSnapshot | None, target_date: date, today_local: date
) -> Decimal | None:
    """Contribution of one eligible action on one date.

    Returns ``None`` only for a **future** date, which has no score at all. For today and
    every elapsed day a missing log means 0 — the day was expected and nothing was
    recorded. (Today's score is therefore provisional and rises as logs arrive.)
    """
    if target_date > today_local:
        return None
    if log is None:
        return ZERO
    return completion_ratio_for(log.status, log.quantity, action.target_quantity)


def compute_daily_score(
    actions: Iterable[ActionSnapshot],
    logs: Iterable[LogSnapshot],
    target_date: date,
    today_local: date,
) -> DailyScoreResult | None:
    """The weight-weighted daily score, or ``None`` when it is undefined.

    ``None`` is returned when the date is in the future, when no action was eligible, or
    when the eligible actions' weights sum to zero. In every one of those cases the
    caller must write **no** ``daily_metrics`` row.

    ``logs`` must contain only live (non-superseded) logs — a superseded log changing the
    effective ratio is precisely why that filtering matters.
    """
    if target_date > today_local:
        return None

    eligible = [action for action in actions if is_eligible(action, target_date)]
    if not eligible:
        return None

    by_action: dict[uuid.UUID, LogSnapshot] = {
        log.action_id: log for log in logs if log.local_date == target_date
    }

    total_weight = ZERO
    weighted_sum = ZERO
    completed = 0
    logged = 0

    for action in eligible:
        log = by_action.get(action.id)
        ratio = ratio_for_action_on(action, log, target_date, today_local)
        if ratio is None:  # unreachable given the guard above; kept for total-function safety
            continue
        weight = Decimal(action.weight)
        total_weight += weight
        weighted_sum += weight * ratio
        if log is not None:
            logged += 1
            if ratio >= ONE:
                completed += 1

    if total_weight <= ZERO:
        return None

    return DailyScoreResult(
        score=quantize_score(weighted_sum / total_weight),
        eligible_action_count=len(eligible),
        completed_action_count=completed,
        logged_action_count=logged,
    )


def compute_weekly_score(
    daily_scores: Mapping[date, Decimal],
    week_start: date,
    today_local: date,
) -> WeeklyScoreResult | None:
    """Mean of the week's defined daily scores.

    Days with no daily score (no eligible actions, or still in the future) are excluded
    from both numerator and denominator rather than counted as zero: a week during which
    a goal had not started yet should not drag its average down. Returns ``None`` when the
    week produced no scores at all.
    """
    week_dates = dates_in_week(week_start)
    present = [
        daily_scores[day] for day in week_dates if day in daily_scores and day <= today_local
    ]
    if not present:
        return None

    elapsed = sum(1 for day in week_dates if day <= today_local)
    total = sum(present, start=ZERO)
    return WeeklyScoreResult(
        week_start=week_start,
        score=quantize_score(total / Decimal(len(present))),
        days_with_data=len(present),
        days_elapsed=elapsed,
        perfect_days=sum(1 for value in present if value >= ONE),
    )


def current_streak(daily_scores: Mapping[date, Decimal], as_of: date) -> int:
    """Consecutive perfect (1.0) days ending at ``as_of``.

    Days with no score break the walk rather than resetting the count to zero, since an
    undefined day is not a failure.
    """
    streak = 0
    cursor = as_of
    while cursor in daily_scores:
        if daily_scores[cursor] < ONE:
            break
        streak += 1
        cursor -= timedelta(days=1)
    return streak


# --------------------------------------------------------------------------- #
# Persistence layer
# --------------------------------------------------------------------------- #


class ScoringService:
    """Loads snapshots, applies the pure formula, and persists metric rows.

    Everything here runs in the **caller's transaction**. Recomputation triggered by an
    action-log write therefore commits atomically with that write: there is no
    background job and no window in which a log exists without its metric.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.actions = ActionRepository(session)
        self.logs = ActionLogRepository(session)
        self.daily = DailyMetricRepository(session)
        self.weekly = WeeklyMetricRepository(session)
        self.versions = MetricVersionRepository(session)

    async def active_version(self) -> str:
        """The version to write new rows under.

        Read from `metric_versions` so an operator can bump the active version by data
        change; falls back to the constant this build implements.
        """
        row = await self.versions.get_active()
        return row.version if row is not None else CURRENT_ALGORITHM_VERSION

    async def load_action_snapshots(
        self, goal_id: uuid.UUID, user_id: uuid.UUID, target_date: date, tz: ZoneInfo
    ) -> list[ActionSnapshot]:
        actions = await self.actions.list_potentially_eligible(goal_id, user_id, target_date)
        return [ActionSnapshot.from_model(action, tz) for action in actions]

    async def recompute_daily(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        target_date: date,
        timezone_name: str,
        version: str | None = None,
        now: datetime | None = None,
    ) -> DailyScoreResult | None:
        """Recompute and persist one goal-day. Returns ``None`` if the score is undefined.

        When the score becomes undefined for a day that previously had a row (every
        eligible action has since been deleted), the stale row is **removed** rather than
        zeroed, preserving the "absence means not applicable" invariant.
        """
        algorithm_version = version or await self.active_version()
        tz = resolve_timezone(timezone_name)
        today_local = current_local_date(tz, now=now)

        snapshots = await self.load_action_snapshots(goal_id, user_id, target_date, tz)
        log_models = await self.logs.list_live_for_goal_date(goal_id, target_date, user_id)
        logs = [LogSnapshot.from_model(log) for log in log_models]

        result = compute_daily_score(snapshots, logs, target_date, today_local)

        existing = await self.daily.get_for_goal_date(
            goal_id, target_date, algorithm_version, user_id
        )

        if result is None:
            if existing is not None:
                await self.daily.delete_for_goal_date(
                    goal_id, target_date, algorithm_version, user_id
                )
            return None

        if existing is None:
            self.daily.add(
                DailyMetric(
                    user_id=user_id,
                    goal_id=goal_id,
                    metric_date=target_date,
                    score=result.score,
                    eligible_action_count=result.eligible_action_count,
                    completed_action_count=result.completed_action_count,
                    logged_action_count=result.logged_action_count,
                    scoring_algorithm_version=algorithm_version,
                    computed_at=datetime.now(UTC),
                )
            )
        else:
            # Same version, same day: refresh in place. A *different* version would have
            # missed the lookup above and inserted a new row, which is the point.
            existing.score = result.score
            existing.eligible_action_count = result.eligible_action_count
            existing.completed_action_count = result.completed_action_count
            existing.logged_action_count = result.logged_action_count
            existing.computed_at = datetime.now(UTC)

        await self.session.flush()
        return result

    async def recompute_weekly(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        target_date: date,
        timezone_name: str,
        version: str | None = None,
        now: datetime | None = None,
    ) -> WeeklyScoreResult | None:
        """Recompute and persist the ISO week containing ``target_date``."""
        algorithm_version = version or await self.active_version()
        tz = resolve_timezone(timezone_name)
        today_local = current_local_date(tz, now=now)
        start = week_start_for(target_date)
        end = start + timedelta(days=6)

        rows = await self.daily.list_for_goal_range(goal_id, start, end, algorithm_version, user_id)
        daily_scores = {row.metric_date: Decimal(row.score) for row in rows}
        result = compute_weekly_score(daily_scores, start, today_local)

        existing = await self.weekly.get_for_goal_week(goal_id, start, algorithm_version, user_id)

        if result is None:
            if existing is not None:
                await self.weekly.delete_for_goal_week(goal_id, start, algorithm_version, user_id)
            return None

        if existing is None:
            self.weekly.add(
                WeeklyMetric(
                    user_id=user_id,
                    goal_id=goal_id,
                    week_start_date=start,
                    score=result.score,
                    days_with_data=result.days_with_data,
                    days_elapsed=result.days_elapsed,
                    perfect_days=result.perfect_days,
                    scoring_algorithm_version=algorithm_version,
                    computed_at=datetime.now(UTC),
                )
            )
        else:
            existing.score = result.score
            existing.days_with_data = result.days_with_data
            existing.days_elapsed = result.days_elapsed
            existing.perfect_days = result.perfect_days
            existing.computed_at = datetime.now(UTC)

        await self.session.flush()
        return result

    async def recompute_for_date(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        target_date: date,
        timezone_name: str,
        version: str | None = None,
        now: datetime | None = None,
    ) -> DailyScoreResult | None:
        """Recompute the day and then its containing week. The standard entry point."""
        algorithm_version = version or await self.active_version()
        daily = await self.recompute_daily(
            goal_id=goal_id,
            user_id=user_id,
            target_date=target_date,
            timezone_name=timezone_name,
            version=algorithm_version,
            now=now,
        )
        await self.recompute_weekly(
            goal_id=goal_id,
            user_id=user_id,
            target_date=target_date,
            timezone_name=timezone_name,
            version=algorithm_version,
            now=now,
        )
        return daily

    async def recompute_range(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        start: date,
        end: date,
        timezone_name: str,
        version: str | None = None,
        now: datetime | None = None,
    ) -> int:
        """Backfill a date range. Used when bumping the algorithm version.

        Returns the number of days that produced a score.
        """
        algorithm_version = version or await self.active_version()
        written = 0
        cursor = start
        weeks: set[date] = set()
        while cursor <= end:
            result = await self.recompute_daily(
                goal_id=goal_id,
                user_id=user_id,
                target_date=cursor,
                timezone_name=timezone_name,
                version=algorithm_version,
                now=now,
            )
            if result is not None:
                written += 1
            weeks.add(week_start_for(cursor))
            cursor += timedelta(days=1)

        for week_start in sorted(weeks):
            await self.recompute_weekly(
                goal_id=goal_id,
                user_id=user_id,
                target_date=week_start,
                timezone_name=timezone_name,
                version=algorithm_version,
                now=now,
            )
        return written

    # ------------------------------------------------------------------ #
    # Reads
    # ------------------------------------------------------------------ #

    async def list_daily(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        start: date,
        end: date,
        version: str | None = None,
    ) -> Sequence[DailyMetric]:
        algorithm_version = version or await self.active_version()
        return await self.daily.list_for_goal_range(goal_id, start, end, algorithm_version, user_id)

    async def list_weekly(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        start: date,
        end: date,
        version: str | None = None,
    ) -> Sequence[WeeklyMetric]:
        algorithm_version = version or await self.active_version()
        return await self.weekly.list_for_goal_range(
            goal_id, week_start_for(start), end, algorithm_version, user_id
        )
