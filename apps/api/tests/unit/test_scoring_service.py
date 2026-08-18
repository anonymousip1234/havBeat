"""Scoring formula unit tests.

These exercise the pure layer of `scoring_service` — no database, no clock — so every
branch of the formula is pinned directly. The matrix covers full/partial/missed completion,
actions starting and ending mid-period, soft-deleted and deactivated actions, the
zero-eligible-actions NULL case, superseded logs changing the effective ratio, weighted
multi-action goals, and DST/timezone edge cases in `local_date` computation.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from app.models.enums import ActionLogStatus
from app.services.scoring_service import (
    ActionSnapshot,
    LogSnapshot,
    completion_ratio_for,
    compute_daily_score,
    compute_weekly_score,
    current_local_date,
    current_streak,
    is_eligible,
    to_local_date,
    week_start_for,
)

TODAY = date(2026, 3, 15)  # a Sunday
YESTERDAY = TODAY - timedelta(days=1)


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
# completion_ratio_for
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("status", "quantity", "target", "expected"),
    [
        # Full completion is 1 regardless of quantity: the user asserted they did it.
        (ActionLogStatus.COMPLETED, None, None, "1"),
        (ActionLogStatus.COMPLETED, "2", "5", "1"),
        # Skipping is an explicit zero.
        (ActionLogStatus.SKIPPED, None, None, "0"),
        (ActionLogStatus.SKIPPED, "3", "5", "0"),
        # Partial is the clamped fraction.
        (ActionLogStatus.PARTIAL, "5", "10", "0.5"),
        (ActionLogStatus.PARTIAL, "2.5", "10", "0.25"),
        (ActionLogStatus.PARTIAL, "10", "10", "1"),
        (ActionLogStatus.PARTIAL, "15", "10", "1"),  # over-delivery clamps at 1
        (ActionLogStatus.PARTIAL, "0", "10", "0"),
        # Partial on a binary action is defensively 0 (the service rejects it at write time).
        (ActionLogStatus.PARTIAL, "3", None, "0"),
        (ActionLogStatus.PARTIAL, None, "10", "0"),
    ],
)
def test_completion_ratio_for(
    status: ActionLogStatus, quantity: str | None, target: str | None, expected: str
) -> None:
    result = completion_ratio_for(
        status,
        Decimal(quantity) if quantity is not None else None,
        Decimal(target) if target is not None else None,
    )
    assert result == Decimal(expected)


def test_partial_ratio_is_quantised_to_four_places() -> None:
    """1/3 must not leak unbounded precision into a Numeric(5,4) column."""
    ratio = completion_ratio_for(ActionLogStatus.PARTIAL, Decimal("1"), Decimal("3"))
    assert ratio == Decimal("0.3333")


# --------------------------------------------------------------------------- #
# Eligibility
# --------------------------------------------------------------------------- #


def test_action_not_eligible_before_start_date() -> None:
    action = make_action(start_date=date(2026, 3, 10))
    assert not is_eligible(action, date(2026, 3, 9))
    assert is_eligible(action, date(2026, 3, 10))  # inclusive


def test_action_eligible_through_end_date_inclusive() -> None:
    action = make_action(start_date=date(2026, 3, 1), end_date=date(2026, 3, 10))
    assert is_eligible(action, date(2026, 3, 10))
    assert not is_eligible(action, date(2026, 3, 11))


def test_soft_deleted_action_ineligible_from_deletion_date_onward() -> None:
    """Deletion is corrective: it removes the expectation from its own day onward.

    The day *before* deletion still counts, so deleting an action today cannot rewrite
    yesterday's score.
    """
    action = make_action(deleted_on=date(2026, 3, 10))
    assert is_eligible(action, date(2026, 3, 9))
    assert not is_eligible(action, date(2026, 3, 10))
    assert not is_eligible(action, date(2026, 3, 11))


def test_deactivated_action_ineligible_from_deactivation_date_onward() -> None:
    action = make_action(deactivated_on=date(2026, 3, 10))
    assert is_eligible(action, date(2026, 3, 9))
    assert not is_eligible(action, date(2026, 3, 10))


# --------------------------------------------------------------------------- #
# Daily score — the core matrix
# --------------------------------------------------------------------------- #


def test_full_completion_scores_one() -> None:
    action = make_action()
    result = compute_daily_score([action], [log_for(action, on=YESTERDAY)], YESTERDAY, TODAY)
    assert result is not None
    assert result.score == Decimal("1.0000")
    assert result.eligible_action_count == 1
    assert result.completed_action_count == 1
    assert result.logged_action_count == 1


def test_partial_completion_scores_fraction() -> None:
    action = make_action(target_quantity="10")
    result = compute_daily_score(
        [action],
        [log_for(action, on=YESTERDAY, status=ActionLogStatus.PARTIAL, quantity="4")],
        YESTERDAY,
        TODAY,
    )
    assert result is not None
    assert result.score == Decimal("0.4000")
    # A partial log counts as logged but not as completed.
    assert result.logged_action_count == 1
    assert result.completed_action_count == 0


def test_missing_log_on_elapsed_day_scores_zero() -> None:
    """An elapsed eligible day with no log is a zero, not an absence."""
    action = make_action()
    result = compute_daily_score([action], [], YESTERDAY, TODAY)
    assert result is not None
    assert result.score == Decimal("0.0000")
    assert result.eligible_action_count == 1
    assert result.logged_action_count == 0


def test_explicit_skip_scores_zero() -> None:
    action = make_action()
    result = compute_daily_score(
        [action], [log_for(action, on=YESTERDAY, status=ActionLogStatus.SKIPPED)], YESTERDAY, TODAY
    )
    assert result is not None
    assert result.score == Decimal("0.0000")
    # Distinguishable from the missing-log case: the user did tell us something.
    assert result.logged_action_count == 1


def test_zero_eligible_actions_returns_none_not_zero() -> None:
    """The single most important case: undefined must not be conflated with failure."""
    action = make_action(start_date=date(2026, 4, 1))  # starts after the target date
    result = compute_daily_score([action], [], YESTERDAY, TODAY)
    assert result is None


def test_no_actions_at_all_returns_none() -> None:
    assert compute_daily_score([], [], YESTERDAY, TODAY) is None


def test_all_actions_soft_deleted_returns_none() -> None:
    """Once every eligible action is deleted the day has no score, so no row may exist."""
    action = make_action(deleted_on=date(2026, 1, 5))
    assert compute_daily_score([action], [], YESTERDAY, TODAY) is None


def test_future_date_returns_none() -> None:
    action = make_action()
    assert compute_daily_score([action], [], TODAY + timedelta(days=1), TODAY) is None


def test_today_is_scored_provisionally() -> None:
    """Today counts, so a score exists as soon as the first log arrives."""
    action = make_action()
    result = compute_daily_score([action], [log_for(action, on=TODAY)], TODAY, TODAY)
    assert result is not None
    assert result.score == Decimal("1.0000")


def test_action_started_mid_period_only_scored_after_start() -> None:
    started = date(2026, 3, 10)
    action = make_action(start_date=started)

    assert compute_daily_score([action], [], started - timedelta(days=1), TODAY) is None
    scored = compute_daily_score([action], [log_for(action, on=started)], started, TODAY)
    assert scored is not None
    assert scored.score == Decimal("1.0000")


def test_action_ended_mid_period_not_scored_after_end() -> None:
    ended = date(2026, 3, 10)
    action = make_action(end_date=ended)

    on_last_day = compute_daily_score([action], [log_for(action, on=ended)], ended, TODAY)
    assert on_last_day is not None
    assert on_last_day.score == Decimal("1.0000")

    assert compute_daily_score([action], [], ended + timedelta(days=1), TODAY) is None


def test_superseded_log_changes_effective_ratio() -> None:
    """Only live logs are passed in, so a correction changes the score.

    Simulates the supersede flow: the original 'skipped' claim is replaced by a 'completed'
    one, and the score reflects only the surviving row.
    """
    action = make_action()

    before = compute_daily_score(
        [action], [log_for(action, on=YESTERDAY, status=ActionLogStatus.SKIPPED)], YESTERDAY, TODAY
    )
    assert before is not None
    assert before.score == Decimal("0.0000")

    # After correction the repository returns only the replacement row.
    after = compute_daily_score(
        [action],
        [log_for(action, on=YESTERDAY, status=ActionLogStatus.COMPLETED)],
        YESTERDAY,
        TODAY,
    )
    assert after is not None
    assert after.score == Decimal("1.0000")


def test_logs_for_other_dates_are_ignored() -> None:
    action = make_action()
    result = compute_daily_score(
        [action], [log_for(action, on=YESTERDAY - timedelta(days=3))], YESTERDAY, TODAY
    )
    assert result is not None
    assert result.score == Decimal("0.0000")


# --------------------------------------------------------------------------- #
# Weighted multi-action goals
# --------------------------------------------------------------------------- #


def test_equal_weights_average_correctly() -> None:
    first = make_action()
    second = make_action()
    result = compute_daily_score([first, second], [log_for(first, on=YESTERDAY)], YESTERDAY, TODAY)
    assert result is not None
    assert result.score == Decimal("0.5000")
    assert result.eligible_action_count == 2


def test_unequal_weights_are_respected() -> None:
    """3:1 weighting — completing only the heavy action yields 0.75, not 0.5."""
    heavy = make_action(weight="3.00")
    light = make_action(weight="1.00")
    result = compute_daily_score([heavy, light], [log_for(heavy, on=YESTERDAY)], YESTERDAY, TODAY)
    assert result is not None
    assert result.score == Decimal("0.7500")


def test_weighted_partial_across_three_actions() -> None:
    a = make_action(weight="2.00")
    b = make_action(weight="1.00", target_quantity="10")
    c = make_action(weight="1.00")
    logs = [
        log_for(a, on=YESTERDAY),  # 2 * 1.0 = 2.0
        log_for(b, on=YESTERDAY, status=ActionLogStatus.PARTIAL, quantity="5"),  # 1 * 0.5
        # c missing -> 0
    ]
    result = compute_daily_score([a, b, c], logs, YESTERDAY, TODAY)
    assert result is not None
    # (2.0 + 0.5 + 0) / 4 = 0.625
    assert result.score == Decimal("0.6250")


def test_ineligible_action_excluded_from_denominator() -> None:
    """A not-yet-started sibling must not dilute the score."""
    active = make_action()
    future = make_action(start_date=TODAY + timedelta(days=10))
    result = compute_daily_score(
        [active, future], [log_for(active, on=YESTERDAY)], YESTERDAY, TODAY
    )
    assert result is not None
    assert result.score == Decimal("1.0000")
    assert result.eligible_action_count == 1


def test_fractional_weights_work() -> None:
    a = make_action(weight="0.50")
    b = make_action(weight="1.50")
    result = compute_daily_score([a, b], [log_for(b, on=YESTERDAY)], YESTERDAY, TODAY)
    assert result is not None
    # 1.5 / 2.0
    assert result.score == Decimal("0.7500")


# --------------------------------------------------------------------------- #
# Weekly rollup
# --------------------------------------------------------------------------- #


def test_week_start_is_monday() -> None:
    assert week_start_for(date(2026, 3, 15)) == date(2026, 3, 9)  # Sunday -> prior Monday
    assert week_start_for(date(2026, 3, 9)) == date(2026, 3, 9)  # Monday -> itself


def test_weekly_score_is_mean_of_present_days() -> None:
    week_start = date(2026, 3, 9)
    scores = {
        week_start: Decimal("1.0"),
        week_start + timedelta(days=1): Decimal("0.5"),
        week_start + timedelta(days=2): Decimal("0.0"),
    }
    result = compute_weekly_score(scores, week_start, TODAY)
    assert result is not None
    assert result.score == Decimal("0.5000")
    assert result.days_with_data == 3
    assert result.perfect_days == 1


def test_weekly_score_excludes_undefined_days_rather_than_zeroing_them() -> None:
    """A goal that only existed for two days of the week scores on those two days."""
    week_start = date(2026, 3, 9)
    scores = {week_start: Decimal("1.0"), week_start + timedelta(days=1): Decimal("1.0")}
    result = compute_weekly_score(scores, week_start, TODAY)
    assert result is not None
    assert result.score == Decimal("1.0000")
    assert result.days_with_data == 2


def test_weekly_score_none_when_no_days_have_data() -> None:
    assert compute_weekly_score({}, date(2026, 3, 9), TODAY) is None


def test_weekly_days_elapsed_counts_only_past_days() -> None:
    """Mid-week, only the elapsed portion is counted as elapsed."""
    week_start = date(2026, 3, 9)
    wednesday = date(2026, 3, 11)
    scores = {week_start: Decimal("1.0")}
    result = compute_weekly_score(scores, week_start, wednesday)
    assert result is not None
    assert result.days_elapsed == 3  # Mon, Tue, Wed


def test_weekly_ignores_future_days_in_input() -> None:
    week_start = date(2026, 3, 9)
    scores = {week_start: Decimal("1.0"), date(2026, 3, 14): Decimal("0.0")}
    result = compute_weekly_score(scores, week_start, date(2026, 3, 10))
    assert result is not None
    assert result.days_with_data == 1
    assert result.score == Decimal("1.0000")


# --------------------------------------------------------------------------- #
# Streaks
# --------------------------------------------------------------------------- #


def test_current_streak_counts_consecutive_perfect_days() -> None:
    scores = {TODAY - timedelta(days=offset): Decimal("1.0") for offset in range(4)}
    assert current_streak(scores, TODAY) == 4


def test_current_streak_stops_at_imperfect_day() -> None:
    scores = {
        TODAY: Decimal("1.0"),
        TODAY - timedelta(days=1): Decimal("0.5"),
        TODAY - timedelta(days=2): Decimal("1.0"),
    }
    assert current_streak(scores, TODAY) == 1


def test_current_streak_zero_when_today_missing() -> None:
    scores = {TODAY - timedelta(days=1): Decimal("1.0")}
    assert current_streak(scores, TODAY) == 0


# --------------------------------------------------------------------------- #
# Timezone / DST handling for local_date
# --------------------------------------------------------------------------- #


def test_local_date_differs_from_utc_date_across_the_dateline() -> None:
    """22:00 UTC is already the next day in Auckland and still the previous day in Honolulu."""
    instant = datetime(2026, 3, 14, 22, 0, tzinfo=UTC)
    assert to_local_date(instant, ZoneInfo("UTC")) == date(2026, 3, 14)
    assert to_local_date(instant, ZoneInfo("Pacific/Auckland")) == date(2026, 3, 15)
    assert to_local_date(instant, ZoneInfo("Pacific/Honolulu")) == date(2026, 3, 14)


def test_local_date_just_before_midnight_local() -> None:
    """23:30 in Berlin (UTC+1 in winter) is 22:30 UTC — the local day must not slip back."""
    instant = datetime(2026, 1, 10, 22, 30, tzinfo=UTC)
    assert to_local_date(instant, ZoneInfo("Europe/Berlin")) == date(2026, 1, 10)

    instant_after = datetime(2026, 1, 10, 23, 30, tzinfo=UTC)
    assert to_local_date(instant_after, ZoneInfo("Europe/Berlin")) == date(2026, 1, 11)


def test_local_date_across_spring_forward_dst_transition() -> None:
    """US DST starts 2026-03-08; 07:30 UTC is 02:30 EST before and 03:30 EDT after."""
    tz = ZoneInfo("America/New_York")
    before = datetime(2026, 3, 7, 7, 30, tzinfo=UTC)
    after = datetime(2026, 3, 8, 7, 30, tzinfo=UTC)
    assert to_local_date(before, tz) == date(2026, 3, 7)
    assert to_local_date(after, tz) == date(2026, 3, 8)


def test_local_date_across_autumn_fallback_dst_transition() -> None:
    """US DST ends 2026-11-01. 05:30 UTC is 01:30 EDT on the 1st, 00:30 EST on the 2nd."""
    tz = ZoneInfo("America/New_York")
    assert to_local_date(datetime(2026, 11, 1, 5, 30, tzinfo=UTC), tz) == date(2026, 11, 1)
    assert to_local_date(datetime(2026, 11, 2, 5, 30, tzinfo=UTC), tz) == date(2026, 11, 2)


def test_local_date_in_half_hour_offset_zone() -> None:
    """Kolkata is UTC+5:30 — a half-hour offset must not be truncated."""
    instant = datetime(2026, 3, 14, 19, 0, tzinfo=UTC)  # 00:30 on the 15th in Kolkata
    assert to_local_date(instant, ZoneInfo("Asia/Kolkata")) == date(2026, 3, 15)


def test_local_date_in_extreme_offset_zone() -> None:
    """Kiritimati is UTC+14 — the furthest-ahead zone in use."""
    instant = datetime(2026, 3, 14, 11, 0, tzinfo=UTC)  # 01:00 on the 15th
    assert to_local_date(instant, ZoneInfo("Pacific/Kiritimati")) == date(2026, 3, 15)


def test_naive_datetime_is_treated_as_utc() -> None:
    """Every timestamp in the schema is stored in UTC, so naive input assumes UTC."""
    naive = datetime(2026, 3, 14, 22, 0)
    assert to_local_date(naive, ZoneInfo("Pacific/Auckland")) == date(2026, 3, 15)


def test_to_local_date_of_none_is_none() -> None:
    assert to_local_date(None, ZoneInfo("UTC")) is None


def test_current_local_date_uses_injected_now() -> None:
    """`now` is injectable precisely so tests never depend on the wall clock."""
    moment = datetime(2026, 3, 14, 23, 0, tzinfo=UTC)
    assert current_local_date(ZoneInfo("UTC"), now=moment) == date(2026, 3, 14)
    assert current_local_date(ZoneInfo("Asia/Tokyo"), now=moment) == date(2026, 3, 15)


def test_eligibility_uses_local_dates_derived_from_timezone() -> None:
    """An action deleted at 23:00 UTC is already deleted 'tomorrow' in Auckland.

    This is why `ActionSnapshot` stores local dates rather than timestamps: the eligibility
    comparison has to happen in the user's own calendar.
    """
    deleted_at = datetime(2026, 3, 14, 23, 0, tzinfo=UTC)

    utc_action = make_action(deleted_on=to_local_date(deleted_at, ZoneInfo("UTC")))
    nz_action = make_action(deleted_on=to_local_date(deleted_at, ZoneInfo("Pacific/Auckland")))

    # In UTC the deletion lands on the 14th, so the 14th is already ineligible.
    assert not is_eligible(utc_action, date(2026, 3, 14))
    # In Auckland it lands on the 15th, so the 14th still counted.
    assert is_eligible(nz_action, date(2026, 3, 14))
    assert not is_eligible(nz_action, date(2026, 3, 15))
