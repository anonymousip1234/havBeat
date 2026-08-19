"""Phase F — monthly aggregation: calendar-month/goal-period boundaries, weekly-breakdown
week assignment, and the sum-based monthly engine.

Pure-layer tests, no database, no clock. `compute_period_action_metrics` (the general
engine behind both weekly and monthly rollups) was already exhaustively exercised for
its one-week case in `test_weekly_aggregation.py`; these tests exercise it at month
grain specifically, plus the calendar-month/goal-period boundary functions Phase F adds.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from app.services.scoring_service import (
    DailyScoreResult,
    calendar_month_bounds,
    compute_period_action_metrics,
    dates_in_range,
    goal_period_bounds,
    week_start_for,
    weeks_in_range,
)


def _daily_result(*, eligible: int, completed: int, missed: int, credit: str) -> DailyScoreResult:
    """A `DailyScoreResult` fixture with an explicit credit sum, for building monthly
    scenarios directly without going through `compute_daily_score`."""
    credit_sum = Decimal(credit)
    return DailyScoreResult(
        score=Decimal("0"),  # irrelevant to compute_period_action_metrics
        eligible_action_count=eligible,
        completed_action_count=completed,
        logged_action_count=completed + missed,
        missed_action_count=missed,
        partial_action_count=eligible - completed - missed,
        completion_rate=(credit_sum / Decimal(eligible)).quantize(Decimal("0.0001")),
        daily_action_score=(Decimal(2) * credit_sum - Decimal(eligible)).quantize(
            Decimal("0.0001")
        ),
    )


# --------------------------------------------------------------------------- #
# calendar_month_bounds — 28/29/30/31-day months, without silently mixing modes
# --------------------------------------------------------------------------- #


def test_calendar_month_bounds_31_day_month() -> None:
    start, end = calendar_month_bounds(date(2026, 1, 15))
    assert start == date(2026, 1, 1)
    assert end == date(2026, 1, 31)


def test_calendar_month_bounds_30_day_month() -> None:
    start, end = calendar_month_bounds(date(2026, 4, 1))
    assert start == date(2026, 4, 1)
    assert end == date(2026, 4, 30)


def test_calendar_month_bounds_28_day_february_non_leap_year() -> None:
    start, end = calendar_month_bounds(date(2026, 2, 10))
    assert start == date(2026, 2, 1)
    assert end == date(2026, 2, 28)


def test_calendar_month_bounds_29_day_february_leap_year() -> None:
    start, end = calendar_month_bounds(date(2028, 2, 10))  # 2028 is a leap year
    assert start == date(2028, 2, 1)
    assert end == date(2028, 2, 29)


def test_calendar_month_bounds_december_rolls_the_year_forward_internally() -> None:
    """December's bounds must not leak into the next year even though the internal
    'next month start minus one day' trick crosses a year boundary."""
    start, end = calendar_month_bounds(date(2026, 12, 25))
    assert start == date(2026, 12, 1)
    assert end == date(2026, 12, 31)


def test_calendar_month_bounds_are_the_same_regardless_of_anchor_day() -> None:
    first = calendar_month_bounds(date(2026, 6, 1))
    middle = calendar_month_bounds(date(2026, 6, 15))
    last = calendar_month_bounds(date(2026, 6, 30))
    assert first == middle == last == (date(2026, 6, 1), date(2026, 6, 30))


# --------------------------------------------------------------------------- #
# dates_in_range
# --------------------------------------------------------------------------- #


def test_dates_in_range_inclusive_of_both_ends() -> None:
    result = dates_in_range(date(2026, 3, 1), date(2026, 3, 3))
    assert result == [date(2026, 3, 1), date(2026, 3, 2), date(2026, 3, 3)]


def test_dates_in_range_single_day() -> None:
    assert dates_in_range(date(2026, 3, 1), date(2026, 3, 1)) == [date(2026, 3, 1)]


def test_dates_in_range_empty_when_end_before_start() -> None:
    assert dates_in_range(date(2026, 3, 5), date(2026, 3, 1)) == []


# --------------------------------------------------------------------------- #
# goal_period_bounds — the GOAL_PERIOD mode, kept independent of CALENDAR_MONTH
# --------------------------------------------------------------------------- #


def test_goal_period_bounds_uses_explicit_target_date() -> None:
    start, end = goal_period_bounds(date(2026, 1, 1), date(2026, 3, 15), date(2026, 6, 1))
    assert (start, end) == (date(2026, 1, 1), date(2026, 3, 15))


def test_goal_period_bounds_open_ended_uses_today_as_provisional_end() -> None:
    start, end = goal_period_bounds(date(2026, 1, 1), None, date(2026, 6, 1))
    assert (start, end) == (date(2026, 1, 1), date(2026, 6, 1))


def test_calendar_month_and_goal_period_bounds_are_independent() -> None:
    """The two modes must never coincidentally collapse into each other: a goal running
    Jan 10 - Jul 20 queried 'this month' (June) gets a completely different window
    depending on which mode is asked for."""
    goal_start, goal_target = date(2026, 1, 10), date(2026, 7, 20)
    today = date(2026, 6, 15)

    calendar_start, calendar_end = calendar_month_bounds(today)
    period_start, period_end = goal_period_bounds(goal_start, goal_target, today)

    assert (calendar_start, calendar_end) == (date(2026, 6, 1), date(2026, 6, 30))
    assert (period_start, period_end) == (date(2026, 1, 10), date(2026, 7, 20))
    assert (calendar_start, calendar_end) != (period_start, period_end)


# --------------------------------------------------------------------------- #
# weeks_in_range — the "a week belongs to whichever side its Monday falls on" rule,
# generalized from METRICS CONTRACT §9 to any period (not just a calendar month)
# --------------------------------------------------------------------------- #


def test_weeks_in_range_month_starting_on_a_monday() -> None:
    """June 2026 starts on a Monday: every week's Monday is inside June cleanly."""
    start, end = calendar_month_bounds(date(2026, 6, 1))
    assert week_start_for(start) == start  # confirms the fixture assumption
    weeks = weeks_in_range(start, end)
    assert weeks[0] == date(2026, 6, 1)
    assert all(week_start_for(w) == w for w in weeks)  # every entry actually is a Monday


def test_weeks_in_range_month_not_starting_on_a_monday_excludes_the_leading_partial_week() -> None:
    """March 2026 starts on a Sunday: the ISO week containing Mar 1 has its Monday in
    February, so that week is *not* attributed to March at all."""
    start, end = calendar_month_bounds(date(2026, 3, 15))  # March 2026
    assert start == date(2026, 3, 1)
    assert start.weekday() == 6  # Sunday
    weeks = weeks_in_range(start, end)
    # The first Monday actually inside March.
    assert weeks[0] == date(2026, 3, 2)
    assert all(w >= start for w in weeks)


def test_weeks_in_range_trailing_week_straddling_the_month_boundary_is_included() -> None:
    """METRICS CONTRACT §9's rule in action: 2026's July/August boundary week runs Mon
    Jul 27 - Sun Aug 2, and belongs entirely to July, because its Monday (Jul 27) falls
    in July."""
    start, end = calendar_month_bounds(date(2026, 7, 15))  # July 2026
    assert end == date(2026, 7, 31)
    straddling_monday = date(2026, 7, 27)
    weeks = weeks_in_range(start, end)
    assert straddling_monday in weeks
    # August's own bounds must NOT also claim that same Monday - the two months'
    # week lists never overlap.
    aug_start, aug_end = calendar_month_bounds(date(2026, 8, 15))
    aug_weeks = weeks_in_range(aug_start, aug_end)
    assert straddling_monday not in aug_weeks


def test_weeks_in_range_empty_when_end_before_start() -> None:
    assert weeks_in_range(date(2026, 3, 5), date(2026, 3, 1)) == []


# --------------------------------------------------------------------------- #
# compute_period_action_metrics at month grain — 28/29/30/31-day months, mid-month
# creation, inactive actions, not-scheduled days, incomplete (in-progress) months
# --------------------------------------------------------------------------- #


def _full_month_of(day_count: int, *, completed_per_day: int, eligible_per_day: int) -> dict:
    start = date(2026, 1, 1)
    return {
        start + timedelta(days=i): _daily_result(
            eligible=eligible_per_day,
            completed=completed_per_day,
            missed=eligible_per_day - completed_per_day,
            credit=str(completed_per_day),
        )
        for i in range(day_count)
    }


def test_monthly_totals_28_day_month() -> None:
    daily_results = _full_month_of(28, completed_per_day=1, eligible_per_day=1)
    period_dates = dates_in_range(date(2026, 1, 1), date(2026, 1, 28))
    result = compute_period_action_metrics(
        daily_results, period_dates, today_local=date(2026, 1, 28)
    )
    assert result is not None
    assert result.eligible_action_count == 28
    assert result.completed_action_count == 28
    assert result.completion_rate == Decimal("1.0000")


def test_monthly_totals_29_day_month() -> None:
    daily_results = _full_month_of(29, completed_per_day=1, eligible_per_day=1)
    period_dates = dates_in_range(date(2026, 1, 1), date(2026, 1, 29))
    result = compute_period_action_metrics(
        daily_results, period_dates, today_local=date(2026, 1, 29)
    )
    assert result is not None
    assert result.eligible_action_count == 29


def test_monthly_totals_30_day_month() -> None:
    daily_results = _full_month_of(30, completed_per_day=1, eligible_per_day=1)
    period_dates = dates_in_range(date(2026, 1, 1), date(2026, 1, 30))
    result = compute_period_action_metrics(
        daily_results, period_dates, today_local=date(2026, 1, 30)
    )
    assert result is not None
    assert result.eligible_action_count == 30


def test_monthly_totals_31_day_month() -> None:
    daily_results = _full_month_of(31, completed_per_day=1, eligible_per_day=1)
    period_dates = dates_in_range(date(2026, 1, 1), date(2026, 1, 31))
    result = compute_period_action_metrics(
        daily_results, period_dates, today_local=date(2026, 1, 31)
    )
    assert result is not None
    assert result.eligible_action_count == 31
    assert result.net_action_score == Decimal("31.0000")  # every day fully completed


def test_monthly_totals_goal_created_mid_month_only_sums_days_it_existed() -> None:
    """No `DailyMetric` row exists for the 14 days before the goal's first action
    started - those days simply never entered `daily_results`, exactly as
    `recompute_daily` would leave them (no row, not a fabricated 0)."""
    month_start, month_end = date(2026, 6, 1), date(2026, 6, 30)
    daily_results = {
        month_start + timedelta(days=i): _daily_result(
            eligible=1, completed=1, missed=0, credit="1"
        )
        for i in range(14, 30)  # created on the 15th (offset 14), runs through the 30th
    }
    result = compute_period_action_metrics(
        daily_results, dates_in_range(month_start, month_end), today_local=month_end
    )
    assert result is not None
    assert result.eligible_action_count == 16  # 15th through 30th inclusive
    assert result.completed_action_count == 16


def test_monthly_totals_inactive_action_reflected_via_reduced_daily_eligible_counts() -> None:
    """An action deactivated mid-month never shows up as its own line here - it already
    stopped contributing to `eligible_action_count` on the relevant days upstream, in
    `compute_daily_score`. The monthly engine just sums whatever the daily rows say."""
    month_start, month_end = date(2026, 6, 1), date(2026, 6, 10)
    daily_results = {
        month_start + timedelta(days=i): _daily_result(
            eligible=2 if i < 5 else 1,  # a second action deactivates after day 5
            completed=2 if i < 5 else 1,
            missed=0,
            credit=str(2 if i < 5 else 1),
        )
        for i in range(10)
    }
    result = compute_period_action_metrics(
        daily_results, dates_in_range(month_start, month_end), today_local=month_end
    )
    assert result is not None
    assert result.eligible_action_count == 5 * 2 + 5 * 1  # 15
    assert result.completed_action_count == 15
    assert result.completion_rate == Decimal("1.0000")


def test_monthly_totals_not_scheduled_days_never_enter_the_denominator() -> None:
    """Days with zero eligible actions across the whole goal have no `DailyMetric` row
    at all and are excluded outright, not counted as 0-eligible days."""
    month_start, month_end = date(2026, 6, 1), date(2026, 6, 5)
    # Only day 3 has any data; days 1-2 and 4-5 were entirely not-scheduled.
    daily_results = {
        month_start + timedelta(days=2): _daily_result(
            eligible=1, completed=1, missed=0, credit="1"
        ),
    }
    result = compute_period_action_metrics(
        daily_results, dates_in_range(month_start, month_end), today_local=month_end
    )
    assert result is not None
    assert result.days_with_data == 1
    assert result.eligible_action_count == 1


def test_monthly_totals_incomplete_in_progress_month_excludes_future_days() -> None:
    """Querying 'this month' while it is still in progress: only days up to today count,
    even though `period_dates` spans the whole month."""
    month_start, month_end = date(2026, 6, 1), date(2026, 6, 30)
    today_local = date(2026, 6, 15)  # the month is only half over
    daily_results = {
        month_start + timedelta(days=i): _daily_result(
            eligible=1, completed=1, missed=0, credit="1"
        )
        for i in range(15)  # only the 1st through the 15th have happened
    }
    result = compute_period_action_metrics(
        daily_results, dates_in_range(month_start, month_end), today_local
    )
    assert result is not None
    assert result.eligible_action_count == 15
    assert result.days_with_data == 15


def test_monthly_totals_zero_eligible_actions_for_the_whole_month_is_undefined() -> None:
    month_start, month_end = date(2026, 6, 1), date(2026, 6, 30)
    result = compute_period_action_metrics(
        {}, dates_in_range(month_start, month_end), today_local=month_end
    )
    assert result is None


def test_monthly_totals_are_sum_based_not_average_of_daily_percentages() -> None:
    """Same distinguishing property as the weekly engine (Section 9), now proven at
    month grain: a day with more eligible actions must count for more."""
    month_start, month_end = date(2026, 6, 1), date(2026, 6, 2)
    daily_results = {
        month_start: _daily_result(eligible=1, completed=1, missed=0, credit="1"),  # 100%
        month_start + timedelta(days=1): _daily_result(
            eligible=10, completed=1, missed=9, credit="1"
        ),  # 10%
    }
    result = compute_period_action_metrics(
        daily_results, dates_in_range(month_start, month_end), today_local=month_end
    )
    assert result is not None
    # sum/sum = 2/11 = 18.18%, NOT average(100%, 10%) = 55%.
    assert result.completion_rate == Decimal("0.1818")
