"""Weekly Intelligence (Phase I): the deterministic evidence step between the metrics
engine and (a later phase's) AI interpretation.

Nothing here computes a new number — this module only calls `ScoringService` /
`MetricsService` (Phases C-G) and reshapes their already-correct, already-tested outputs
into one evidence bundle. No LLM, no natural-language content, no re-ranking:
strongest/weakest/classification are read verbatim from `ScoringService.
weekly_action_trend_report`, never recomputed here.

Ownership is verified once, by the caller's `OwnedGoal` dependency (or equivalent), the
same way `DashboardService` is used — every method here takes an already-verified
`Goal`, not a bare `goal_id`.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.goal import Goal
from app.schemas.dashboard import TrendPoint
from app.schemas.intelligence import ActionEvidence, WeeklyIntelligence
from app.services.metrics_service import MetricsService
from app.services.scoring_service import (
    ActionTrendClassification,
    ActionTrendReport,
    ScoringService,
    TrendResult,
    classification_from_trend,
    current_local_date,
    resolve_timezone,
    week_start_for,
)


class WeeklyIntelligenceService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.scoring = ScoringService(session)
        self.metrics = MetricsService(session)

    async def weekly_intelligence(
        self,
        *,
        goal: Goal,
        user_id: uuid.UUID,
        timezone_name: str,
        week_start: date | None = None,
        version: str | None = None,
    ) -> WeeklyIntelligence:
        """The evidence bundle for one ISO week (Monday-anchored), defaulting to the
        caller's current local week.

        `week_start` lets a caller (or a future AI tool) ask for an earlier week's
        intelligence exactly as it was computed then — same "explicit period, no
        implicit now" discipline every other read-side method in this codebase follows.
        """
        tz = resolve_timezone(timezone_name)
        today_local = current_local_date(tz)
        target_week_start = week_start or week_start_for(today_local)
        target_week_end = target_week_start + timedelta(days=6)
        resolved_version = version or await self.metrics.active_version()

        rows, _ = await self.metrics.weekly_metrics(
            goal_id=goal.id,
            user_id=user_id,
            start=target_week_start,
            end=target_week_start,
            version=resolved_version,
        )
        row = next((r for r in rows if r.week_start_date == target_week_start), None)
        has_data = row is not None and row.completion_rate is not None

        trend_result = await self.metrics.weekly_trend(
            goal_id=goal.id, user_id=user_id, week_start=target_week_start, version=resolved_version
        )

        report = await self.scoring.weekly_action_trend_report(
            goal_id=goal.id,
            user_id=user_id,
            week_start=target_week_start,
            timezone_name=timezone_name,
        )
        action_rows = await self.scoring.actions.list_for_goal(
            goal.id, user_id, include_deleted=True
        )
        titles = {action.id: action.title for action in action_rows}

        evidence_by_id = {
            entry.action_id: _action_evidence(entry, titles.get(entry.action_id, "(removed)"))
            for entry in report.actions
        }
        by_classification: dict[ActionTrendClassification, list[ActionEvidence]] = {
            classification: [] for classification in ActionTrendClassification
        }
        for evidence in evidence_by_id.values():
            by_classification[ActionTrendClassification(evidence.classification)].append(evidence)
        for bucket in by_classification.values():
            bucket.sort(key=lambda item: item.title.casefold())

        strongest = (
            evidence_by_id.get(report.strongest.action_id) if report.strongest is not None else None
        )
        weakest = (
            evidence_by_id.get(report.weakest.action_id) if report.weakest is not None else None
        )

        return WeeklyIntelligence(
            goal_id=goal.id,
            goal_title=goal.title,
            period_start=target_week_start,
            period_end=target_week_end,
            scoring_algorithm_version=resolved_version,
            has_data=has_data,
            overall_completion_rate=(
                Decimal(row.completion_rate)
                if row is not None and row.completion_rate is not None
                else None
            ),
            net_action_score=(
                Decimal(row.net_action_score)
                if row is not None and row.net_action_score is not None
                else None
            ),
            eligible_action_count=row.eligible_action_count if row is not None else None,
            completed_action_count=row.completed_action_count if row is not None else None,
            missed_action_count=row.missed_action_count if row is not None else None,
            trend=_trend_point(trend_result),
            strongest_action=strongest,
            weakest_action=weakest,
            improving_actions=by_classification[ActionTrendClassification.IMPROVING],
            declining_actions=by_classification[ActionTrendClassification.DECLINING],
            stable_actions=by_classification[ActionTrendClassification.STABLE],
            insufficient_data_actions=by_classification[
                ActionTrendClassification.INSUFFICIENT_DATA
            ],
        )


def _trend_point(trend: TrendResult) -> TrendPoint:
    return TrendPoint(
        current_rate=trend.current_rate,
        previous_rate=trend.previous_rate,
        delta_percentage_points=trend.delta_pp,
        classification=classification_from_trend(trend).value,
    )


def _action_evidence(report: ActionTrendReport, title: str) -> ActionEvidence:
    return ActionEvidence(
        action_id=report.action_id,
        title=title,
        eligible_count=report.current.eligible_days,
        completed_count=report.current.completed_days,
        missed_count=report.current.missed_days,
        completion_rate=report.current.completion_rate,
        previous_completion_rate=report.previous.completion_rate,
        net_score=report.current.net_score,
        delta_percentage_points=report.delta_pp,
        classification=report.classification.value,
    )
