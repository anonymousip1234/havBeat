"""Structured-output contracts for the AI layer.

The model never returns free prose that we display verbatim. It returns a validated
structure separating three different kinds of claim:

* **Facts** — numbers that came out of a tool call. Each has an id and names its source.
* **Interpretations** — what the facts might mean. Each **must** cite at least one fact id;
  `app.ai.safety` rejects any interpretation that does not.
* **Suggestions** — what the user might do next, phrased as an offer, never a directive.

Separating these is what makes the output auditable: a reader can always ask "which
number is this based on?" and get an answer.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AIBase(BaseModel):
    """All AI payloads forbid unknown fields.

    Structured output is the trust boundary with the model; silently accepting extra keys
    would let unvalidated content ride along into storage.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class FactItem(AIBase):
    """One observation traceable to tool output."""

    id: str = Field(
        min_length=1,
        max_length=32,
        description="Short local identifier, e.g. 'f1', referenced by interpretations.",
    )
    statement: str = Field(min_length=1, max_length=500)
    #: Which tool produced the underlying data.
    source: str = Field(min_length=1, max_length=64)
    #: Optional numeric value, so a UI can render it without re-parsing prose.
    value: float | None = None
    unit: str | None = Field(default=None, max_length=32)
    period_start: date | None = None
    period_end: date | None = None


class InterpretationItem(AIBase):
    """A reading of the facts. Must be evidence-linked."""

    statement: str = Field(min_length=1, max_length=800)
    #: Ids of the facts supporting this claim. Enforced non-empty here *and* checked
    #: against the actual fact list by the safety layer.
    fact_ids: Annotated[list[str], Field(min_length=1, max_length=10)]
    confidence: Literal["low", "medium", "high"] = "medium"

    @field_validator("fact_ids")
    @classmethod
    def _no_blank_ids(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value if item and item.strip()]
        if not cleaned:
            raise ValueError("fact_ids must contain at least one non-empty id")
        return cleaned


class SuggestionItem(AIBase):
    """An optional next step, framed as a choice rather than an instruction."""

    statement: str = Field(min_length=1, max_length=500)
    rationale: str | None = Field(default=None, max_length=500)
    #: Set when the suggestion corresponds to a concrete proposed change awaiting
    #: confirmation, so a UI can link the two.
    related_proposal_id: str | None = Field(default=None, max_length=64)


class AIStructuredAnswer(AIBase):
    """Common shape shared by every structured answer the assistant produces."""

    facts: Annotated[list[FactItem], Field(max_length=20)] = Field(default_factory=list)
    interpretations: Annotated[list[InterpretationItem], Field(max_length=10)] = Field(
        default_factory=list
    )
    suggestions: Annotated[list[SuggestionItem], Field(max_length=5)] = Field(default_factory=list)

    def fact_ids(self) -> set[str]:
        return {fact.id for fact in self.facts}

    def all_text(self) -> list[str]:
        """Every human-readable string, for the safety scanners to sweep."""
        parts: list[str] = []
        for fact in self.facts:
            parts.append(fact.statement)
        for interpretation in self.interpretations:
            parts.append(interpretation.statement)
        for suggestion in self.suggestions:
            parts.append(suggestion.statement)
            if suggestion.rationale:
                parts.append(suggestion.rationale)
        return parts


class ChatAnswerOutput(AIStructuredAnswer):
    """Answer to a conversational question."""

    answer: str = Field(
        min_length=1,
        max_length=2000,
        description="The prose reply shown to the user.",
    )

    def all_text(self) -> list[str]:
        return [self.answer, *super().all_text()]


class WeeklySummaryOutput(AIStructuredAnswer):
    """A retrospective over one week."""

    headline: str = Field(min_length=1, max_length=200)
    summary: str = Field(min_length=1, max_length=2000)
    period_start: date
    period_end: date

    def all_text(self) -> list[str]:
        return [self.headline, self.summary, *super().all_text()]


class ActionPlanStep(AIBase):
    """One proposed action inside a plan. Compose-only — writes nothing."""

    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    weight: float = Field(default=1.0, gt=0, le=100)
    target_quantity: float | None = Field(default=None, gt=0)
    unit: str | None = Field(default=None, max_length=32)


class ActionPlanOutput(AIStructuredAnswer):
    """A suggested set of actions for a goal. Purely advisory.

    Producing this writes nothing at all — not even a proposal. The user must explicitly
    ask for each action to be created, which goes through `create_action` and therefore
    through the proposal-and-confirm flow.
    """

    goal_title: str = Field(min_length=1, max_length=200)
    rationale: str = Field(min_length=1, max_length=1000)
    steps: Annotated[list[ActionPlanStep], Field(min_length=1, max_length=8)]

    def all_text(self) -> list[str]:
        texts = [self.goal_title, self.rationale, *super().all_text()]
        for step in self.steps:
            texts.append(step.title)
            if step.description:
                texts.append(step.description)
        return texts


class AIUnavailableResponse(AIBase):
    """The fail-closed answer.

    Returned whenever the provider errors, times out, trips the circuit breaker, produces
    output that will not validate twice in a row, or produces output that fails a safety
    check. It deliberately contains no model-authored text.
    """

    ok: Literal[False] = False
    reason: str = Field(
        default="unavailable",
        description="Coarse machine-readable cause; never includes model output.",
    )
    message: str = Field(
        default=(
            "I could not put together a reliable answer just now. Nothing in your data has "
            "changed. Please try again in a moment."
        )
    )
