"""Rule-based insight generation.

Every insight here is **deterministic**: same metric rows in, same insights out, with no
model involved. Each carries structured ``evidence`` naming the dates and values that
justified it, which is what lets the AI layer cite an insight without inventing numbers.

Also exposes :func:`detect_behavior_patterns`, the read-only pattern analysis backing the
``get_behavior_patterns`` AI tool.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.pagination import PageParams
from app.models.enums import InsightKind, InsightSeverity, InsightStatus
from app.models.insight import Insight
from app.repositories.goal import GoalRepository
from app.repositories.insight import InsightRepository
from app.repositories.metric import DailyMetricRepository, MetricVersionRepository
from app.schemas.insight import InsightUpdate
from app.services.scoring_service import CURRENT_ALGORITHM_VERSION, current_streak

ONE = Decimal("1")

#: A streak must reach this length before it is worth telling someone about.
STREAK_THRESHOLD = 3
#: Recent-vs-previous drop (in absolute score) that counts as slippage.
SLIPPAGE_DELTA = Decimal("0.25")
#: Consecutive scoreless days before a goal is called stalled.
STALL_DAYS = 7
#: Window sizes for the slippage comparison.
SLIPPAGE_WINDOW = 7


@dataclass(slots=True)
class PatternReport:
    """Output of :func:`detect_behavior_patterns` — plain data, no ORM."""

    goal_id: uuid.UUID
    goal_title: str
    period_start: date
    period_end: date
    days_with_data: int = 0
    average_score: Decimal | None = None
    best_weekday: str | None = None
    worst_weekday: str | None = None
    weekday_averages: dict[str, float] = field(default_factory=dict)
    current_streak: int = 0
    longest_streak: int = 0
    trend: str = "insufficient_data"
    observations: list[str] = field(default_factory=list)


WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _mean(values: list[Decimal]) -> Decimal:
    total = sum(values, start=Decimal("0"))
    return (total / Decimal(len(values))).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def longest_streak(scores: dict[date, Decimal]) -> int:
    """Longest run of consecutive perfect days.

    A day with no score breaks the run without contributing to it, matching the rule that
    an undefined day is not a failure.
    """
    if not scores:
        return 0
    best = 0
    run = 0
    cursor = min(scores)
    end = max(scores)
    while cursor <= end:
        value = scores.get(cursor)
        if value is not None and value >= ONE:
            run += 1
            best = max(best, run)
        else:
            run = 0
        cursor += timedelta(days=1)
    return best


def detect_behavior_patterns(
    *,
    goal_id: uuid.UUID,
    goal_title: str,
    scores: dict[date, Decimal],
    period_start: date,
    period_end: date,
) -> PatternReport:
    """Derive weekday tendencies, streaks, and a trend label from daily scores.

    Pure function so it is trivially testable and so the AI tool that exposes it cannot
    accidentally introduce a database read of someone else's data.
    """
    report = PatternReport(
        goal_id=goal_id,
        goal_title=goal_title,
        period_start=period_start,
        period_end=period_end,
        days_with_data=len(scores),
    )
    if not scores:
        report.observations.append("No scored days in this period.")
        return report

    values = list(scores.values())
    report.average_score = _mean(values)
    report.current_streak = current_streak(scores, period_end)
    report.longest_streak = longest_streak(scores)

    # Weekday tendencies
    buckets: dict[int, list[Decimal]] = {}
    for day, value in scores.items():
        buckets.setdefault(day.weekday(), []).append(value)
    averages = {WEEKDAY_NAMES[index]: _mean(vals) for index, vals in sorted(buckets.items())}
    report.weekday_averages = {name: float(value) for name, value in averages.items()}

    if len(averages) >= 2:
        report.best_weekday = max(averages, key=lambda name: averages[name])
        report.worst_weekday = min(averages, key=lambda name: averages[name])
        spread = averages[report.best_weekday] - averages[report.worst_weekday]
        if spread >= Decimal("0.3"):
            report.observations.append(
                f"{report.worst_weekday}s are noticeably weaker than {report.best_weekday}s."
            )

    # Trend: compare the two halves of the window.
    ordered = [scores[day] for day in sorted(scores)]
    if len(ordered) >= 4:
        midpoint = len(ordered) // 2
        earlier = _mean(ordered[:midpoint])
        later = _mean(ordered[midpoint:])
        delta = later - earlier
        if delta >= Decimal("0.1"):
            report.trend = "improving"
        elif delta <= Decimal("-0.1"):
            report.trend = "declining"
        else:
            report.trend = "steady"

    if report.current_streak >= STREAK_THRESHOLD:
        report.observations.append(
            f"Currently on a {report.current_streak}-day run of full completion."
        )
    return report


class InsightService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = InsightRepository(session)
        self.daily = DailyMetricRepository(session)
        self.goals = GoalRepository(session)
        self.versions = MetricVersionRepository(session)

    async def _active_version(self) -> str:
        row = await self.versions.get_active()
        return row.version if row is not None else CURRENT_ALGORITHM_VERSION

    async def generate_for_goal(
        self,
        *,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        period_start: date,
        period_end: date,
        version: str | None = None,
    ) -> list[Insight]:
        """Evaluate every rule for one goal over one window.

        Insights are upserted on ``(user, goal, kind, period)`` so re-running does not
        pile up duplicates. A user's ``acknowledged``/``dismissed`` status is preserved
        when the body has not materially changed.
        """
        goal = await self.goals.get_owned(goal_id, user_id)
        if goal is None:
            raise NotFoundError("Goal not found.")

        algorithm_version = version or await self._active_version()
        rows = await self.daily.list_for_goal_range(
            goal_id, period_start, period_end, algorithm_version, user_id
        )
        scores = {row.metric_date: Decimal(row.score) for row in rows}

        produced: list[Insight] = []
        for candidate in (
            self._streak_rule(scores, period_end),
            self._slippage_rule(scores, period_end),
            self._stalled_rule(scores, period_start, period_end),
            self._consistency_rule(scores),
        ):
            if candidate is None:
                continue
            kind, severity, title, body, evidence = candidate
            insight = await self._upsert(
                user_id=user_id,
                goal_id=goal_id,
                kind=kind,
                severity=severity,
                title=title,
                body=body,
                evidence=evidence,
                period_start=period_start,
                period_end=period_end,
                version=algorithm_version,
            )
            produced.append(insight)

        await self.session.flush()
        return produced

    # ------------------------------------------------------------------ #
    # Rules. Each returns None or (kind, severity, title, body, evidence).
    # ------------------------------------------------------------------ #

    def _streak_rule(
        self, scores: dict[date, Decimal], as_of: date
    ) -> tuple[InsightKind, InsightSeverity, str, str, dict[str, Any]] | None:
        streak = current_streak(scores, as_of)
        if streak < STREAK_THRESHOLD:
            return None
        return (
            InsightKind.STREAK,
            InsightSeverity.INFO,
            f"{streak}-day streak",
            f"You have completed everything for this goal {streak} days running, "
            f"through {as_of.isoformat()}.",
            {"metric": "daily_score", "streak_days": streak, "as_of": as_of.isoformat()},
        )

    def _slippage_rule(
        self, scores: dict[date, Decimal], as_of: date
    ) -> tuple[InsightKind, InsightSeverity, str, str, dict[str, Any]] | None:
        """Recent window materially worse than the window before it."""
        recent_days = [as_of - timedelta(days=offset) for offset in range(SLIPPAGE_WINDOW)]
        prior_days = [
            as_of - timedelta(days=offset) for offset in range(SLIPPAGE_WINDOW, SLIPPAGE_WINDOW * 2)
        ]
        recent = [scores[day] for day in recent_days if day in scores]
        prior = [scores[day] for day in prior_days if day in scores]
        # Require both windows to be reasonably populated before drawing a conclusion.
        if len(recent) < 3 or len(prior) < 3:
            return None

        recent_avg = _mean(recent)
        prior_avg = _mean(prior)
        drop = prior_avg - recent_avg
        if drop < SLIPPAGE_DELTA:
            return None

        return (
            InsightKind.SLIPPAGE,
            InsightSeverity.WARNING,
            "Completion has dropped",
            f"Your average over the last {len(recent)} scored days is {recent_avg}, "
            f"down from {prior_avg} in the {len(prior)} days before that.",
            {
                "metric": "daily_score",
                "recent_average": str(recent_avg),
                "prior_average": str(prior_avg),
                "drop": str(drop),
                "recent_days": len(recent),
                "prior_days": len(prior),
            },
        )

    def _stalled_rule(
        self, scores: dict[date, Decimal], period_start: date, as_of: date
    ) -> tuple[InsightKind, InsightSeverity, str, str, dict[str, Any]] | None:
        """No scored day at all for a while, despite the goal existing."""
        if not scores:
            return None
        last_scored = max(scores)
        gap = (as_of - last_scored).days
        if gap < STALL_DAYS:
            return None
        return (
            InsightKind.STALLED_GOAL,
            InsightSeverity.NOTICE,
            f"No activity for {gap} days",
            f"The last day with any recorded activity for this goal was "
            f"{last_scored.isoformat()}, {gap} days ago.",
            {
                "metric": "daily_score",
                "last_scored_date": last_scored.isoformat(),
                "days_since": gap,
            },
        )

    def _consistency_rule(
        self, scores: dict[date, Decimal]
    ) -> tuple[InsightKind, InsightSeverity, str, str, dict[str, Any]] | None:
        """High average sustained over a meaningful number of days."""
        if len(scores) < 14:
            return None
        average = _mean(list(scores.values()))
        if average < Decimal("0.8"):
            return None
        return (
            InsightKind.CONSISTENCY,
            InsightSeverity.INFO,
            "Strong consistency",
            f"Across {len(scores)} scored days your average completion is {average}.",
            {
                "metric": "daily_score",
                "average": str(average),
                "days_with_data": len(scores),
            },
        )

    # ------------------------------------------------------------------ #
    # Persistence & reads
    # ------------------------------------------------------------------ #

    async def _upsert(
        self,
        *,
        user_id: uuid.UUID,
        goal_id: uuid.UUID | None,
        kind: InsightKind,
        severity: InsightSeverity,
        title: str,
        body: str,
        evidence: dict[str, Any],
        period_start: date,
        period_end: date,
        version: str,
    ) -> Insight:
        existing = await self.repo.find_existing(
            user_id,
            goal_id=goal_id,
            kind=kind,
            period_start=period_start,
            period_end=period_end,
        )
        if existing is not None:
            # Only reset an acknowledged/dismissed insight to `new` if what it says
            # actually changed — otherwise regeneration would nag about old news.
            if existing.body != body:
                existing.status = InsightStatus.NEW
            existing.severity = severity
            existing.title = title
            existing.body = body
            existing.evidence = evidence
            existing.scoring_algorithm_version = version
            return existing

        insight = Insight(
            user_id=user_id,
            goal_id=goal_id,
            kind=kind,
            severity=severity,
            status=InsightStatus.NEW,
            title=title,
            body=body,
            period_start=period_start,
            period_end=period_end,
            evidence=evidence,
            scoring_algorithm_version=version,
        )
        self.repo.add(insight)
        return insight

    async def list_insights(
        self,
        user_id: uuid.UUID,
        *,
        params: PageParams,
        goal_id: uuid.UUID | None = None,
        status: InsightStatus | None = None,
    ) -> tuple[list[Insight], int]:
        total = await self.repo.count_for_user(user_id, goal_id=goal_id, status=status)
        items = await self.repo.list_for_user(
            user_id, goal_id=goal_id, status=status, limit=params.limit, offset=params.offset
        )
        return items, total

    async def get_insight(self, insight_id: uuid.UUID, user_id: uuid.UUID) -> Insight:
        insight = await self.repo.get_owned(insight_id, user_id)
        if insight is None:
            raise NotFoundError("Insight not found.")
        return insight

    async def update_insight(self, insight: Insight, payload: InsightUpdate) -> Insight:
        insight.status = payload.status
        await self.session.flush()
        return insight

    async def behavior_patterns(
        self,
        *,
        user_id: uuid.UUID,
        goal_id: uuid.UUID | None,
        period_start: date,
        period_end: date,
        version: str | None = None,
    ) -> list[PatternReport]:
        """Pattern analysis for one goal or all of the caller's goals."""
        algorithm_version = version or await self._active_version()

        if goal_id is not None:
            goal = await self.goals.get_owned(goal_id, user_id)
            if goal is None:
                raise NotFoundError("Goal not found.")
            goals = [goal]
        else:
            goals = await self.goals.list_for_user(user_id)

        reports: list[PatternReport] = []
        for goal in goals:
            rows = await self.daily.list_for_goal_range(
                goal.id, period_start, period_end, algorithm_version, user_id
            )
            scores = {row.metric_date: Decimal(row.score) for row in rows}
            reports.append(
                detect_behavior_patterns(
                    goal_id=goal.id,
                    goal_title=goal.title,
                    scores=scores,
                    period_start=period_start,
                    period_end=period_end,
                )
            )
        return reports
