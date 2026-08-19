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
from enum import StrEnum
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
    #: Eligible actions with completion ratio 0 (explicit skip, or no log on an elapsed day).
    missed_action_count: int = 0
    #: Eligible actions with 0 < completion ratio < 1.
    partial_action_count: int = 0
    #: Unweighted credit-weighted mean of completion ratios over eligible actions. See
    #: METRICS CONTRACT §6 (Phase B) / `DailyMetric` docstring.
    completion_rate: Decimal = ZERO
    #: Momentum: Σ(2 * completion_ratio - 1) over eligible actions. See METRICS CONTRACT §5.
    daily_action_score: Decimal = ZERO


@dataclass(frozen=True, slots=True)
class WeeklyScoreResult:
    week_start: date
    score: Decimal
    days_with_data: int
    days_elapsed: int
    perfect_days: int


@dataclass(frozen=True, slots=True)
class WeeklyActionMetrics:
    """The new, unweighted weekly rollup (METRICS CONTRACT §7-8) — deliberately a
    separate result from :class:`WeeklyScoreResult`/:func:`compute_weekly_score`, which
    stays untouched. Sum-based, not an average of daily rates (Section 9 of the
    designer spec): each field is a straight sum of the corresponding
    :class:`DailyScoreResult` field across the week's days-with-data, except
    ``completion_rate``, which is the ratio of the summed credit to the summed eligible
    count.
    """

    week_start: date
    days_with_data: int
    eligible_action_count: int
    completed_action_count: int
    missed_action_count: int
    partial_action_count: int
    completion_rate: Decimal
    net_action_score: Decimal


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


def dates_in_range(start: date, end: date) -> list[date]:
    """Every local date from ``start`` to ``end`` inclusive. Empty if ``end < start``."""
    if end < start:
        return []
    return [start + timedelta(days=offset) for offset in range((end - start).days + 1)]


def dates_in_week(week_start: date) -> list[date]:
    return dates_in_range(week_start, week_start + timedelta(days=6))


def calendar_month_bounds(anchor: date) -> tuple[date, date]:
    """The first and last local calendar date of the month containing ``anchor``.

    METRICS CONTRACT §10 CALENDAR_MONTH mode. Correct for every month length (28-31
    days, including leap-year February) without a lookup table: rolls to the first day
    of the *next* month and steps back one day, so the month length falls out of
    ordinary date arithmetic rather than a special case.
    """
    start = anchor.replace(day=1)
    next_month_start = (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )
    return start, next_month_start - timedelta(days=1)


def goal_period_bounds(
    start_date: date, target_date: date | None, today_local: date
) -> tuple[date, date]:
    """A goal's own reporting window — METRICS CONTRACT §10 GOAL_PERIOD mode.

    An open-ended goal (``target_date is None``) uses ``today_local`` as a provisional
    end that simply grows as time passes, rather than a value that needs to be
    re-decided later. Deliberately never mixed with :func:`calendar_month_bounds` by any
    shared code path — a caller picks one mode explicitly (see `MonthlyMetrics.period_kind`).
    """
    end = target_date if target_date is not None else today_local
    return start_date, end


def weeks_in_range(start: date, end: date) -> list[date]:
    """ISO week-start (Monday) dates whose Monday falls within ``[start, end]``.

    METRICS CONTRACT §9: "an ISO week belongs to the calendar month containing its
    Monday" — generalized here to any period, not just a calendar month, so the same
    rule produces a goal-period's weekly breakdown too. A week straddling the boundary
    (e.g. Mon Jul 28 - Sun Aug 3) is attributed entirely to whichever side its Monday
    falls on; it is *not* split, and its own weekly numbers still cover its full 7 days
    (see `MonthlyMetrics`'s docstring for why that is the deliberate, documented choice
    rather than an inconsistency with the day-precise period totals).
    """
    if end < start:
        return []
    first_monday = week_start_for(start)
    if first_monday < start:
        first_monday += timedelta(days=7)
    weeks = []
    cursor = first_monday
    while cursor <= end:
        weeks.append(cursor)
        cursor += timedelta(days=7)
    return weeks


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
    missed = 0
    partial = 0
    #: Sum of raw (unweighted) completion ratios — the new metrics' shared building block.
    credit_sum = ZERO

    for action in eligible:
        log = by_action.get(action.id)
        ratio = ratio_for_action_on(action, log, target_date, today_local)
        if ratio is None:  # unreachable given the guard above; kept for total-function safety
            continue
        weight = Decimal(action.weight)
        total_weight += weight
        weighted_sum += weight * ratio
        credit_sum += ratio
        # COMPLETED / MISSED / PARTIAL exhaustively partition every eligible action here —
        # NOT_SCHEDULED actions never reach this loop at all (`eligible` already excludes
        # them). See METRICS CONTRACT §2-3, §11 (Phase B).
        if ratio >= ONE:
            completed += 1
        elif ratio <= ZERO:
            missed += 1
        else:
            partial += 1
        if log is not None:
            logged += 1

    if total_weight <= ZERO:
        return None

    eligible_count = len(eligible)

    return DailyScoreResult(
        score=quantize_score(weighted_sum / total_weight),
        eligible_action_count=eligible_count,
        completed_action_count=completed,
        logged_action_count=logged,
        missed_action_count=missed,
        partial_action_count=partial,
        completion_rate=quantize_score(credit_sum / Decimal(eligible_count)),
        daily_action_score=quantize_score(Decimal(2) * credit_sum - Decimal(eligible_count)),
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


@dataclass(frozen=True, slots=True)
class PeriodActionMetrics:
    """Sum-based goal-level rollup of the unweighted daily fields, over an arbitrary set
    of calendar dates — the general form behind :class:`WeeklyActionMetrics` and monthly
    aggregation alike (METRICS CONTRACT §7-10).

    Deliberately **not** an average of the daily `completion_rate` values — Section 9 of
    the designer spec requires ``sum(completed) / sum(eligible)`` so that a day with more
    eligible actions is weighted accordingly, rather than every day counting equally
    regardless of how much it actually asked of the user.
    """

    days_with_data: int
    eligible_action_count: int
    completed_action_count: int
    missed_action_count: int
    partial_action_count: int
    completion_rate: Decimal
    net_action_score: Decimal


def compute_period_action_metrics(
    daily_results: Mapping[date, DailyScoreResult],
    period_dates: Iterable[date],
    today_local: date,
) -> PeriodActionMetrics | None:
    """Sum the unweighted daily fields over ``period_dates`` (any set of calendar dates —
    a week, a calendar month, a goal's own period, ...).

    Only dates present in ``daily_results`` are summed; a date with no defined daily
    score (no eligible actions that day, or still in the future) is excluded from every
    sum, not counted as zero — same rule every other aggregation in this module follows.
    Returns ``None`` when nothing in ``period_dates`` has data at all.
    """
    present = [
        daily_results[day] for day in period_dates if day in daily_results and day <= today_local
    ]
    if not present:
        return None

    eligible_sum = sum(r.eligible_action_count for r in present)
    completed_sum = sum(r.completed_action_count for r in present)
    missed_sum = sum(r.missed_action_count for r in present)
    partial_sum = sum(r.partial_action_count for r in present)
    # Each day's `completion_rate` is already `credit_sum_d / eligible_d`; multiplying back
    # recovers that day's credit sum so the period can be combined as one sum-over-sum
    # ratio rather than an average of already-divided daily rates.
    credit_sum = sum((r.completion_rate * r.eligible_action_count for r in present), start=ZERO)
    net_action_score = sum((r.daily_action_score for r in present), start=ZERO)

    # `eligible_sum` is guaranteed > 0: every `r` in `present` came from a non-None
    # `compute_daily_score` result, which never returns with eligible_action_count == 0.
    return PeriodActionMetrics(
        days_with_data=len(present),
        eligible_action_count=eligible_sum,
        completed_action_count=completed_sum,
        missed_action_count=missed_sum,
        partial_action_count=partial_sum,
        completion_rate=quantize_score(credit_sum / Decimal(eligible_sum)),
        net_action_score=quantize_score(net_action_score),
    )


def compute_weekly_action_metrics(
    daily_results: Mapping[date, DailyScoreResult],
    week_start: date,
    today_local: date,
) -> WeeklyActionMetrics | None:
    """Sum-based weekly rollup of the new, unweighted daily fields — the one-week-wide
    case of :func:`compute_period_action_metrics`, kept as its own named function/result
    type since "the current week" is the unit every other part of this codebase (and the
    dashboard yet to be built) already reasons about.
    """
    period = compute_period_action_metrics(daily_results, dates_in_week(week_start), today_local)
    if period is None:
        return None
    return WeeklyActionMetrics(
        week_start=week_start,
        days_with_data=period.days_with_data,
        eligible_action_count=period.eligible_action_count,
        completed_action_count=period.completed_action_count,
        missed_action_count=period.missed_action_count,
        partial_action_count=period.partial_action_count,
        completion_rate=period.completion_rate,
        net_action_score=period.net_action_score,
    )


# --------------------------------------------------------------------------- #
# Action-level performance and period-over-period trend — METRICS CONTRACT §11-12, 18-20
#
# Deliberately period-agnostic: a week, a month, or any other window is just a
# `[period_start, period_end]` pair to these functions. Phase E calls them for one ISO
# week and its immediately preceding week; the same primitives serve monthly (Phase F)
# and ranking (Phase G) without any new eligibility/credit logic being written twice.
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class ActionPeriodMetrics:
    """One action's performance over an arbitrary date range — METRICS CONTRACT §11.

    Reuses `is_eligible` / `ratio_for_action_on`, the exact primitives that drive the
    daily engine, so an action's period performance is always consistent with its
    contribution to the goal's daily/weekly score — there is no second implementation
    of eligibility or completion credit to drift out of sync.
    """

    action_id: uuid.UUID
    eligible_days: int
    completed_days: int
    missed_days: int
    partial_days: int
    #: Credit-weighted mean of completion ratios over eligible days, in [0, 1].
    #: ``None`` only when ``eligible_days == 0`` — undefined, never a fabricated 0.
    completion_rate: Decimal | None
    #: Σ(2 * completion_ratio - 1) over eligible days. ``None`` iff `completion_rate` is.
    net_score: Decimal | None


def compute_action_period_metrics(
    action: ActionSnapshot,
    logs: Iterable[LogSnapshot],
    period_start: date,
    period_end: date,
    today_local: date,
) -> ActionPeriodMetrics:
    """One action's eligible/completed/missed/partial days and rate/score over a period.

    Walks the period day by day (cheap: at most a handful of weeks' worth of days for
    any caller in this codebase) applying `is_eligible` per day, so it transparently
    handles every eligibility edge case the daily engine already handles: an action that
    starts or is deactivated mid-period only contributes the days it was actually
    eligible on; a day outside `[action.start_date, action.end_date]` is NOT_SCHEDULED
    and never enters any count.

    Days after ``today_local`` are excluded entirely (a future day has no defined
    state), matching :func:`ratio_for_action_on`. Returns a result with `eligible_days
    == 0` and `completion_rate`/`net_score` both `None` when the action had no eligible
    day in the (already-elapsed portion of the) period at all — e.g. a not-yet-started
    action, or a period entirely in the future.
    """
    logs_by_date = {log.local_date: log for log in logs if log.action_id == action.id}

    eligible = 0
    completed = 0
    missed = 0
    partial = 0
    credit_sum = ZERO

    cursor = period_start
    last_day = min(period_end, today_local)
    while cursor <= last_day:
        if is_eligible(action, cursor):
            log = logs_by_date.get(cursor)
            ratio = ratio_for_action_on(action, log, cursor, today_local)
            if ratio is not None:  # always true here (cursor <= today_local); see above
                eligible += 1
                credit_sum += ratio
                if ratio >= ONE:
                    completed += 1
                elif ratio <= ZERO:
                    missed += 1
                else:
                    partial += 1
        cursor += timedelta(days=1)

    if eligible == 0:
        return ActionPeriodMetrics(
            action_id=action.id,
            eligible_days=0,
            completed_days=0,
            missed_days=0,
            partial_days=0,
            completion_rate=None,
            net_score=None,
        )

    return ActionPeriodMetrics(
        action_id=action.id,
        eligible_days=eligible,
        completed_days=completed,
        missed_days=missed,
        partial_days=partial,
        completion_rate=quantize_score(credit_sum / Decimal(eligible)),
        net_score=quantize_score(Decimal(2) * credit_sum - Decimal(eligible)),
    )


def _undefined_period_metrics(action_id: uuid.UUID) -> ActionPeriodMetrics:
    """An action with no presence at all in a period's coarse eligibility window — the
    same zero-eligible-days shape :func:`compute_action_period_metrics` itself returns
    when an action existed but never had an eligible day, so a caller comparing two
    periods never has to special-case "missing from this period" separately from
    "present but had zero eligible days".
    """
    return ActionPeriodMetrics(
        action_id=action_id,
        eligible_days=0,
        completed_days=0,
        missed_days=0,
        partial_days=0,
        completion_rate=None,
        net_score=None,
    )


#: Percentage-point deltas are quantised to 2dp — one order finer than the underlying
#: 4dp ratio, since a ratio's 4th decimal place is already a 0.01 percentage point.
PP_PRECISION = Decimal("0.01")

#: METRICS CONTRACT D5 (Phase B): the default improving/declining classification band,
#: flagged there as a proposed default rather than a settled product decision.
TREND_IMPROVING_DECLINING_THRESHOLD_PP = Decimal("5")


@dataclass(frozen=True, slots=True)
class TrendResult:
    """A percentage-point comparison between two periods — METRICS CONTRACT §12, 18-19.

    `delta_pp` is always in **percentage-point** units (already multiplied by 100), so
    a value of ``Decimal("14.00")`` means "+14 percentage points" — never a relative
    percentage, and never combined with `current_rate`/`previous_rate` (which stay in
    [0, 1] ratio units) without that conversion.
    """

    current_rate: Decimal | None
    previous_rate: Decimal | None
    #: `None` whenever either side is undefined — a trend is never fabricated from a
    #: missing comparison (see `direction` for why).
    delta_pp: Decimal | None
    #: "improving" | "declining" | "stable" | "insufficient_data" | "new"
    direction: str


def compute_trend(current_rate: Decimal | None, previous_rate: Decimal | None) -> TrendResult:
    """Percentage-point trend between a current and a previous period's rate.

    * ``current_rate is None`` (the current period itself has no eligible actions, or is
      entirely in the future) -> ``"insufficient_data"``: there is nothing to report a
      trend *about*, regardless of what the previous period looked like.
    * ``previous_rate is None`` (no previous period existed, or it had zero eligible
      actions) -> ``"new"``: the current figure stands on its own; comparing it to
      nothing would fabricate a trend the way subtracting an assumed 0% would.
    * Otherwise the delta is `current - previous`, in percentage points, classified
      against ``±TREND_IMPROVING_DECLINING_THRESHOLD_PP``.
    """
    if current_rate is None:
        return TrendResult(current_rate, previous_rate, None, "insufficient_data")
    if previous_rate is None:
        return TrendResult(current_rate, previous_rate, None, "new")

    delta = ((current_rate - previous_rate) * Decimal(100)).quantize(
        PP_PRECISION, rounding=ROUND_HALF_UP
    )
    if delta >= TREND_IMPROVING_DECLINING_THRESHOLD_PP:
        direction = "improving"
    elif delta <= -TREND_IMPROVING_DECLINING_THRESHOLD_PP:
        direction = "declining"
    else:
        direction = "stable"
    return TrendResult(current_rate, previous_rate, delta, direction)


# --------------------------------------------------------------------------- #
# Action-level classification and ranking — METRICS CONTRACT §11-17, Phase G
#
# Deterministic only: no LLM, no natural-language output. This is the "Evidence" layer
# (Section 23) an AI interpretation phase would later narrate over — it never narrates
# anything itself.
# --------------------------------------------------------------------------- #


class ActionTrendClassification(StrEnum):
    """The four states Phase G's contract defines — never a fifth, never a guess.

    Never persisted to the database (there is no `pg_enum` binding here, unlike
    `app/models/enums.py`'s enums): this is a value computed fresh on every read, from
    whatever `action_logs` currently say, so it can never go stale the way a stored
    classification could.
    """

    IMPROVING = "IMPROVING"
    DECLINING = "DECLINING"
    STABLE = "STABLE"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


@dataclass(frozen=True, slots=True)
class ActionTrendReport:
    """One action's deterministic analytics over a current/previous period pair —
    METRICS CONTRACT §11-15.

    Every field Phase G's contract asks for is already on `current`/`previous`
    (`ActionPeriodMetrics`, from Phase E): "current period completion" is
    `current.completion_rate`, "previous period completion" is
    `previous.completion_rate`, "net score"/"eligible count"/"completed count"/"missed
    count" are `current.net_score`/`eligible_days`/`completed_days`/`missed_days`. This
    type only adds what neither of those already has: the percentage-point delta and the
    classification derived from it.
    """

    action_id: uuid.UUID
    current: ActionPeriodMetrics
    previous: ActionPeriodMetrics
    #: `current.completion_rate - previous.completion_rate`, in percentage points.
    #: `None` exactly when `classification is INSUFFICIENT_DATA`.
    delta_pp: Decimal | None
    classification: ActionTrendClassification


def classify_action_trend(
    action_id: uuid.UUID,
    current: ActionPeriodMetrics,
    previous: ActionPeriodMetrics,
) -> ActionTrendReport:
    """Classify one action's trend from its current and previous period metrics.

    Reuses :func:`compute_trend` verbatim — the same ``±TREND_IMPROVING_DECLINING_THRESHOLD_PP``
    (5 percentage points) band already documented there under METRICS CONTRACT D5
    (Phase B), flagged there as a proposed default. **No new threshold is introduced
    here.** If that band is ever revisited, both the goal-level weekly trend (Phase E)
    and this action-level classification move together automatically, because both call
    the same function.

    Phase G's contract has exactly four output states, not `compute_trend`'s five:
    ``"new"`` (no previous period at all) and ``"insufficient_data"`` (no current
    period) are both collapsed to :attr:`ActionTrendClassification.INSUFFICIENT_DATA`
    here — from this function's caller's point of view, "this action is brand new" and
    "this action has no current data" are the same instruction: *do not guess a trend*.
    """
    trend = compute_trend(current.completion_rate, previous.completion_rate)
    return ActionTrendReport(
        action_id=action_id,
        current=current,
        previous=previous,
        delta_pp=trend.delta_pp,
        classification=classification_from_trend(trend),
    )


_TREND_DIRECTION_TO_CLASSIFICATION: dict[str, ActionTrendClassification] = {
    "improving": ActionTrendClassification.IMPROVING,
    "declining": ActionTrendClassification.DECLINING,
    "stable": ActionTrendClassification.STABLE,
    # "new" and "insufficient_data" both fall through to the dict's `.get(..., default)`
    # below, landing on INSUFFICIENT_DATA — deliberately not listed explicitly here, so
    # that adding a hypothetical new `compute_trend` direction in the future fails safe
    # (INSUFFICIENT_DATA) rather than silently mis-classifying it as a trend.
}


def classification_from_trend(trend: TrendResult) -> ActionTrendClassification:
    """Map a `TrendResult.direction` (`compute_trend`'s five states) onto Phase G's
    four-state contract. Public (unlike the dict above) so callers outside this module —
    e.g. the Phase H dashboard, labelling a week's or a month's trend the same way an
    action's is labelled — reuse the exact same mapping rather than re-deriving it.
    """
    return _TREND_DIRECTION_TO_CLASSIFICATION.get(
        trend.direction, ActionTrendClassification.INSUFFICIENT_DATA
    )


@dataclass(frozen=True, slots=True)
class RankableAction:
    """The minimal identity a strongest/weakest ranking needs: the action's own id (for
    unambiguous identification) and title (the final tie-break, METRICS CONTRACT §16-17),
    paired with its already-computed period metrics."""

    action_id: uuid.UUID
    title: str
    metrics: ActionPeriodMetrics


@dataclass(frozen=True, slots=True)
class _ScoredCandidate:
    """`RankableAction` with its `Decimal | None` fields narrowed to plain `Decimal` —
    exists only so the ranking functions' sort keys are trivially well-typed, without
    scattering `assert rate is not None` through them."""

    rate: Decimal
    net_score: Decimal
    title_key: str
    action: RankableAction


def _scored_candidates(candidates: Iterable[RankableAction]) -> list[_ScoredCandidate]:
    """Actions with at least one eligible day in the period, i.e. exactly the actions
    for which `ActionPeriodMetrics.completion_rate`/`net_score` are defined (not `None`)
    — see that class's docstring. An action with zero eligible days (not yet started,
    already ended, entirely deactivated, ...) is excluded from ranking altogether: it
    has nothing to be measured *as* strong or weak, so it is neither.
    """
    scored: list[_ScoredCandidate] = []
    for candidate in candidates:
        if candidate.metrics.eligible_days == 0:
            continue
        rate = candidate.metrics.completion_rate
        net_score = candidate.metrics.net_score
        if rate is None or net_score is None:
            continue  # unreachable given eligible_days > 0; kept for total-function safety
        scored.append(
            _ScoredCandidate(
                rate=rate,
                net_score=net_score,
                title_key=candidate.title.casefold(),
                action=candidate,
            )
        )
    return scored


def strongest_action(candidates: Iterable[RankableAction]) -> RankableAction | None:
    """METRICS CONTRACT §16: the action with the highest `completion_rate` among those
    with any eligible day in the period. Ties broken by higher `net_score`, then by
    alphabetically-first title (a determinism guarantee, not a ranking signal — the
    title tie-break is always ascending, for both `strongest_action` and
    `weakest_action` alike). `None` when no action had any eligible day at all — never a
    fabricated "winner" picked from nothing.
    """
    scored = _scored_candidates(candidates)
    if not scored:
        return None
    best = min(scored, key=lambda s: (-s.rate, -s.net_score, s.title_key))
    return best.action


def weakest_action(candidates: Iterable[RankableAction]) -> RankableAction | None:
    """METRICS CONTRACT §17: the mirror of :func:`strongest_action` — lowest
    `completion_rate`, ties broken by lower `net_score`, then alphabetically-first title.
    """
    scored = _scored_candidates(candidates)
    if not scored:
        return None
    worst = min(scored, key=lambda s: (s.rate, s.net_score, s.title_key))
    return worst.action


@dataclass(frozen=True, slots=True)
class ActionAnalyticsReport:
    """The full Phase G deliverable for one goal: every action's deterministic trend
    classification, plus the deterministically-ranked strongest/weakest action, for one
    current-period-vs-previous-comparable-period comparison (METRICS CONTRACT §20: the
    previous period is the immediately preceding, non-overlapping window of the same
    length). No natural-language explanation is produced — that is a later phase's job,
    over this report as evidence (Section 22/23).
    """

    period_start: date
    period_end: date
    previous_period_start: date
    previous_period_end: date
    #: One entry per action that was potentially eligible in either period, ordered by
    #: title for a stable, reproducible listing (not a ranking — see `strongest`/`weakest`
    #: for that).
    actions: list[ActionTrendReport]
    strongest: RankableAction | None
    weakest: RankableAction | None


# --------------------------------------------------------------------------- #
# Monthly / period reporting — METRICS CONTRACT §9-10, Phase F
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class MonthlyMetrics:
    """A goal's rollup over a calendar month or a goal's own period — never both at once.

    Computed on read from already-persisted `DailyMetric`/`WeeklyMetric` rows; there is
    no `monthly_metrics` table (METRICS CONTRACT Phase C/D6) — a month is a grouping of
    already-scored days, not a new source of truth, so storing it would only add a
    second place for the same numbers to drift out of sync.

    ``period_kind`` records which of the two period definitions produced this result:

    * ``"calendar_month"`` — the calendar month containing some anchor date,
      ``[1st, last day]`` in the user's local calendar (see :func:`calendar_month_bounds`).
    * ``"goal_period"`` — the goal's own ``[start_date, target_date or today]`` window
      (see :func:`goal_period_bounds`), for a goal whose reporting period is not a
      calendar month.

    The two are **never silently mixed**: nothing in this module infers one from the
    other or falls back from one to the other, and every result carries `period_start`/
    `period_end` explicitly so a caller never has to guess which convention was used.

    ``totals`` is day-precise: it sums exactly the days in ``[period_start, period_end]``,
    no more, no less, and is ``None`` when the whole period had zero eligible actions
    (nothing scored yet, a not-yet-started goal, or a period entirely in the future) —
    the same "absence is not failure" rule every other aggregate in this module follows.

    ``weekly_breakdown`` is deliberately **not** day-clipped to the period the way
    `totals` is: each entry is one real ISO week's own full-week numbers (whichever
    already-persisted `WeeklyMetric` row exists for it), attributed to this period
    because its Monday falls inside `[period_start, period_end]` (`weeks_in_range`). A
    week straddling the boundary — e.g. the last week of July running into August —
    therefore shows numbers for all 7 of its days, a few of which may fall in the
    *next* period, when it is listed under July. This is a deliberate, documented
    choice (Section 9's week definition: a "week row" always means one real week, the
    same one the weekly dashboard would show), not an inconsistency with `totals` above.
    A week with no persisted `WeeklyMetric` row (nothing eligible that week, or not yet
    backfilled — see `WeeklyMetric`'s docstring) appears with `None` in its place, never
    a fabricated zero.
    """

    period_kind: str
    period_start: date
    period_end: date
    totals: PeriodActionMetrics | None
    weekly_breakdown: list[tuple[date, WeeklyActionMetrics | None]]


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


def daily_result_from_row(row: DailyMetric) -> DailyScoreResult | None:
    """Rehydrate a persisted `DailyMetric` row into a `DailyScoreResult`, for weekly and
    monthly aggregation alike (used by both `ScoringService` and `MetricsService`).

    Returns ``None`` when the row predates the new fields and has not yet been
    backfilled (see `DailyMetric`'s docstring, and `ScoringService.recompute_range`) —
    such a day is excluded from any period's new sums entirely, the same "absence, not a
    fabricated zero" treatment every other undefined day already gets.
    """
    if (
        row.missed_action_count is None
        or row.partial_action_count is None
        or row.completion_rate is None
        or row.daily_action_score is None
    ):
        return None
    return DailyScoreResult(
        score=Decimal(row.score),
        eligible_action_count=row.eligible_action_count,
        completed_action_count=row.completed_action_count,
        logged_action_count=row.logged_action_count,
        missed_action_count=row.missed_action_count,
        partial_action_count=row.partial_action_count,
        completion_rate=Decimal(row.completion_rate),
        daily_action_score=Decimal(row.daily_action_score),
    )


def weekly_action_metrics_from_row(row: WeeklyMetric) -> WeeklyActionMetrics | None:
    """Rehydrate a persisted `WeeklyMetric` row into a `WeeklyActionMetrics`, for reuse
    as a monthly report's weekly-breakdown entry (`MetricsService.monthly_report`).

    Mirrors :func:`daily_result_from_row`'s "not yet backfilled -> None" rule: a week
    whose row predates the new fields is excluded from the breakdown (shown as `None`),
    never presented with a fabricated zero.
    """
    if (
        row.eligible_action_count is None
        or row.completed_action_count is None
        or row.missed_action_count is None
        or row.partial_action_count is None
        or row.completion_rate is None
        or row.net_action_score is None
    ):
        return None
    return WeeklyActionMetrics(
        week_start=row.week_start_date,
        days_with_data=row.days_with_data,
        eligible_action_count=row.eligible_action_count,
        completed_action_count=row.completed_action_count,
        missed_action_count=row.missed_action_count,
        partial_action_count=row.partial_action_count,
        completion_rate=Decimal(row.completion_rate),
        net_action_score=Decimal(row.net_action_score),
    )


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
                    missed_action_count=result.missed_action_count,
                    partial_action_count=result.partial_action_count,
                    completion_rate=result.completion_rate,
                    daily_action_score=result.daily_action_score,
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
            existing.missed_action_count = result.missed_action_count
            existing.partial_action_count = result.partial_action_count
            existing.completion_rate = result.completion_rate
            existing.daily_action_score = result.daily_action_score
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

        # Only days already backfilled with the new daily fields contribute to the new
        # weekly sums (see `daily_result_from_row`) — an un-backfilled day is excluded,
        # not counted as zero, same as any other "no data" day.
        daily_results = {
            row.metric_date: parsed_row
            for row in rows
            if (parsed_row := daily_result_from_row(row)) is not None
        }
        action_metrics = compute_weekly_action_metrics(daily_results, start, today_local)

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
                    eligible_action_count=(
                        action_metrics.eligible_action_count if action_metrics else None
                    ),
                    completed_action_count=(
                        action_metrics.completed_action_count if action_metrics else None
                    ),
                    missed_action_count=(
                        action_metrics.missed_action_count if action_metrics else None
                    ),
                    partial_action_count=(
                        action_metrics.partial_action_count if action_metrics else None
                    ),
                    completion_rate=action_metrics.completion_rate if action_metrics else None,
                    net_action_score=(action_metrics.net_action_score if action_metrics else None),
                    scoring_algorithm_version=algorithm_version,
                    computed_at=datetime.now(UTC),
                )
            )
        else:
            existing.score = result.score
            existing.days_with_data = result.days_with_data
            existing.days_elapsed = result.days_elapsed
            existing.perfect_days = result.perfect_days
            existing.eligible_action_count = (
                action_metrics.eligible_action_count if action_metrics else None
            )
            existing.completed_action_count = (
                action_metrics.completed_action_count if action_metrics else None
            )
            existing.missed_action_count = (
                action_metrics.missed_action_count if action_metrics else None
            )
            existing.partial_action_count = (
                action_metrics.partial_action_count if action_metrics else None
            )
            existing.completion_rate = action_metrics.completion_rate if action_metrics else None
            existing.net_action_score = action_metrics.net_action_score if action_metrics else None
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

    async def action_period_breakdown(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        period_start: date,
        period_end: date,
        timezone_name: str,
        now: datetime | None = None,
    ) -> list[ActionPeriodMetrics]:
        """Per-action performance for every action that could have contributed a day to
        ``[period_start, period_end]`` — METRICS CONTRACT §11.

        Read-only: nothing here is persisted. Per-action rollups are cheap enough to
        compute on demand from `action_logs` for any period this codebase actually
        queries (a week, a month), so a new table would only add a second place for the
        same numbers to drift out of sync with the daily engine — see METRICS CONTRACT
        Phase C/D6. `weekly_action_breakdown` is a one-week-wide convenience wrapper
        around this.

        Actions with zero eligible days in the period (not yet started, already ended,
        deactivated throughout, ...) are still included, with `eligible_days == 0` and
        `completion_rate`/`net_score` both `None` — surfaced as "not scheduled here",
        not silently dropped from the list.
        """
        tz = resolve_timezone(timezone_name)
        today_local = current_local_date(tz, now=now)

        actions = await self.actions.list_potentially_eligible_in_range(
            goal_id, user_id, period_start, period_end
        )
        if not actions:
            return []

        action_ids = [action.id for action in actions]
        log_models = await self.logs.list_live_for_actions_range(
            action_ids, period_start, period_end, user_id
        )
        logs_by_action: dict[uuid.UUID, list[LogSnapshot]] = {}
        for log_model in log_models:
            snapshot = LogSnapshot.from_model(log_model)
            logs_by_action.setdefault(snapshot.action_id, []).append(snapshot)

        return [
            compute_action_period_metrics(
                ActionSnapshot.from_model(action, tz),
                logs_by_action.get(action.id, []),
                period_start,
                period_end,
                today_local,
            )
            for action in actions
        ]

    async def weekly_action_breakdown(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        week_start: date,
        timezone_name: str,
        now: datetime | None = None,
    ) -> list[ActionPeriodMetrics]:
        """Per-action performance for one ISO week (Monday-anchored)."""
        return await self.action_period_breakdown(
            goal_id=goal_id,
            user_id=user_id,
            period_start=week_start,
            period_end=week_start + timedelta(days=6),
            timezone_name=timezone_name,
            now=now,
        )

    async def action_trend_report(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        period_start: date,
        period_end: date,
        timezone_name: str,
        now: datetime | None = None,
    ) -> ActionAnalyticsReport:
        """Deterministic per-action trend classification and strongest/weakest ranking
        for one goal — METRICS CONTRACT §11-20, Phase G.

        The "previous comparable period" is the immediately preceding, non-overlapping
        window of the same length as ``[period_start, period_end]`` (§20) — e.g. a
        7-day current period compares against the 7 days immediately before it,
        regardless of what grain the caller is using (week, month, or any other range;
        :meth:`weekly_action_trend_report` is the week-scoped convenience wrapper).

        Every action potentially eligible in *either* period is included, even one with
        zero eligible days in one of them (a brand-new action has zero eligible days in
        the previous period; a retired one may have zero in the current one) — such an
        action is classified :attr:`ActionTrendClassification.INSUFFICIENT_DATA` rather
        than being silently dropped from the report.
        """
        period_length = (period_end - period_start).days + 1
        previous_end = period_start - timedelta(days=1)
        previous_start = previous_end - timedelta(days=period_length - 1)

        # One coarse query across the full current+previous span, purely for titles —
        # `action_period_breakdown` below is the authoritative source of every action's
        # actual per-period metrics; this never duplicates that eligibility logic.
        titled_actions = await self.actions.list_potentially_eligible_in_range(
            goal_id, user_id, previous_start, period_end
        )
        titles = {action.id: action.title for action in titled_actions}

        current = await self.action_period_breakdown(
            goal_id=goal_id,
            user_id=user_id,
            period_start=period_start,
            period_end=period_end,
            timezone_name=timezone_name,
            now=now,
        )
        previous = await self.action_period_breakdown(
            goal_id=goal_id,
            user_id=user_id,
            period_start=previous_start,
            period_end=previous_end,
            timezone_name=timezone_name,
            now=now,
        )
        current_by_id = {m.action_id: m for m in current}
        previous_by_id = {m.action_id: m for m in previous}
        all_action_ids = set(current_by_id) | set(previous_by_id)

        reports: list[ActionTrendReport] = []
        rankable: list[RankableAction] = []
        for action_id in all_action_ids:
            current_metrics = current_by_id.get(action_id) or _undefined_period_metrics(action_id)
            previous_metrics = previous_by_id.get(action_id) or _undefined_period_metrics(action_id)
            reports.append(classify_action_trend(action_id, current_metrics, previous_metrics))
            rankable.append(
                RankableAction(
                    action_id=action_id,
                    title=titles.get(action_id, ""),
                    metrics=current_metrics,
                )
            )

        reports.sort(key=lambda r: titles.get(r.action_id, "").casefold())

        return ActionAnalyticsReport(
            period_start=period_start,
            period_end=period_end,
            previous_period_start=previous_start,
            previous_period_end=previous_end,
            actions=reports,
            strongest=strongest_action(rankable),
            weakest=weakest_action(rankable),
        )

    async def weekly_action_trend_report(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        week_start: date,
        timezone_name: str,
        now: datetime | None = None,
    ) -> ActionAnalyticsReport:
        """`action_trend_report` for one ISO week (Monday-anchored) against the week
        immediately before it."""
        return await self.action_trend_report(
            goal_id=goal_id,
            user_id=user_id,
            period_start=week_start,
            period_end=week_start + timedelta(days=6),
            timezone_name=timezone_name,
            now=now,
        )
