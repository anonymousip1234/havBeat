"""LLM provider abstraction.

Two implementations:

* :class:`MockLLMProvider` — the **default**. Deterministic, offline, zero network calls.
  It routes on keywords in the latest user message and emits well-formed, evidence-linked
  structured output derived from whatever the tools actually returned. This is what the
  test suite and CI run against, which is why neither ever needs Azure credentials.
* :class:`AzureOpenAIProvider` — the real thing. The ``openai`` SDK is imported **inside**
  the constructor, never at module scope, so importing this module (which
  `app.ai.orchestrator` always does) cannot fail or reach the network when the SDK is
  absent or unconfigured.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol, runtime_checkable

from app.core.config import AIProvider, Settings, settings
from app.core.exceptions import AIUnavailableError
from app.core.logging import get_logger

logger = get_logger(__name__)


# --------------------------------------------------------------------------- #
# Wire types
# --------------------------------------------------------------------------- #


@dataclass(slots=True)
class LLMMessage:
    """One message in the provider-facing transcript."""

    role: str  # system | user | assistant | tool
    content: str
    tool_call_id: str | None = None
    tool_name: str | None = None


@dataclass(slots=True)
class ToolSpec:
    """A tool as advertised to the model."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(slots=True)
class LLMToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(slots=True)
class LLMResponse:
    """Either tool calls or final content — never both meaningfully populated."""

    content: str | None = None
    tool_calls: list[LLMToolCall] = field(default_factory=list)
    model: str | None = None
    finish_reason: str | None = None

    @property
    def wants_tools(self) -> bool:
        return bool(self.tool_calls)


@runtime_checkable
class LLMProvider(Protocol):
    """What the orchestrator needs from any model backend."""

    name: str

    async def complete(
        self,
        *,
        messages: list[LLMMessage],
        tools: list[ToolSpec],
        response_schema: dict[str, Any] | None = None,
        temperature: float = 0.2,
    ) -> LLMResponse:
        """One turn. Returns tool calls to execute, or final content to validate."""
        ...


# --------------------------------------------------------------------------- #
# Mock provider
# --------------------------------------------------------------------------- #


class MockLLMProvider:
    """Deterministic stand-in for a real model.

    Behaviour is a pure function of the transcript, so tests are reproducible and no
    network is ever touched. It genuinely exercises the orchestrator: it asks for tool
    calls on the first turn, then composes structured output from the tool results that
    came back, so a broken tool or a broken safety rule still fails the test.
    """

    name = "mock"

    #: Keyword -> tool name. Checked in order, first match wins per group. Deliberately
    #: ahead of the generic "week"/"weekly" route below (which stays bound to
    #: `get_weekly_metrics` for ordinary chat, unchanged): a weekly-summary request is
    #: triggered by `app.ai.prompts.weekly_summary_request`'s distinctive wording, not by
    #: an ordinary chat message, so this must win whenever it appears at all.
    WEEKLY_INTELLIGENCE_KEYWORDS: tuple[str, ...] = ("retrospective", "weekly intelligence")

    #: Keyword -> tool name. Checked in order, first match wins per group.
    READ_ROUTES: tuple[tuple[tuple[str, ...], str], ...] = (
        (("pattern", "trend", "habit", "weekday", "consistent"), "get_behavior_patterns"),
        (
            ("personalize", "tailor", "motivat", "future you", "life stage"),
            "get_personalization_context",
        ),
        (("week", "weekly"), "get_weekly_metrics"),
        (("month", "monthly"), "get_monthly_metrics"),
        (("reflection", "journal", "wrote", "felt"), "get_reflections"),
        (("today", "yesterday", "daily", "activity"), "get_daily_activity"),
        (("action", "task", "step"), "get_actions"),
        (("goal", "goals", "progress"), "get_user_goals"),
    )

    def __init__(self, *, model: str = "mock-deterministic-v1") -> None:
        self.model = model

    async def complete(
        self,
        *,
        messages: list[LLMMessage],
        tools: list[ToolSpec],
        response_schema: dict[str, Any] | None = None,
        temperature: float = 0.2,
    ) -> LLMResponse:
        available = {spec.name for spec in tools}
        tool_results = [msg for msg in messages if msg.role == "tool"]
        latest_user = self._latest_user_text(messages)

        # First turn: decide which tool(s) to call.
        if not tool_results:
            planned = self._plan_tool_calls(latest_user, available)
            if planned:
                return LLMResponse(tool_calls=planned, model=self.model, finish_reason="tool_calls")

        # Subsequent turn: compose the answer from what the tools returned.
        return LLMResponse(
            content=self._compose(latest_user, tool_results, response_schema),
            model=self.model,
            finish_reason="stop",
        )

    # -- planning ------------------------------------------------------- #

    def _plan_tool_calls(self, text: str, available: set[str]) -> list[LLMToolCall]:
        lowered = text.lower()
        calls: list[LLMToolCall] = []

        mutation = self._plan_mutation(lowered, text, available)
        if mutation is not None:
            calls.append(mutation)
            return calls

        intelligence = self._plan_weekly_intelligence(lowered, text, available)
        if intelligence is not None:
            calls.append(intelligence)
            return calls

        for keywords, tool_name in self.READ_ROUTES:
            if tool_name in available and any(word in lowered for word in keywords):
                calls.append(
                    LLMToolCall(
                        id=f"call_{len(calls)}_{tool_name}",
                        name=tool_name,
                        arguments=self._default_args(tool_name),
                    )
                )
                break

        if not calls and "get_user_goals" in available:
            # Always ground the answer in *something* real rather than answering blind.
            calls.append(
                LLMToolCall(
                    id="call_0_get_user_goals",
                    name="get_user_goals",
                    arguments=self._default_args("get_user_goals"),
                )
            )
        return calls

    def _plan_mutation(
        self, lowered: str, original: str, available: set[str]
    ) -> LLMToolCall | None:
        """Route explicit create/update phrasing to a mutation tool.

        The resulting tool call produces only a *proposal*; see
        `app.ai.tools.mutation_tools`.
        """
        wants_create = any(word in lowered for word in ("create", "add", "start", "set up"))
        wants_update = any(word in lowered for word in ("update", "change", "rename", "adjust"))

        quoted = _first_quoted(original)

        if wants_create and "action" in lowered and "create_action" in available:
            goal_id = _first_uuid(original)
            if goal_id is not None:
                return LLMToolCall(
                    id="call_0_create_action",
                    name="create_action",
                    arguments={
                        "goal_id": goal_id,
                        "title": quoted or "New action",
                        "weight": 1.0,
                    },
                )
        if wants_create and "goal" in lowered and "create_goal" in available:
            return LLMToolCall(
                id="call_0_create_goal",
                name="create_goal",
                arguments={"title": quoted or "New goal"},
            )
        if wants_update and "action" in lowered and "update_action" in available:
            action_id = _first_uuid(original)
            if action_id is not None:
                args: dict[str, Any] = {"action_id": action_id}
                if quoted:
                    args["title"] = quoted
                return LLMToolCall(id="call_0_update_action", name="update_action", arguments=args)
        return None

    def _plan_weekly_intelligence(
        self, lowered: str, original: str, available: set[str]
    ) -> LLMToolCall | None:
        """Route a weekly-summary request to `get_weekly_intelligence` (Phase I/J).

        Triggered by `WEEKLY_INTELLIGENCE_KEYWORDS`, which `app.ai.prompts.
        weekly_summary_request` deliberately uses so this route always wins for that
        flow, ahead of the generic "week"/"weekly" -> `get_weekly_metrics` route used by
        ordinary chat (unchanged). The goal id is extracted the same way
        `_plan_mutation` already extracts one — there is no other channel for a tool
        argument to reach this deterministic router.
        """
        if "get_weekly_intelligence" not in available:
            return None
        if not any(word in lowered for word in self.WEEKLY_INTELLIGENCE_KEYWORDS):
            return None
        goal_id = _first_uuid(original)
        if goal_id is None:
            return None
        return LLMToolCall(
            id="call_0_get_weekly_intelligence",
            name="get_weekly_intelligence",
            arguments={"goal_id": goal_id},
        )

    @staticmethod
    def _default_args(tool_name: str) -> dict[str, Any]:
        """Minimal arguments. `user_id` is never included — it is injected server-side."""
        if tool_name in {
            "get_daily_activity",
            "get_weekly_metrics",
            "get_monthly_metrics",
            "get_behavior_patterns",
            "get_reflections",
        }:
            return {"days": 30}
        return {}

    # -- composing ------------------------------------------------------ #

    def _compose(
        self,
        question: str,
        tool_results: list[LLMMessage],
        response_schema: dict[str, Any] | None,
    ) -> str:
        """Build structured JSON grounded in the tool payloads.

        Facts are generated from the tool output, and every interpretation cites a real
        fact id, so the safety layer's evidence check passes for legitimate answers while
        still being able to fail for a genuinely broken one.
        """
        schema_title = (response_schema or {}).get("title", "ChatAnswerOutput")

        if schema_title == "WeeklySummaryOutput":
            grounded = self._compose_weekly_summary(tool_results)
            if grounded is not None:
                return json.dumps(grounded)
            # No `get_weekly_intelligence` result to ground on (e.g. a vague
            # weekly-summary-shaped question that never triggered it) - fall through to
            # the generic path below, which is still grounded in whatever *did* run.

        facts: list[dict[str, Any]] = []
        for index, result in enumerate(tool_results[:5], start=1):
            summary = self._summarise(result)
            facts.append(
                {
                    "id": f"f{index}",
                    "statement": summary,
                    "source": result.tool_name or "tool",
                }
            )

        if not facts:
            facts.append(
                {
                    "id": "f1",
                    "statement": "No stored activity was available for this request.",
                    "source": "none",
                }
            )

        interpretations = [
            {
                "statement": "This reflects the activity recorded so far for the period requested.",
                "fact_ids": [facts[0]["id"]],
                "confidence": "medium",
            }
        ]
        suggestions = [
            {
                "statement": "You could keep logging daily so the picture stays accurate.",
                "rationale": "More complete logs make the scores more meaningful.",
            }
        ]

        base: dict[str, Any] = {
            "facts": facts,
            "interpretations": interpretations,
            "suggestions": suggestions,
        }

        if schema_title == "WeeklySummaryOutput":
            today = date.today()
            base |= {
                "headline": "Your week in review",
                "summary": self._prose(question, facts),
                "period_start": str(today.replace(day=1)),
                "period_end": str(today),
            }
        elif schema_title == "ActionPlanOutput":
            base |= {
                "goal_title": _first_quoted(question) or "Your goal",
                "rationale": "A small, daily, checkable set of steps is easiest to sustain.",
                "steps": [
                    {"title": "Spend 15 minutes on it", "weight": 1.0},
                    {"title": "Note one sentence about how it went", "weight": 1.0},
                ],
            }
        else:
            base["answer"] = self._prose(question, facts)

        return json.dumps(base)

    def _compose_weekly_summary(self, tool_results: list[LLMMessage]) -> dict[str, Any] | None:
        """Ground a `WeeklySummaryOutput` in a real `get_weekly_intelligence` result.

        Every fact's ``value`` is copied verbatim from the tool payload — never rounded
        into a different underlying number, never estimated, never carried over from a
        previous run. Returns ``None`` when no such tool result exists, so the caller can
        fall back rather than fabricate one.
        """
        payload = self._find_tool_payload(tool_results, "get_weekly_intelligence")
        if payload is None:
            return None

        goal_title = payload.get("goal_title") or "your goal"
        period_start = payload.get("period_start")
        period_end = payload.get("period_end")

        if not payload.get("has_data"):
            no_data_facts = [
                {
                    "id": "f1",
                    "statement": f"No eligible actions were scored for '{goal_title}' this period.",
                    "source": "get_weekly_intelligence",
                    "period_start": period_start,
                    "period_end": period_end,
                }
            ]
            return {
                "headline": "Not enough data yet",
                "summary": (
                    f"There is nothing recorded for '{goal_title}' this period, so there is "
                    "no trend to describe yet."
                ),
                "period_start": period_start,
                "period_end": period_end,
                "facts": no_data_facts,
                "interpretations": [
                    {
                        "statement": (
                            "There is not enough recorded activity yet to describe a trend."
                        ),
                        "fact_ids": ["f1"],
                        "confidence": "low",
                    }
                ],
                "suggestions": [],
            }

        facts: list[dict[str, Any]] = []
        interpretations: list[dict[str, Any]] = []

        def add_fact(statement: str, *, value: float | None = None, unit: str | None = None) -> str:
            fact_id = f"f{len(facts) + 1}"
            facts.append(
                {
                    "id": fact_id,
                    "statement": statement,
                    "source": "get_weekly_intelligence",
                    "value": value,
                    "unit": unit,
                    "period_start": period_start,
                    "period_end": period_end,
                }
            )
            return fact_id

        overall = payload.get("overall_completion_rate")
        if overall is not None:
            fid = add_fact(
                f"Overall completion rate for '{goal_title}' was {round(overall * 100)}% "
                "this period.",
                value=overall,
                unit="ratio",
            )
            interpretations.append(
                {
                    "statement": (
                        f"'{goal_title}' finished the period at {round(overall * 100)}% "
                        "overall completion."
                    ),
                    "fact_ids": [fid],
                    "confidence": "high",
                }
            )

        strongest = payload.get("strongest_action")
        if strongest is not None and strongest.get("completion_rate") is not None:
            rate = round(strongest["completion_rate"] * 100)
            fid = add_fact(
                f"{strongest['title']} had the highest completion rate this period, at {rate}%.",
                value=strongest["completion_rate"],
                unit="ratio",
            )
            interpretations.append(
                {
                    "statement": f"{strongest['title']} has been your strongest action this period.",
                    "fact_ids": [fid],
                    "confidence": "high",
                }
            )

        weakest = payload.get("weakest_action")
        if weakest is not None and weakest.get("completion_rate") is not None:
            rate = round(weakest["completion_rate"] * 100)
            fid = add_fact(
                f"{weakest['title']} had the lowest completion rate this period, at {rate}%.",
                value=weakest["completion_rate"],
                unit="ratio",
            )
            interpretations.append(
                {
                    "statement": (
                        f"{weakest['title']} has been your least consistent action this period."
                    ),
                    "fact_ids": [fid],
                    "confidence": "high",
                }
            )

        improving = list(payload.get("improving_actions") or [])
        if improving:
            titles = ", ".join(item["title"] for item in improving[:5])
            fid = add_fact(
                f"{len(improving)} action(s) improved compared with the previous period: {titles}.",
                value=float(len(improving)),
                unit="count",
            )
            interpretations.append(
                {
                    "statement": (
                        f"{titles} moved in a positive direction compared with the previous period."
                    ),
                    "fact_ids": [fid],
                    "confidence": "medium",
                }
            )

        declining = list(payload.get("declining_actions") or [])
        if declining:
            titles = ", ".join(item["title"] for item in declining[:5])
            fid = add_fact(
                f"{len(declining)} action(s) declined compared with the previous period: {titles}.",
                value=float(len(declining)),
                unit="count",
            )
            interpretations.append(
                {
                    "statement": f"{titles} dropped compared with the previous period.",
                    "fact_ids": [fid],
                    "confidence": "medium",
                }
            )

        if not facts:
            # `has_data` was true but nothing else was populated - should not normally
            # happen, but falling back rather than emitting an empty summary is safer.
            return None

        suggestions: list[dict[str, Any]] = []
        if weakest is not None:
            suggestions.append(
                {
                    "statement": (
                        f"You may want to examine whether the current target for "
                        f"{weakest['title']} is still realistic."
                    ),
                    "rationale": (
                        "A target that no longer fits daily life is easy to miss even with "
                        "real intent."
                    ),
                }
            )

        return {
            "headline": f"Weekly review for {goal_title}",
            "summary": self._prose("", facts),
            "period_start": period_start,
            "period_end": period_end,
            "facts": facts,
            "interpretations": interpretations,
            "suggestions": suggestions,
        }

    @staticmethod
    def _find_tool_payload(tool_results: list[LLMMessage], tool_name: str) -> dict[str, Any] | None:
        """The real ``result`` object from the named tool's call, or ``None``.

        Mirrors :meth:`_summarise`'s JSON-unwrapping — tool results arrive wrapped as
        ``{"tool": ..., "result": {...}}`` by :func:`app.ai.prompts.tool_result_message`.
        """
        for result in tool_results:
            if result.tool_name != tool_name:
                continue
            first_line = result.content.split("\n", 1)[0]
            try:
                envelope = json.loads(first_line)
            except (ValueError, TypeError):
                continue
            if isinstance(envelope, dict) and envelope.get("tool") == tool_name:
                payload = envelope.get("result")
                if isinstance(payload, dict):
                    return payload
        return None

    @staticmethod
    def _prose(question: str, facts: list[dict[str, Any]]) -> str:
        lead = facts[0]["statement"]
        return f"Based on your recorded data: {lead}"

    @staticmethod
    def _summarise(result: LLMMessage) -> str:
        """One sentence describing a tool payload, without inventing numbers.

        Tool results arrive wrapped as ``{"tool": ..., "result": {...}}`` by
        :func:`app.ai.prompts.tool_result_message`, so the envelope is unwrapped before
        looking for the collection the tool returned. The count is copied from the payload
        and never estimated.
        """
        tool = result.tool_name or "tool"
        # A reflections payload has prose appended after the JSON; take the first line.
        first_line = result.content.split("\n", 1)[0]
        try:
            payload = json.loads(first_line)
        except (ValueError, TypeError):
            return f"{tool} returned data."

        if isinstance(payload, dict) and "result" in payload:
            payload = payload["result"]

        if isinstance(payload, dict):
            for key in (
                "items",
                "goals",
                "actions",
                "reflections",
                "days",
                "patterns",
                "weeks",
                "months",
            ):
                value = payload.get(key)
                if isinstance(value, list):
                    return f"{tool} returned {len(value)} record(s)."
            if "error" in payload:
                return f"{tool} could not return data."
        if isinstance(payload, list):
            return f"{tool} returned {len(payload)} record(s)."
        return f"{tool} returned data."

    @staticmethod
    def _latest_user_text(messages: list[LLMMessage]) -> str:
        """The most recent user turn, reduced to the content inside `<user_text>`.

        Mirrors what a well-behaved model does: only the delimited block is the user's own
        words. Reading the surrounding scaffolding instead would make the mock respond to
        our own prompt text (including the `label="..."` attribute) rather than to the user.
        """
        for message in reversed(messages):
            if message.role == "user":
                return _extract_user_text(message.content)
        return ""


# --------------------------------------------------------------------------- #
# Azure OpenAI provider
# --------------------------------------------------------------------------- #


class AzureOpenAIProvider:
    """Real Azure OpenAI backend, used only when ``AI_PROVIDER=azure_openai``."""

    name = "azure_openai"

    def __init__(self, config: Settings | None = None) -> None:
        cfg = config or settings
        if not (
            cfg.AZURE_OPENAI_ENDPOINT and cfg.AZURE_OPENAI_API_KEY and cfg.AZURE_OPENAI_DEPLOYMENT
        ):
            raise AIUnavailableError("Azure OpenAI is selected but not fully configured.")

        # Imported here, not at module scope: `openai` is an optional dependency and this
        # module is always imported, including in tests that never touch Azure.
        try:
            from openai import AsyncAzureOpenAI
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            raise AIUnavailableError(
                "AI_PROVIDER=azure_openai requires the 'azure' extra: pip install -e '.[azure]'"
            ) from exc

        self.model = cfg.AZURE_OPENAI_DEPLOYMENT
        self._client = AsyncAzureOpenAI(
            azure_endpoint=cfg.AZURE_OPENAI_ENDPOINT,
            api_key=cfg.AZURE_OPENAI_API_KEY,
            api_version=cfg.AZURE_OPENAI_API_VERSION,
            timeout=cfg.AI_REQUEST_TIMEOUT_SECONDS,
        )

    async def complete(
        self,
        *,
        messages: list[LLMMessage],
        tools: list[ToolSpec],
        response_schema: dict[str, Any] | None = None,
        temperature: float = 0.2,
    ) -> LLMResponse:
        payload = [self._to_wire(message) for message in messages]
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": payload,
            "temperature": temperature,
        }
        if tools:
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": spec.name,
                        "description": spec.description,
                        "parameters": spec.parameters,
                    },
                }
                for spec in tools
            ]
            kwargs["tool_choice"] = "auto"
        if response_schema is not None:
            # Ask for strict JSON so the validation step has something parseable.
            kwargs["response_format"] = {"type": "json_object"}

        try:
            completion = await self._client.chat.completions.create(**kwargs)
        except Exception as exc:  # noqa: BLE001 - provider SDK raises many types
            logger.warning("azure_openai_call_failed", extra={"error": str(exc)})
            raise AIUnavailableError("The language model backend could not be reached.") from exc

        choice = completion.choices[0]
        raw_calls = getattr(choice.message, "tool_calls", None) or []
        calls: list[LLMToolCall] = []
        for raw in raw_calls:
            try:
                arguments = json.loads(raw.function.arguments or "{}")
            except ValueError:
                arguments = {}
            if not isinstance(arguments, dict):
                arguments = {}
            calls.append(
                LLMToolCall(
                    id=raw.id or uuid.uuid4().hex, name=raw.function.name, arguments=arguments
                )
            )

        return LLMResponse(
            content=choice.message.content,
            tool_calls=calls,
            model=completion.model,
            finish_reason=choice.finish_reason,
        )

    @staticmethod
    def _to_wire(message: LLMMessage) -> dict[str, Any]:
        if message.role == "tool":
            return {
                "role": "tool",
                "content": message.content,
                "tool_call_id": message.tool_call_id or "unknown",
            }
        return {"role": message.role, "content": message.content}


# --------------------------------------------------------------------------- #
# Factory
# --------------------------------------------------------------------------- #


def build_provider(config: Settings | None = None) -> LLMProvider:
    """Return the configured provider.

    Defaults to the mock provider, so a fresh checkout, the test suite, and CI all work
    with no credentials at all.
    """
    cfg = config or settings
    if cfg.AI_PROVIDER is AIProvider.AZURE_OPENAI:
        return AzureOpenAIProvider(cfg)
    return MockLLMProvider()


_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_QUOTED_RE = re.compile(r"['\"“‘]([^'\"”’]{1,200})['\"”’]")
_USER_TEXT_RE = re.compile(r"<user_text[^>]*>(.*?)</user_text>", re.DOTALL | re.IGNORECASE)


def _extract_user_text(content: str) -> str:
    """Return the concatenated `<user_text>` blocks, or the raw content if there are none."""
    blocks = _USER_TEXT_RE.findall(content)
    if not blocks:
        return content
    return "\n".join(block.strip() for block in blocks)


def _first_uuid(text: str) -> str | None:
    match = _UUID_RE.search(text)
    return match.group(0) if match else None


def _first_quoted(text: str) -> str | None:
    match = _QUOTED_RE.search(text)
    return match.group(1).strip() if match else None
