"""Phase E — weekly aggregation: per-action period performance and period-over-period
trend.

Pure-layer tests, no database, no clock — mirrors `test_scoring_service.py`'s style.
`compute_action_period_metrics` and `compute_trend` are period-agnostic (they take an
explicit `[period_start, period_end]` and two already-computed rates respectively), so
these tests exercise them directly at unit granularity and then compose them into
week-shaped scenarios to prove the whole weekly-aggregation story end to end:
explicit Monday-anchored week boundaries, action counts aggregated rather than daily
percentages averaged, missing days, no-eligible-actions weeks, goals/actions created
mid-week, deactivated actions, not-scheduled actions, and week-over-week comparison.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

from app.models.enums import ActionLogStatus
from app.services.scoring_service import (
    ActionPeriodMetrics,
    ActionSnapshot,
    LogSnapshot,
    TrendResult,
    compute_action_period_metrics,
    compute_trend,
    week_start_for,
)

TODAY = date(2026, 3, 15)  # a Sunday
WEEK_START = date(2026, 3, 9)  # the Monday of TODAY's ISO week
WEEK_END = WEEK_START + timedelta(days=6)  # Sunday


def make_action(
    *,
    weight: str = "1.00",
    start_date: date | None = None,
    end_date: date | None = None,
    target_quantity: str | None = None,
    deleted_on: date | None = None,
    deactivated_on: date | None = None,
) -> ActionSnapshot:
    return ActionSnapshot(
        id=uuid.uuid4(),
        weight=Decimal(weight),
        start_date=start_date or date(2026, 1, 1),
        end_date=end_date,
        target_quantity=Decimal(target_quantity) if target_quantity else None,
        deleted_on=deleted_on,
        deactivated_on=deactivated_on,
    )


def log_for(
    action: ActionSnapshot,
    *,
    on: date,
    status: ActionLogStatus = ActionLogStatus.COMPLETED,
    quantity: str | None = None,
) -> LogSnapshot:
    return LogSnapshot(
        action_id=action.id,
        local_date=on,
        status=status,
        quantity=Decimal(quantity) if quantity else None,
    )


# --------------------------------------------------------------------------- #
# Explicit week boundaries (Monday-anchored ISO week) — reused, not re-derived
# --------------------------------------------------------------------------- #


def test_week_boundaries_are_monday_anchored() -> None:
    assert week_start_for(TODAY) == WEEK_START  # Sunday -> the Monday that started it
    assert WEEK_END == TODAY
    assert (WEEK_END - WEEK_START).days == 6  # inclusive 7-day window


# --------------------------------------------------------------------------- #
# compute_action_period_metrics — the per-action engine
# --------------------------------------------------------------------------- #


def test_full_week_of_completions() -> None:
    action = make_action(start_date=date(2026, 1, 1))
    logs = [log_for(action, on=WEEK_START + timedelta(days=i)) for i in range(7)]
    result = compute_action_period_metrics(action, logs, WEEK_START, WEEK_END, TODAY)
    assert result.eligible_days == 7
    assert result.completed_days == 7
    assert result.missed_days == 0
    assert result.partial_days == 0
    assert result.completion_rate == Decimal("1.0000")
    assert result.net_score == Decimal("7.0000")


def test_missing_days_count_as_missed_once_elapsed() -> None:
    """4 logged, 3 days simply never logged: the week has elapsed (TODAY = Sunday), so
    the 3 missing days count as missed, not as absent from the denominator."""
    action = make_action(start_date=date(2026, 1, 1))
    logs = [log_for(action, on=WEEK_START + timedelta(days=i)) for i in range(4)]
    result = compute_action_period_metrics(action, logs, WEEK_START, WEEK_END, TODAY)
    assert result.eligible_days == 7
    assert result.completed_days == 4
    assert result.missed_days == 3
    assert result.completion_rate == Decimal("0.5714")  # 4/7
    assert result.net_score == Decimal("1.0000")  # 2*4 - 7


def test_no_eligible_actions_in_period_is_undefined_not_zero() -> None:
    """An action that starts after the whole period ends: no eligible days at all."""
    action = make_action(start_date=date(2026, 6, 1))
    result = compute_action_period_metrics(action, [], WEEK_START, WEEK_END, TODAY)
    assert result.eligible_days == 0
    assert result.completed_days == 0
    assert result.missed_days == 0
    assert result.partial_days == 0
    assert result.completion_rate is None
    assert result.net_score is None


def test_action_created_mid_week_only_counts_days_from_its_start() -> None:
    """An action started Thursday of this week: Mon-Wed are NOT_SCHEDULED, never counted
    as missed."""
    thursday = WEEK_START + timedelta(days=3)
    action = make_action(start_date=thursday)
    logs = [log_for(action, on=thursday), log_for(action, on=thursday + timedelta(days=1))]
    result = compute_action_period_metrics(action, logs, WEEK_START, WEEK_END, TODAY)
    # Only Thu, Fri, Sat, Sun are eligible (4 days), not the full 7.
    assert result.eligible_days == 4
    assert result.completed_days == 2
    assert result.missed_days == 2  # Sat, Sun unlogged
    assert result.completion_rate == Decimal("0.5000")  # 2/4


def test_newly_created_goal_has_no_history_before_the_action_existed() -> None:
    """A goal (and its only action) created on Wednesday of this week: Mon/Tue are
    NOT_SCHEDULED for the whole goal, not a 0% start."""
    wednesday = WEEK_START + timedelta(days=2)
    action = make_action(start_date=wednesday)
    logs = [log_for(action, on=wednesday + timedelta(days=i)) for i in range(5)]  # Wed-Sun
    result = compute_action_period_metrics(action, logs, WEEK_START, WEEK_END, TODAY)
    assert result.eligible_days == 5  # Wed..Sun only
    assert result.completed_days == 5
    assert result.completion_rate == Decimal("1.0000")


def test_deactivated_action_stops_counting_from_its_deactivation_date() -> None:
    """Deactivated Friday: Mon-Thu are eligible, Fri onward is NOT_SCHEDULED — the
    deactivation must not retroactively erase Mon-Thu, nor count Fri-Sun as missed."""
    friday = WEEK_START + timedelta(days=4)
    action = make_action(start_date=date(2026, 1, 1), deactivated_on=friday)
    logs = [log_for(action, on=WEEK_START + timedelta(days=i)) for i in range(4)]  # Mon-Thu
    result = compute_action_period_metrics(action, logs, WEEK_START, WEEK_END, TODAY)
    assert result.eligible_days == 4  # Mon-Thu only; Fri/Sat/Sun excluded, not missed
    assert result.completed_days == 4
    assert result.missed_days == 0
    assert result.completion_rate == Decimal("1.0000")


def test_end_dated_action_is_not_scheduled_after_its_end_date() -> None:
    wednesday = WEEK_START + timedelta(days=2)
    action = make_action(start_date=date(2026, 1, 1), end_date=wednesday)
    result = compute_action_period_metrics(action, [], WEEK_START, WEEK_END, TODAY)
    assert result.eligible_days == 3  # Mon, Tue, Wed
    assert result.missed_days == 3  # unlogged and elapsed


def test_soft_deleted_action_is_not_scheduled_from_deletion_onward() -> None:
    tuesday = WEEK_START + timedelta(days=1)
    action = make_action(start_date=date(2026, 1, 1), deleted_on=tuesday)
    result = compute_action_period_metrics(action, [], WEEK_START, WEEK_END, TODAY)
    assert result.eligible_days == 1  # Monday only
    assert result.missed_days == 1


def test_partial_credit_contributes_to_period_completion_rate() -> None:
    action = make_action(start_date=date(2026, 1, 1), target_quantity="10")
    logs = [
        log_for(action, on=WEEK_START, status=ActionLogStatus.COMPLETED),
        log_for(
            action, on=WEEK_START + timedelta(days=1), status=ActionLogStatus.PARTIAL, quantity="5"
        ),
        log_for(action, on=WEEK_START + timedelta(days=2), status=ActionLogStatus.SKIPPED),
    ]
    result = compute_action_period_metrics(
        action, logs, WEEK_START, WEEK_START + timedelta(days=2), TODAY
    )
    assert result.eligible_days == 3
    assert result.completed_days == 1
    assert result.partial_days == 1
    assert result.missed_days == 1
    assert result.completion_rate == Decimal("0.5000")  # (1 + 0.5 + 0) / 3


def test_future_week_is_entirely_undefined() -> None:
    """A week that has not started yet in the user's local time: no defined day at all."""
    action = make_action(start_date=date(2026, 1, 1))
    future_start = TODAY + timedelta(days=1)
    future_end = future_start + timedelta(days=6)
    result = compute_action_period_metrics(action, [], future_start, future_end, TODAY)
    assert result.eligible_days == 0
    assert result.completion_rate is None


def test_period_partially_in_the_future_only_scores_the_elapsed_part() -> None:
    """The current, still-in-progress week: only Mon..TODAY count, not the rest of the
    week that hasn't happened yet."""
    wednesday = WEEK_START + timedelta(days=2)
    action = make_action(start_date=date(2026, 1, 1))
    logs = [log_for(action, on=WEEK_START + timedelta(days=i)) for i in range(3)]  # Mon-Wed
    result = compute_action_period_metrics(
        action, logs, WEEK_START, WEEK_END, today_local=wednesday
    )
    assert result.eligible_days == 3  # only Mon, Tue, Wed have arrived
    assert result.completed_days == 3
    assert result.completion_rate == Decimal("1.0000")


def test_logs_outside_the_action_are_ignored() -> None:
    """`compute_action_period_metrics` filters logs to the given action, defensively —
    a caller that accidentally hands it another action's logs must not see them."""
    action = make_action(start_date=date(2026, 1, 1))
    other = make_action(start_date=date(2026, 1, 1))
    logs = [log_for(other, on=WEEK_START)]  # belongs to a different action entirely
    result = compute_action_period_metrics(action, logs, WEEK_START, WEEK_START, TODAY)
    assert result.eligible_days == 1
    assert result.missed_days == 1  # action's own day is unlogged -> missed
    assert result.completed_days == 0


# --------------------------------------------------------------------------- #
# compute_trend — percentage-point comparison, METRICS CONTRACT §18-19
# --------------------------------------------------------------------------- #


def test_trend_required_verification_64_to_78_is_plus_14_percentage_points() -> None:
    result = compute_trend(Decimal("0.78"), Decimal("0.64"))
    assert result.delta_pp == Decimal("14.00")
    assert result.direction == "improving"


def test_trend_never_labelled_as_a_relative_percentage() -> None:
    """The required distinction: +14pp, not +21.9% relative — this module only ever
    produces the percentage-point figure; a relative figure is a separate calculation
    the caller must compute and label differently, never conflated with `delta_pp`."""
    result = compute_trend(Decimal("0.78"), Decimal("0.64"))
    relative = (Decimal("0.78") - Decimal("0.64")) / Decimal("0.64") * 100
    assert result.delta_pp != relative.quantize(Decimal("0.01"))


def test_trend_no_previous_period_is_labelled_new_not_zero() -> None:
    result = compute_trend(Decimal("0.90"), None)
    assert result.delta_pp is None
    assert result.direction == "new"


def test_trend_no_current_period_is_insufficient_data() -> None:
    result = compute_trend(None, Decimal("0.50"))
    assert result.delta_pp is None
    assert result.direction == "insufficient_data"


def test_trend_both_undefined_is_insufficient_data() -> None:
    result = compute_trend(None, None)
    assert result.delta_pp is None
    assert result.direction == "insufficient_data"


def test_trend_zero_previous_rate_is_a_real_comparison_not_undefined() -> None:
    """A previous rate of exactly 0% is defined data (the goal existed and scored 0),
    unlike a previous *period* that didn't exist at all — those are different things."""
    result = compute_trend(Decimal("0.30"), Decimal("0.00"))
    assert result.delta_pp == Decimal("30.00")
    assert result.direction == "improving"


def test_trend_classification_boundaries() -> None:
    # Exactly +5pp and -5pp are the inclusive boundary of "improving"/"declining".
    assert compute_trend(Decimal("0.55"), Decimal("0.50")).direction == "improving"
    assert compute_trend(Decimal("0.45"), Decimal("0.50")).direction == "declining"
    # Just inside the band is "stable".
    assert compute_trend(Decimal("0.549"), Decimal("0.50")).direction == "stable"
    assert compute_trend(Decimal("0.451"), Decimal("0.50")).direction == "stable"
    # No change at all.
    assert compute_trend(Decimal("0.50"), Decimal("0.50")).direction == "stable"
    assert compute_trend(Decimal("0.50"), Decimal("0.50")).delta_pp == Decimal("0.00")


def test_trend_delta_is_symmetric_in_sign() -> None:
    up = compute_trend(Decimal("0.80"), Decimal("0.60"))
    down = compute_trend(Decimal("0.60"), Decimal("0.80"))
    assert up.delta_pp == Decimal("20.00")
    assert down.delta_pp == Decimal("-20.00")
    assert up.direction == "improving"
    assert down.direction == "declining"


# --------------------------------------------------------------------------- #
# End-to-end: composing per-action performance with week-over-week trend
# --------------------------------------------------------------------------- #


def test_action_trend_composes_from_two_period_results() -> None:
    """`compute_trend` is period-agnostic — it works identically whether the two rates
    came from goal-level weekly rollups or from two `ActionPeriodMetrics` results for
    the same action in consecutive weeks."""
    action = make_action(start_date=date(2026, 1, 1))
    previous_week_start = WEEK_START - timedelta(days=7)
    previous_week_end = WEEK_START - timedelta(days=1)

    # Prior week: 2/7 completed (weak).
    prior_logs = [
        log_for(action, on=previous_week_start),
        log_for(action, on=previous_week_start + timedelta(days=1)),
    ]
    prior: ActionPeriodMetrics = compute_action_period_metrics(
        action, prior_logs, previous_week_start, previous_week_end, TODAY
    )

    # This week: 6/7 completed (strong).
    current_logs = [log_for(action, on=WEEK_START + timedelta(days=i)) for i in range(6)]
    current: ActionPeriodMetrics = compute_action_period_metrics(
        action, current_logs, WEEK_START, WEEK_END, TODAY
    )

    trend: TrendResult = compute_trend(current.completion_rate, prior.completion_rate)
    # 6/7 = 85.71%, 2/7 = 28.57% -> +57.14pp, clearly improving.
    assert trend.direction == "improving"
    assert trend.delta_pp == Decimal("57.14")
