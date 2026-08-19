"""Structured evidence for Weekly Intelligence (Phase I).

`WeeklyIntelligence` is the "Evidence" step of the architecture Section 22 of the
product spec requires:

    Action Logs -> Deterministic Metrics Engine -> Evidence -> AI Interpretation -> Insight

Everything in this module is produced by `app/services/intelligence_service.py` from
already-computed, already-tested engine results (Phases C-G) — nothing here is
calculated by an LLM, and nothing here is natural language. It exists to be *cited*, not
read aloud: a later phase's AI interpretation step consumes this object and is expected
to ground every claim it makes in a field from it (Section 23's evidence requirement),
never inventing a number this object doesn't already contain.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas.dashboard import TrendPoint


class ActionEvidence(BaseModel):
    """One action's deterministic evidence for a period — METRICS CONTRACT §11-15.

    Self-contained: citing "Sleep dropped 23 percentage points, from 75% to 52%" needs
    nothing beyond one `ActionEvidence` record — `completion_rate`,
    `previous_completion_rate`, and `delta_percentage_points` are all present together
    rather than requiring a second lookup.
    """

    action_id: uuid.UUID
    title: str
    eligible_count: int
    completed_count: int
    missed_count: int
    completion_rate: Decimal | None = Field(
        default=None, description="This period's completion rate, in [0, 1]."
    )
    previous_completion_rate: Decimal | None = Field(
        default=None, description="The immediately preceding comparable period's completion rate."
    )
    net_score: Decimal | None = None
    delta_percentage_points: Decimal | None = Field(
        default=None,
        description='Already in percentage-point units (14.00 means "+14 percentage points").',
    )
    classification: str = Field(
        description="IMPROVING | DECLINING | STABLE | INSUFFICIENT_DATA — see docs/api.md."
    )


class WeeklyIntelligence(BaseModel):
    """The full deterministic weekly evidence bundle for one goal.

    `overall_completion_rate` and `net_action_score` are the goal-level sum-based
    weekly figures (METRICS CONTRACT §7-8); `trend` is the comparison against the
    immediately preceding week (§12, §20). `strongest_action`/`weakest_action` use the
    same deterministic ranking as the dashboard (§16-17, Phase G) — this object never
    re-ranks independently, so an AI interpretation step can never disagree with the
    dashboard about who is winning. `improving_actions`/`declining_actions`/
    `stable_actions`/`insufficient_data_actions` partition every action potentially
    eligible this week exhaustively, by `ActionTrendClassification` — every action
    appears in exactly one list, none is silently dropped. Each action list is sorted by
    title for a stable, reproducible ordering (not a ranking).

    `has_data=False` means the goal had zero eligible actions this week at all — every
    numeric field is then `None`, never a fabricated 0, matching the "absence is not
    failure" rule the whole scoring engine follows.
    """

    goal_id: uuid.UUID
    goal_title: str
    period_start: date = Field(description="Monday of the ISO week this evidence covers.")
    period_end: date = Field(description="Sunday of the ISO week this evidence covers.")
    scoring_algorithm_version: str
    has_data: bool

    overall_completion_rate: Decimal | None = None
    net_action_score: Decimal | None = None
    eligible_action_count: int | None = None
    completed_action_count: int | None = None
    missed_action_count: int | None = None

    trend: TrendPoint = Field(description="This week vs. the immediately preceding week.")

    strongest_action: ActionEvidence | None = None
    weakest_action: ActionEvidence | None = None
    improving_actions: list[ActionEvidence] = Field(default_factory=list)
    declining_actions: list[ActionEvidence] = Field(default_factory=list)
    stable_actions: list[ActionEvidence] = Field(default_factory=list)
    insufficient_data_actions: list[ActionEvidence] = Field(default_factory=list)
