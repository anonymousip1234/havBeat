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
    DailyScoreResult,
    LogSnapshot,
    completion_ratio_for,
    compute_daily_score,
    compute_weekly_action_metrics,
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
# Daily Action Score (DAS) and unweighted completion rate — METRICS CONTRACT §5-6
#
# `daily_action_score`/`completion_rate` are unweighted: every action here uses the
# default weight, so `score` (the existing, weighted metric) and `completion_rate` (the
# new, unweighted one) coincide numerically in these tests. They are still two distinct
# fields on the result, computed by two independent formulas — see
# `test_unequal_weights_are_respected`'s sibling below for a case where they diverge.
# --------------------------------------------------------------------------- #


def _five_actions_with(completed: int, missed: int, partial: int = 0) -> DailyScoreResult:
    """Build ``completed`` full completions, ``missed`` explicit misses, and ``partial``
    half-credit logs among 5 same-weight actions eligible on `YESTERDAY`."""
    assert completed + missed + partial == 5
    actions = [make_action() for _ in range(5)]
    logs = []
    idx = 0
    for _ in range(completed):
        logs.append(log_for(actions[idx], on=YESTERDAY, status=ActionLogStatus.COMPLETED))
        idx += 1
    for _ in range(missed):
        logs.append(log_for(actions[idx], on=YESTERDAY, status=ActionLogStatus.SKIPPED))
        idx += 1
    for _ in range(partial):
        actions[idx] = make_action(target_quantity="10")
        logs.append(
            log_for(actions[idx], on=YESTERDAY, status=ActionLogStatus.PARTIAL, quantity="5")
        )
        idx += 1
    result = compute_daily_score(actions, logs, YESTERDAY, TODAY)
    assert result is not None
    return result


@pytest.mark.parametrize(
    ("completed", "missed", "expected_das", "expected_rate"),
    [
        # The required verification table from the METRICS CONTRACT (Phase B).
        (5, 0, "5.0000", "1.0000"),
        (4, 1, "3.0000", "0.8000"),
        (3, 2, "1.0000", "0.6000"),
        (2, 3, "-1.0000", "0.4000"),
        (1, 4, "-3.0000", "0.2000"),
        (0, 5, "-5.0000", "0.0000"),
    ],
)
def test_das_and_completion_rate_verification_table(
    completed: int, missed: int, expected_das: str, expected_rate: str
) -> None:
    result = _five_actions_with(completed=completed, missed=missed)
    assert result.daily_action_score == Decimal(expected_das)
    assert result.completion_rate == Decimal(expected_rate)
    assert result.completed_action_count == completed
    assert result.missed_action_count == missed
    assert result.partial_action_count == 0


def test_das_and_completion_rate_with_partial_credit() -> None:
    """3 completed, 1 half-credit partial, 1 missed: DAS = 2*(3+0.5+0) - 5 = 2."""
    result = _five_actions_with(completed=3, missed=1, partial=1)
    assert result.daily_action_score == Decimal("2.0000")
    assert result.completion_rate == Decimal("0.7000")  # (3 + 0.5 + 0) / 5
    assert result.completed_action_count == 3
    assert result.missed_action_count == 1
    assert result.partial_action_count == 1


def test_missing_log_counts_as_missed_not_partial() -> None:
    """An elapsed eligible day with no log at all is MISSED, same as an explicit skip."""
    action = make_action()
    result = compute_daily_score([action], [], YESTERDAY, TODAY)
    assert result is not None
    assert result.missed_action_count == 1
    assert result.partial_action_count == 0
    assert result.daily_action_score == Decimal("-1.0000")


def test_action_count_partition_is_exhaustive() -> None:
    """completed + missed + partial always equals eligible — the three buckets never
    overlap and never leave an eligible action uncounted."""
    result = _five_actions_with(completed=2, missed=2, partial=1)
    total = result.completed_action_count + result.missed_action_count + result.partial_action_count
    assert total == result.eligible_action_count == 5


def test_not_scheduled_action_excluded_from_das_and_completion_rate() -> None:
    """A not-yet-started sibling must not appear in any of the new buckets either."""
    active = make_action()
    future = make_action(start_date=TODAY + timedelta(days=10))
    result = compute_daily_score(
        [active, future], [log_for(active, on=YESTERDAY)], YESTERDAY, TODAY
    )
    assert result is not None
    assert result.eligible_action_count == 1
    assert result.completed_action_count == 1
    assert result.daily_action_score == Decimal("1.0000")
    assert result.completion_rate == Decimal("1.0000")


def test_das_is_unweighted_unlike_score() -> None:
    """`score` respects `action.weight`; `daily_action_score`/`completion_rate` do not."""
    heavy = make_action(weight="3.00")
    light = make_action(weight="1.00")
    result = compute_daily_score([heavy, light], [log_for(heavy, on=YESTERDAY)], YESTERDAY, TODAY)
    assert result is not None
    assert result.score == Decimal("0.7500")  # weighted: 3/4
    assert result.completion_rate == Decimal("0.5000")  # unweighted: 1/2
    assert result.daily_action_score == Decimal("0.0000")  # 1 completed, 1 missed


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
# Weekly action metrics (DAS / completion rate, sum-based) — METRICS CONTRACT §7-8
#
# `compute_weekly_action_metrics` is a separate, additive function from
# `compute_weekly_score` — it takes `DailyScoreResult`s (not raw scores) and sums the new
# fields. It must never be an average of the daily `completion_rate` values; the whole
# point (designer spec, Section 9) is that a day with more eligible actions should count
# for more, which only a sum-of-counts formula achieves.
# --------------------------------------------------------------------------- #

WEEK_START = date(2026, 3, 9)  # Monday


def _daily_result(
    *, eligible: int, completed: int, missed: int, partial: int = 0, credit: str
) -> DailyScoreResult:
    """A `DailyScoreResult` with an explicit credit sum, for constructing weekly fixtures
    directly without going through `compute_daily_score`."""
    credit_sum = Decimal(credit)
    return DailyScoreResult(
        score=Decimal("0"),  # irrelevant to compute_weekly_action_metrics
        eligible_action_count=eligible,
        completed_action_count=completed,
        logged_action_count=completed + missed + partial,
        missed_action_count=missed,
        partial_action_count=partial,
        completion_rate=(credit_sum / Decimal(eligible)).quantize(Decimal("0.0001")),
        daily_action_score=(Decimal(2) * credit_sum - Decimal(eligible)).quantize(
            Decimal("0.0001")
        ),
    )


def test_weekly_action_metrics_sums_counts_across_days_with_data() -> None:
    days = {
        WEEK_START: _daily_result(eligible=5, completed=4, missed=1, credit="4"),
        WEEK_START + timedelta(days=1): _daily_result(
            eligible=5, completed=5, missed=0, credit="5"
        ),
    }
    result = compute_weekly_action_metrics(days, WEEK_START, TODAY)
    assert result is not None
    assert result.eligible_action_count == 10
    assert result.completed_action_count == 9
    assert result.missed_action_count == 1
    # sum(completed)/sum(eligible) = 9/10, not mean(80%, 100%) — same number here, but
    # arrived at the way Section 9 requires; see the unequal-eligible-count test below for
    # a case where the two approaches would actually disagree.
    assert result.completion_rate == Decimal("0.9000")
    # Day 1 DAS = 2*4-5 = +3, Day 2 DAS = 2*5-5 = +5 → net = 8.
    assert result.net_action_score == Decimal("8.0000")


def test_weekly_completion_rate_is_sum_based_not_average_of_daily_rates() -> None:
    """A day with 1 eligible action must not count as heavily as a day with 10.

    Day 1: 1/1 eligible, 100%. Day 2: 1/10 eligible completed, 10%.
    average(daily %)   = (100% + 10%) / 2   = 55%
    sum/sum (required) = (1 + 1) / (1 + 10) = 18.18%
    """
    days = {
        WEEK_START: _daily_result(eligible=1, completed=1, missed=0, credit="1"),
        WEEK_START + timedelta(days=1): _daily_result(
            eligible=10, completed=1, missed=9, credit="1"
        ),
    }
    result = compute_weekly_action_metrics(days, WEEK_START, TODAY)
    assert result is not None
    assert result.eligible_action_count == 11
    assert result.completed_action_count == 2
    assert result.completion_rate == Decimal("0.1818")  # 2/11, NOT 0.5500


def test_weekly_action_metrics_includes_partial_credit_in_completion_rate() -> None:
    days = {
        WEEK_START: _daily_result(eligible=2, completed=1, missed=0, partial=1, credit="1.5"),
    }
    result = compute_weekly_action_metrics(days, WEEK_START, TODAY)
    assert result is not None
    assert result.completion_rate == Decimal("0.7500")  # 1.5 / 2
    assert result.partial_action_count == 1


def test_weekly_action_metrics_excludes_undefined_days() -> None:
    """A goal that only had data on two of the week's days sums only those two."""
    days = {
        WEEK_START: _daily_result(eligible=3, completed=3, missed=0, credit="3"),
        WEEK_START + timedelta(days=1): _daily_result(
            eligible=3, completed=3, missed=0, credit="3"
        ),
    }
    result = compute_weekly_action_metrics(days, WEEK_START, TODAY)
    assert result is not None
    assert result.eligible_action_count == 6
    assert result.days_with_data == 2


def test_weekly_action_metrics_ignores_future_days() -> None:
    days = {
        WEEK_START: _daily_result(eligible=2, completed=2, missed=0, credit="2"),
        WEEK_START + timedelta(days=5): _daily_result(
            eligible=2, completed=0, missed=2, credit="0"
        ),
    }
    result = compute_weekly_action_metrics(days, WEEK_START, WEEK_START)
    assert result is not None
    assert result.days_with_data == 1
    assert result.eligible_action_count == 2


def test_weekly_action_metrics_none_when_no_days_have_data() -> None:
    assert compute_weekly_action_metrics({}, WEEK_START, TODAY) is None


def test_weekly_net_action_score_matches_sum_of_daily_das() -> None:
    """net_action_score is Σ(daily_action_score), algebraically 2·Σcredit - Σeligible."""
    days = {
        WEEK_START: _daily_result(eligible=5, completed=4, missed=1, credit="4"),  # DAS +3
        WEEK_START + timedelta(days=1): _daily_result(
            eligible=5, completed=1, missed=4, credit="1"
        ),  # DAS -3
    }
    result = compute_weekly_action_metrics(days, WEEK_START, TODAY)
    assert result is not None
    assert result.net_action_score == Decimal("0.0000")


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


# --------------------------------------------------------------------------- #
# Phase D — daily engine: zero-eligible safety and timezone-boundary integration
#
# The primitives above (`to_local_date` / `current_local_date`) are already exhaustively
# covered on their own. These tests wire them into `compute_daily_score` end to end, so
# the daily engine's outputs (eligible/completed/missed/completion_rate/daily_action_score)
# are proven correct at the boundary a real write actually crosses, not just at the
# date-arithmetic layer underneath it.
# --------------------------------------------------------------------------- #


def test_zero_eligible_actions_handled_safely_for_every_new_field() -> None:
    """No eligible actions -> the whole result is undefined, never a fabricated 0/None mix.

    `missed_action_count`, `completion_rate`, and `daily_action_score` do not leak a
    default value here: the *result itself* is `None`, which is what stops a caller from
    ever reading a half-computed row.
    """
    not_yet_started = make_action(start_date=date(2026, 4, 1))
    assert compute_daily_score([not_yet_started], [], YESTERDAY, TODAY) is None
    assert compute_daily_score([], [], YESTERDAY, TODAY) is None

    all_deleted = make_action(deleted_on=date(2026, 1, 5))
    assert compute_daily_score([all_deleted], [], YESTERDAY, TODAY) is None


def test_das_equals_completed_minus_missed_in_the_all_or_nothing_case() -> None:
    """The literal METRICS CONTRACT rule (`DAS = completed - missed`) is the boolean
    special case of the general credit-weighted formula — proven equal here, not just
    asserted by construction."""
    for completed, missed in [(5, 0), (4, 1), (3, 2), (2, 3), (1, 4), (0, 5)]:
        result = _five_actions_with(completed=completed, missed=missed)
        assert result.daily_action_score == Decimal(completed - missed)
        assert result.completion_rate == Decimal(completed) / Decimal(5)


def test_daily_engine_future_local_date_is_undefined_not_fabricated() -> None:
    """A date that has not yet arrived in the user's timezone must not be scored at all —
    not as 0, not as a provisional DAS. Only `today_local` and earlier are scored."""
    tz = ZoneInfo("Asia/Tokyo")
    now = datetime(2026, 3, 14, 12, 0, tzinfo=UTC)  # 21:00 in Tokyo, still the 14th there
    today_local = current_local_date(tz, now=now)
    tomorrow_local = today_local + timedelta(days=1)

    action = make_action(start_date=date(2026, 1, 1))
    assert compute_daily_score([action], [], tomorrow_local, today_local) is None


def test_daily_engine_scores_todays_provisional_das_in_the_users_timezone() -> None:
    """Today (elapsed-so-far) is scored provisionally: an unlogged eligible action counts
    as missed as of now, and rises the moment it is logged — evaluated against the
    user's *local* today, not the UTC calendar date."""
    tz = ZoneInfo("Pacific/Auckland")
    # 10:00 UTC on the 14th is already 23:00 on the 14th in Auckland (UTC+13 in DST) —
    # same UTC calendar date, so this exercises the ordinary (non-dateline-crossing) case.
    now = datetime(2026, 3, 14, 10, 0, tzinfo=UTC)
    today_local = current_local_date(tz, now=now)

    action = make_action(start_date=date(2026, 1, 1))
    result = compute_daily_score([action], [], today_local, today_local)
    assert result is not None
    assert result.missed_action_count == 1
    assert result.daily_action_score == Decimal("-1.0000")


def test_daily_engine_across_the_international_dateline() -> None:
    """The same UTC instant is 'today' in Auckland and 'yesterday' in Honolulu — DAS must
    be computed against each user's own local day, not a shared UTC one."""
    instant = datetime(2026, 3, 14, 22, 0, tzinfo=UTC)
    auckland_today = current_local_date(ZoneInfo("Pacific/Auckland"), now=instant)
    honolulu_today = current_local_date(ZoneInfo("Pacific/Honolulu"), now=instant)
    assert auckland_today == date(2026, 3, 15)
    assert honolulu_today == date(2026, 3, 14)

    action = make_action(start_date=date(2026, 1, 1))
    log = log_for(action, on=date(2026, 3, 14))

    # For the Honolulu user, the 14th is today: a completed log scores +1 now.
    honolulu_result = compute_daily_score([action], [log], date(2026, 3, 14), honolulu_today)
    assert honolulu_result is not None
    assert honolulu_result.daily_action_score == Decimal("1.0000")

    # For the Auckland user, the 14th has fully elapsed (today is the 15th) and carries
    # the same completed log — still scores +1, just retrospectively rather than "as of
    # now"; the 15th itself has no log yet and is a separate, undefined day.
    auckland_result = compute_daily_score([action], [log], date(2026, 3, 14), auckland_today)
    assert auckland_result is not None
    assert auckland_result.daily_action_score == Decimal("1.0000")
    assert compute_daily_score([action], [], date(2026, 3, 15), auckland_today) is not None


def test_daily_engine_across_dst_spring_forward_boundary() -> None:
    """A log timestamped either side of the US spring-forward transition still resolves
    to exactly one calendar date, and the engine scores that date normally."""
    tz = ZoneInfo("America/New_York")
    just_before = datetime(2026, 3, 8, 6, 59, tzinfo=UTC)  # 01:59 EST
    just_after = datetime(2026, 3, 8, 7, 1, tzinfo=UTC)  # 03:01 EDT (02:xx does not exist)
    assert to_local_date(just_before, tz) == date(2026, 3, 8)
    assert to_local_date(just_after, tz) == date(2026, 3, 8)

    action = make_action(start_date=date(2026, 3, 8))
    target = date(2026, 3, 8)
    result = compute_daily_score([action], [log_for(action, on=target)], target, target)
    assert result is not None
    assert result.eligible_action_count == 1
    assert result.daily_action_score == Decimal("1.0000")
    assert result.completion_rate == Decimal("1.0000")
