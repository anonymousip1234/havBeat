"""Phase G — deterministic action-level analytics: trend classification and
strongest/weakest ranking.

Pure-layer tests, no database, no clock, no LLM. `classify_action_trend` reuses
`compute_trend` (Phase E) verbatim for its percentage-point math and its
±TREND_IMPROVING_DECLINING_THRESHOLD_PP band — that band's own exhaustive boundary
tests already live in `test_weekly_aggregation.py`; these tests focus on what Phase G
adds on top: the four-state (not five-state) output contract, and deterministic
strongest/weakest ranking with its tie-break chain.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from app.services.scoring_service import (
    ActionPeriodMetrics,
    ActionTrendClassification,
    RankableAction,
    classify_action_trend,
    strongest_action,
    weakest_action,
)


def metrics(
    *,
    eligible: int,
    completed: int = 0,
    missed: int = 0,
    partial: int = 0,
    rate: str | None = None,
    net_score: str | None = None,
    action_id: uuid.UUID | None = None,
) -> ActionPeriodMetrics:
    """Build an `ActionPeriodMetrics` directly — these tests exercise the
    classification/ranking layer, not `compute_action_period_metrics` itself (already
    covered in `test_weekly_aggregation.py`), so there is no need to route through it."""
    return ActionPeriodMetrics(
        action_id=action_id or uuid.uuid4(),
        eligible_days=eligible,
        completed_days=completed,
        missed_days=missed,
        partial_days=partial,
        completion_rate=Decimal(rate) if rate is not None else None,
        net_score=Decimal(net_score) if net_score is not None else None,
    )


UNDEFINED = metrics(eligible=0)  # zero eligible days -> rate/net_score both None


# --------------------------------------------------------------------------- #
# classify_action_trend — the required output contract
# --------------------------------------------------------------------------- #


def test_every_required_field_is_reachable_from_the_report() -> None:
    """Phase G's required outputs (current/previous completion, delta pp, net score,
    eligible/completed/missed count) are all present, without duplicating any of them —
    they live on `report.current`/`report.previous`."""
    action_id = uuid.uuid4()
    current = metrics(eligible=5, completed=4, missed=1, rate="0.8000", net_score="3.0000")
    previous = metrics(eligible=5, completed=2, missed=3, rate="0.4000", net_score="-1.0000")
    report = classify_action_trend(action_id, current, previous)

    assert report.action_id == action_id
    assert report.current.completion_rate == Decimal("0.8000")  # current period completion
    assert report.previous.completion_rate == Decimal("0.4000")  # previous period completion
    assert report.delta_pp == Decimal("40.00")  # difference in percentage points
    assert report.current.net_score == Decimal("3.0000")  # net score
    assert report.current.eligible_days == 5  # eligible count
    assert report.current.completed_days == 4  # completed count
    assert report.current.missed_days == 1  # missed count


def test_improving_when_delta_meets_the_documented_threshold() -> None:
    current = metrics(eligible=5, rate="0.80", net_score="0")
    previous = metrics(eligible=5, rate="0.75", net_score="0")  # exactly +5.00pp
    report = classify_action_trend(uuid.uuid4(), current, previous)
    assert report.delta_pp == Decimal("5.00")
    assert report.classification is ActionTrendClassification.IMPROVING


def test_declining_when_delta_meets_the_documented_threshold() -> None:
    current = metrics(eligible=5, rate="0.70", net_score="0")
    previous = metrics(eligible=5, rate="0.75", net_score="0")  # exactly -5.00pp
    report = classify_action_trend(uuid.uuid4(), current, previous)
    assert report.delta_pp == Decimal("-5.00")
    assert report.classification is ActionTrendClassification.DECLINING


def test_stable_just_inside_the_threshold_band() -> None:
    current = metrics(eligible=5, rate="0.549", net_score="0")
    previous = metrics(eligible=5, rate="0.500", net_score="0")  # +4.90pp
    report = classify_action_trend(uuid.uuid4(), current, previous)
    assert report.classification is ActionTrendClassification.STABLE


def test_stable_at_exactly_zero_delta() -> None:
    current = metrics(eligible=5, rate="0.60", net_score="0")
    previous = metrics(eligible=5, rate="0.60", net_score="0")
    report = classify_action_trend(uuid.uuid4(), current, previous)
    assert report.delta_pp == Decimal("0.00")
    assert report.classification is ActionTrendClassification.STABLE


def test_insufficient_data_when_current_period_is_undefined() -> None:
    """The action has no eligible days *now* (e.g. deactivated) — there is nothing to
    report a trend about, regardless of how it performed previously."""
    previous = metrics(eligible=5, rate="0.90", net_score="4")
    report = classify_action_trend(uuid.uuid4(), UNDEFINED, previous)
    assert report.classification is ActionTrendClassification.INSUFFICIENT_DATA
    assert report.delta_pp is None


def test_insufficient_data_when_previous_period_is_undefined() -> None:
    """A brand-new action: `compute_trend` would call this "new", but Phase G's
    contract has no separate "new" state - it collapses to INSUFFICIENT_DATA."""
    current = metrics(eligible=5, rate="0.90", net_score="4")
    report = classify_action_trend(uuid.uuid4(), current, UNDEFINED)
    assert report.classification is ActionTrendClassification.INSUFFICIENT_DATA
    assert report.delta_pp is None


def test_insufficient_data_when_both_periods_are_undefined() -> None:
    report = classify_action_trend(uuid.uuid4(), UNDEFINED, UNDEFINED)
    assert report.classification is ActionTrendClassification.INSUFFICIENT_DATA
    assert report.delta_pp is None


def test_delta_pp_is_none_if_and_only_if_classification_is_insufficient_data() -> None:
    """A cross-check invariant, exercised across every case above plus a defined one."""
    cases = [
        (
            metrics(eligible=5, rate="0.8", net_score="0"),
            metrics(eligible=5, rate="0.6", net_score="0"),
        ),
        (UNDEFINED, metrics(eligible=5, rate="0.6", net_score="0")),
        (metrics(eligible=5, rate="0.6", net_score="0"), UNDEFINED),
        (UNDEFINED, UNDEFINED),
    ]
    for current, previous in cases:
        report = classify_action_trend(uuid.uuid4(), current, previous)
        assert (report.delta_pp is None) == (
            report.classification is ActionTrendClassification.INSUFFICIENT_DATA
        )


def test_required_verification_64_to_78_percent_is_improving_at_plus_14pp() -> None:
    current = metrics(eligible=50, rate="0.78", net_score="0")
    previous = metrics(eligible=50, rate="0.64", net_score="0")
    report = classify_action_trend(uuid.uuid4(), current, previous)
    assert report.delta_pp == Decimal("14.00")
    assert report.classification is ActionTrendClassification.IMPROVING


# --------------------------------------------------------------------------- #
# strongest_action / weakest_action — deterministic ranking + tie-breaks
# --------------------------------------------------------------------------- #


def rankable(title: str, *, rate: str, net_score: str = "0", eligible: int = 5) -> RankableAction:
    return RankableAction(
        action_id=uuid.uuid4(),
        title=title,
        metrics=metrics(eligible=eligible, rate=rate, net_score=net_score),
    )


def test_strongest_and_weakest_by_completion_rate() -> None:
    candidates = [
        rankable("AI Learning", rate="0.91"),
        rankable("Sleep", rate="0.52"),
        rankable("Exercise", rate="0.71"),
    ]
    assert strongest_action(candidates).title == "AI Learning"
    assert weakest_action(candidates).title == "Sleep"


def test_tie_on_completion_rate_broken_by_net_score() -> None:
    candidates = [
        rankable("A", rate="0.80", net_score="2"),
        rankable("B", rate="0.80", net_score="5"),  # same rate, higher net_score
    ]
    assert strongest_action(candidates).title == "B"
    assert weakest_action(candidates).title == "A"  # lower net_score is the weaker tie


def test_tie_on_rate_and_net_score_broken_by_alphabetically_first_title() -> None:
    candidates = [
        rankable("Zebra habit", rate="0.80", net_score="2"),
        rankable("Apple habit", rate="0.80", net_score="2"),
        rankable("Mango habit", rate="0.80", net_score="2"),
    ]
    # Both strongest and weakest resolve their identical 3-way tie to the same title:
    # alphabetical-first is a determinism guarantee, not a ranking direction.
    assert strongest_action(candidates).title == "Apple habit"
    assert weakest_action(candidates).title == "Apple habit"


def test_title_tiebreak_is_case_insensitive() -> None:
    candidates = [
        rankable("banana", rate="0.80", net_score="2"),
        rankable("Apple", rate="0.80", net_score="2"),
    ]
    assert strongest_action(candidates).title == "Apple"


def test_actions_with_zero_eligible_days_are_excluded_from_ranking() -> None:
    """An action that was never scheduled this period is neither strong nor weak - it
    is excluded entirely, not silently treated as a 0%."""
    candidates = [
        rankable("Real action", rate="0.50"),
        RankableAction(action_id=uuid.uuid4(), title="Not scheduled", metrics=UNDEFINED),
    ]
    assert strongest_action(candidates).title == "Real action"
    assert weakest_action(candidates).title == "Real action"


def test_empty_candidate_list_returns_none_not_a_fabricated_winner() -> None:
    assert strongest_action([]) is None
    assert weakest_action([]) is None


def test_all_undefined_candidates_returns_none() -> None:
    candidates = [
        RankableAction(action_id=uuid.uuid4(), title="A", metrics=UNDEFINED),
        RankableAction(action_id=uuid.uuid4(), title="B", metrics=UNDEFINED),
    ]
    assert strongest_action(candidates) is None
    assert weakest_action(candidates) is None


def test_single_candidate_is_both_strongest_and_weakest() -> None:
    candidates = [rankable("Only action", rate="0.42")]
    assert strongest_action(candidates).title == "Only action"
    assert weakest_action(candidates).title == "Only action"


def test_ranking_is_deterministic_across_repeated_calls() -> None:
    candidates = [
        rankable("A", rate="0.80", net_score="2"),
        rankable("B", rate="0.80", net_score="2"),
        rankable("C", rate="0.90", net_score="1"),
    ]
    first = strongest_action(candidates)
    second = strongest_action(candidates)
    assert first.action_id == second.action_id == candidates[2].action_id
