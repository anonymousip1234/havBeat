"""Response shapes for the Goal Analysis Dashboard (Phase H).

Every field here is either read straight off an already-computed, already-tested engine
result (Phases C-G) or a thin presentational reshaping of one — nothing in this module
computes a score. `None` always means "not applicable" (zero eligible actions, no
previous period, not yet elapsed, ...), never a fabricated 0 — see
`app/services/dashboard_service.py` for how each field is resolved. No natural-language
content appears anywhere here (Section 22 — that is a later phase).
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field


class TrendPoint(BaseModel):
    """A percentage-point comparison between two periods — mirrors
    `scoring_service.TrendResult`, relabelled onto the same four-state vocabulary
    `ActionTrendClassification` uses (see `classification_from_trend`), so a week's,
    a month's, and an action's trend are all described the same way. Built from a
    `TrendResult` by each service that needs one (`DashboardService`,
    `WeeklyIntelligenceService`) rather than by a constructor here, so this module —
    like every other file under `app/schemas/` — stays a plain DTO with no dependency
    on `app/services/*`.
    """

    current_rate: Decimal | None = Field(
        default=None, description="This period's completion rate, in [0, 1]. `null` if undefined."
    )
    previous_rate: Decimal | None = Field(
        default=None, description="The comparable prior period's completion rate."
    )
    delta_percentage_points: Decimal | None = Field(
        default=None,
        description=(
            "current_rate - previous_rate, already expressed in percentage points "
            '(e.g. 14.00 means "+14 percentage points", never "+14%"). `null` iff '
            "classification is INSUFFICIENT_DATA."
        ),
    )
    classification: str = Field(
        description="IMPROVING | DECLINING | STABLE | INSUFFICIENT_DATA — see docs/api.md."
    )


class TodaySnapshot(BaseModel):
    """ "How am I doing today?" — Daily Momentum (DAS) and Daily Achievement (completion
    rate), for the caller's current local date."""

    local_date: date
    has_data: bool = Field(description="False when this goal had zero eligible actions today.")
    momentum: Decimal | None = Field(default=None, description="Daily Action Score (DAS).")
    achievement: Decimal | None = Field(
        default=None, description="Unweighted completion rate for today, in [0, 1]."
    )
    eligible_action_count: int | None = None
    completed_action_count: int | None = None
    missed_action_count: int | None = None


class WeekSnapshot(BaseModel):
    """ "How consistent am I [this week]?" and "Am I improving?" — this ISO week's
    Achievement, Net Action Score, and trend against the immediately preceding week."""

    week_start: date
    week_end: date
    has_data: bool
    achievement: Decimal | None = None
    net_action_score: Decimal | None = None
    trend: TrendPoint


class WeekPoint(BaseModel):
    """One row of a weekly breakdown — "Week 1", "Week 2", ..."""

    label: str
    week_start: date
    week_end: date
    achievement: Decimal | None = None


class MonthSnapshot(BaseModel):
    """ "How consistent am I [this month]?" — this period's Achievement, Net Action
    Score, and its own weekly breakdown.

    `period_kind` is always exactly `"calendar_month"` here (`DashboardService` always
    requests the calendar-month view for this panel) — carried through explicitly so the
    frontend never has to assume which period convention produced these numbers, per
    METRICS CONTRACT §10's "never silently mix" rule.
    """

    period_kind: str
    period_start: date
    period_end: date
    has_data: bool
    achievement: Decimal | None = None
    net_action_score: Decimal | None = None
    weeks: list[WeekPoint] = Field(default_factory=list)


class ActionCompletion(BaseModel):
    """ "Which actions am I doing well?" / "Where am I struggling?" — one action's
    current-week performance and trend."""

    action_id: uuid.UUID
    title: str
    eligible_count: int
    completed_count: int
    missed_count: int
    completion_rate: Decimal | None = None
    net_score: Decimal | None = None
    classification: str = Field(description="IMPROVING | DECLINING | STABLE | INSUFFICIENT_DATA")


class ActionsSummary(BaseModel):
    strongest: ActionCompletion | None = Field(
        default=None, description="`null` when no action had any eligible day this week."
    )
    weakest: ActionCompletion | None = None
    items: list[ActionCompletion] = Field(default_factory=list)


class TrendSection(BaseModel):
    """The dedicated Week 1-4 trend strip and its percentage-point change (last shown
    week vs. Week 1)."""

    weeks: list[WeekPoint] = Field(default_factory=list)
    change: TrendPoint | None = Field(
        default=None, description="`null` when fewer than 2 weeks are available to compare."
    )


class GoalAnalysisDashboard(BaseModel):
    """The full Goal Analysis Dashboard response for one goal."""

    goal_id: uuid.UUID
    goal_title: str
    scoring_algorithm_version: str
    today: TodaySnapshot
    week: WeekSnapshot
    month: MonthSnapshot
    actions: ActionsSummary
    trend: TrendSection
