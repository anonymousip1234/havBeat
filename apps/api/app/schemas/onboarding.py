"""Onboarding request/response DTOs.

Length/count bounds appear twice, deliberately at different tiers:

* Here, generous "sanity ceiling" bounds reject pathological payloads (a list of
  10,000 focus areas, a 50,000-character statement) before they ever reach a service.
* The real product rules - at most 3 categories, 1-2000/1-1000 character statements,
  3-7 actions - live in `app.services.onboarding_service` and are what a client
  actually sees in the error message, because they carry the friendly, on-brand text
  the schema layer cannot express as cleanly as a validator.

This mirrors how the rest of the schema layer works: `ActionCreate.weight` has a
schema-level numeric ceiling, while `MAX_GOALS_PER_USER`-style counting rules live in
the service. Nothing here is enforced twice for its own sake - each tier catches what
the other cannot (schema: shape and scale; service: cross-row state and product copy).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import Field

from app.models.enums import (
    Challenge,
    FocusArea,
    GoalDurationBand,
    LifeStage,
    MotivationStyle,
    OnboardingStage,
    OnboardingStatus,
    ReflectionTimePreference,
)
from app.schemas.action import ActionRead
from app.schemas.common import ORMSchema, Schema
from app.schemas.goal import GoalRead

#: Sanity ceilings only - see module docstring.
_MAX_SELECTION_SANITY = 10
_MAX_ACTIONS_SANITY = 20


class OnboardingStateRead(ORMSchema):
    """The full resumable state: the profile plus its two multi-select answers."""

    id: uuid.UUID
    status: OnboardingStatus
    current_stage: OnboardingStage
    life_stage: LifeStage | None
    focus_areas: list[FocusArea]
    challenges: list[Challenge]
    future_you_statement: str | None
    pride_statement: str | None
    primary_goal_duration_band: GoalDurationBand | None
    primary_goal_id: uuid.UUID | None
    reflection_time_preference: ReflectionTimePreference | None
    reflection_time_custom: str | None
    motivation_style: MotivationStyle | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AboutYouUpdate(Schema):
    life_stage: LifeStage


class FocusAreasUpdate(Schema):
    focus_areas: list[FocusArea] = Field(default_factory=list, max_length=_MAX_SELECTION_SANITY)


class ChallengesUpdate(Schema):
    challenges: list[Challenge] = Field(default_factory=list, max_length=_MAX_SELECTION_SANITY)


class FutureYouUpdate(Schema):
    #: Sanity ceiling well above the service's real 2000-char limit - see module docstring.
    future_you_statement: str = Field(min_length=1, max_length=4000)
    pride_statement: str | None = Field(default=None, max_length=2000)


class OnboardingGoalCreate(Schema):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    duration_band: GoalDurationBand
    #: Optional override of the band's computed default target_date.
    target_date: date | None = None


class OnboardingGoalRead(ORMSchema):
    goal: GoalRead
    #: False when this response is a replay of an already-created onboarding goal
    #: (e.g. a retried request) rather than a new one.
    created: bool


class OnboardingActionItem(Schema):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    weight: Decimal = Field(default=Decimal("1.00"), gt=0, le=Decimal("9999.99"))
    target_quantity: Decimal | None = Field(default=None, gt=0, le=Decimal("999999.999"))
    unit: str | None = Field(default=None, max_length=32)


class OnboardingActionsCreate(Schema):
    #: The onboarding-specific 3-7 rule is enforced in the service, with a friendly
    #: message; `max_length` here is only the sanity ceiling.
    actions: list[OnboardingActionItem] = Field(min_length=1, max_length=_MAX_ACTIONS_SANITY)


class OnboardingActionsRead(ORMSchema):
    actions: list[ActionRead]
    #: False when this response replays the actions already created for this goal.
    created: bool


class OnboardingPreferencesUpdate(Schema):
    reflection_time: ReflectionTimePreference | None = None
    reflection_time_custom: str | None = Field(default=None, max_length=64)
    motivation_style: MotivationStyle | None = None
