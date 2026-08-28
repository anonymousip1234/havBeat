"""LLM provider abstraction.

Two implementations:

* :class:`MockLLMProvider` — the **default**. Deterministic, offline, zero network calls.
  It routes on keywords in the latest user message and emits well-formed, evidence-linked
  structured output derived from whatever the tools actually returned. This is what the
  test suite and CI run against, which is why neither ever needs Azure credentials.
* :class:`AzureOpenAIProvider` — the real thing. Both the ``openai`` and ``azure-identity``
  SDKs are imported **inside** the constructor, never at module scope, so importing this
  module (which `app.ai.orchestrator` always does) cannot fail or reach the network when
  either SDK is absent or unconfigured.

  Authenticates via Microsoft Entra ID by default (a User Assigned Managed Identity when
  deployed, the developer's own `az login` session locally) — see
  :func:`_build_azure_ad_token_provider`. ``AZURE_OPENAI_API_KEY`` is an explicit, optional
  fallback only, never required: the Azure OpenAI resource itself has API-key auth
  disabled (`local_auth_enabled = false`) in every environment by Terraform default, so a
  key would not even authenticate against a real deployed resource unless that were
  deliberately overridden (see docs/infrastructure/terraform.md's Azure OpenAI section).
"""

from __future__ import annotations

import copy
import json
import re
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol, runtime_checkable

from app.core.config import AIProvider, Settings, settings
from app.core.exceptions import AIUnavailableError
from app.core.logging import get_logger

logger = get_logger(__name__)

#: Azure AD scope requested for the bearer token used to call Azure OpenAI as this
#: identity. Matches the "Cognitive Services OpenAI User" RBAC role's own resource
#: audience — see docs/infrastructure/terraform.md's Azure OpenAI section.
AZURE_OPENAI_TOKEN_SCOPE = "https://cognitiveservices.azure.com/.default"


# --------------------------------------------------------------------------- #
# Wire types
# --------------------------------------------------------------------------- #


@dataclass(slots=True)
class LLMMessage:
    """One message in the provider-facing transcript.

    ``tool_calls`` is only meaningful on a ``role="assistant"`` message that itself
    requested tool calls: it must carry the *exact* ids the model issued for them, so a
    provider that requires strict tool-call/tool-result threading (OpenAI/Azure OpenAI:
    every ``role="tool"`` message must follow an assistant message whose own
    ``tool_calls`` array contains a matching id) can reconstruct that assistant message
    correctly on replay. Losing these ids by flattening them into `content` as free text
    — which is invisible to :class:`MockLLMProvider` (it never re-validates message
    shape) but rejected outright by the real API — is exactly the bug this field exists
    to prevent; see :meth:`AzureOpenAIProvider._to_wire`.
    """

    role: str  # system | user | assistant | tool
    content: str
    tool_call_id: str | None = None
    tool_name: str | None = None
    tool_calls: list[LLMToolCall] | None = None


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
        temperature: float | None = None,
    ) -> LLMResponse:
        """One turn. Returns tool calls to execute, or final content to validate.

        ``temperature=None`` means "use the provider's own default" — never assume
        every model accepts an explicit value. Discovered live, not from documentation:
        newer models (e.g. gpt-5-mini) reject any explicit ``temperature`` other than
        their own default (1) with a 400 ``unsupported_value`` error — see
        :meth:`AzureOpenAIProvider.complete`.
        """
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
        temperature: float | None = None,
    ) -> LLMResponse:
        # temperature is unused here — MockLLMProvider's behaviour is a pure
        # function of the transcript, never sampled — accepted only to satisfy
        # the LLMProvider protocol.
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
    """Real Azure OpenAI backend, used only when ``AI_PROVIDER=azure_openai``.

    See this module's own docstring for the authentication model: Microsoft Entra ID by
    default, ``AZURE_OPENAI_API_KEY`` as an explicit, optional fallback only.
    """

    name = "azure_openai"

    def __init__(self, config: Settings | None = None) -> None:
        cfg = config or settings
        if not (cfg.AZURE_OPENAI_ENDPOINT and cfg.AZURE_OPENAI_DEPLOYMENT):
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

        if cfg.AZURE_OPENAI_API_KEY:
            # Explicit, optional fallback — never the default path. Only actually usable
            # against a real deployed resource if `local_auth_enabled` has been
            # deliberately overridden away from Terraform's `false` default; see this
            # module's own docstring.
            self._client = AsyncAzureOpenAI(
                azure_endpoint=cfg.AZURE_OPENAI_ENDPOINT,
                api_key=cfg.AZURE_OPENAI_API_KEY,
                api_version=cfg.AZURE_OPENAI_API_VERSION,
                timeout=cfg.AI_REQUEST_TIMEOUT_SECONDS,
            )
        else:
            self._client = AsyncAzureOpenAI(
                azure_endpoint=cfg.AZURE_OPENAI_ENDPOINT,
                azure_ad_token_provider=_build_azure_ad_token_provider(cfg),
                api_version=cfg.AZURE_OPENAI_API_VERSION,
                timeout=cfg.AI_REQUEST_TIMEOUT_SECONDS,
            )

    async def complete(
        self,
        *,
        messages: list[LLMMessage],
        tools: list[ToolSpec],
        response_schema: dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> LLMResponse:
        payload = [self._to_wire(message) for message in messages]
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": payload,
        }
        if temperature is not None:
            # Omitted entirely, not defaulted to some fixed value, when the caller
            # doesn't ask for one — discovered live: gpt-5-mini (and other newer
            # models) reject any explicit temperature other than their own default
            # (1) with a 400 "unsupported_value" error. Older models (gpt-4o family)
            # do accept an explicit value here; this only sends one when a caller
            # actually wants something other than whatever the selected model's own
            # default happens to be.
            kwargs["temperature"] = temperature
        if tools:
            # `strict: true` here too, alongside `response_format` below — OpenAI/Azure's
            # documented pairing for Structured Outputs + function calling. Leaving tool
            # definitions non-strict while the response format is strict is exactly the
            # combination that produced an indecisive tool-calling loop in live testing
            # (the model never converged on a final answer, exhausting every iteration of
            # the budget on more tool calls instead) — this and `_strict_schema` together
            # resolved it.
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": spec.name,
                        "description": spec.description,
                        "strict": True,
                        "parameters": _strict_schema(spec.parameters),
                    },
                }
                for spec in tools
            ]
            kwargs["tool_choice"] = "auto"
        if response_schema is not None:
            # Real Structured Outputs, not just "some JSON" — `json_object` mode only
            # guarantees syntactically valid JSON, never conformance to our actual field
            # names/shapes, which the model would otherwise have to infer purely from the
            # system prompt's prose. Against a real model that gap is a genuine reliability
            # problem (confirmed live: gpt-4o-mini invented its own field names under plain
            # `json_object` mode and failed schema validation on both the original attempt
            # and the one corrective retry). `strict: true` makes the API itself enforce
            # the schema server-side, so a syntactically-valid-but-wrong-shape response
            # should no longer reach our validator at all.
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": _schema_name(response_schema),
                    "strict": True,
                    "schema": _strict_schema(response_schema),
                },
            }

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
        if message.role == "assistant" and message.tool_calls:
            # The assistant's own tool-call request, replayed with its *original* ids so
            # the `role="tool"` messages that follow (each carrying one of those ids as
            # `tool_call_id`) satisfy the API's required threading. `content` is `None`
            # here to match the shape a real tool-calling completion returns (content and
            # tool_calls are mutually exclusive on that message).
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.name,
                            "arguments": json.dumps(call.arguments),
                        },
                    }
                    for call in message.tool_calls
                ],
            }
        return {"role": message.role, "content": message.content}


def _build_azure_ad_token_provider(cfg: Settings) -> Callable[[], Coroutine[Any, Any, str]]:
    """Construct the async bearer-token callable ``AsyncAzureOpenAI`` expects.

    Factored out of :meth:`AzureOpenAIProvider.__init__` so tests can exercise credential
    construction directly (asserting what it was built with) without needing a real Entra
    ID identity, a network call, or even a real ``AsyncAzureOpenAI`` client — see
    ``tests/unit/test_azure_openai_auth.py``.

    ``DefaultAzureCredential`` resolves to whichever identity is actually available, with
    no code branching on environment required:

    * **Deployed** (a Container App): its attached User Assigned Managed Identity — Azure
      Container Apps sets the ``AZURE_CLIENT_ID`` environment variable to that identity's
      client ID when it's configured as the app's default identity (see
      docs/infrastructure/terraform.md's Managed Identity section for where that client ID
      comes from — Phase 5B's ``modules/identity`` output, unchanged by this migration).
    * **Local development**: falls through ``DefaultAzureCredential``'s own credential
      chain to the developer's own ``az login`` session (via ``AzureCliCredential``) —
      nothing application-specific to configure; ``AZURE_CLIENT_ID`` is simply absent.

    ``managed_identity_client_id`` is passed explicitly here (`cfg.AZURE_CLIENT_ID`, which
    may be ``None``) rather than relying on ``DefaultAzureCredential`` reading
    ``AZURE_CLIENT_ID`` from the process environment itself. Both end up equivalent in
    practice — verified, not assumed, against ``azure-identity``'s own installed docstring:
    *"Defaults to the value of the environment variable AZURE_CLIENT_ID, if any."* — but
    being explicit here means this function's behavior is a direct, visible function of
    ``cfg`` alone, not an implicit dependency on ``os.environ`` a test would have to
    separately monkeypatch.

    Constructing the credential and wrapping it in a token provider makes **no network
    call and acquires no token** — ``get_bearer_token_provider`` only returns a callable;
    the real Azure OpenAI SDK invokes it (and it resolves an identity) lazily, on the
    first actual request. This is why this function is safe to call, and to unit test,
    with no real Azure environment present.
    """
    try:
        from azure.identity.aio import DefaultAzureCredential, get_bearer_token_provider
    except ImportError as exc:  # pragma: no cover - depends on optional extra
        raise AIUnavailableError(
            "AI_PROVIDER=azure_openai without AZURE_OPENAI_API_KEY requires Microsoft Entra "
            "ID authentication, which needs the 'azure' extra (adds azure-identity): "
            "pip install -e '.[azure]'. Alternatively, set AZURE_OPENAI_API_KEY as an "
            "explicit fallback (only usable if the account's local_auth_enabled has been "
            "deliberately overridden)."
        ) from exc

    credential = DefaultAzureCredential(managed_identity_client_id=cfg.AZURE_CLIENT_ID)
    return get_bearer_token_provider(credential, AZURE_OPENAI_TOKEN_SCOPE)


# --------------------------------------------------------------------------- #
# Structured Outputs (strict JSON Schema) support
# --------------------------------------------------------------------------- #

_SCHEMA_NAME_RE = re.compile(r"[^a-zA-Z0-9_-]")


def _schema_name(schema: dict[str, Any]) -> str:
    """A `json_schema.name` the API will accept (``^[a-zA-Z0-9_-]+$``).

    Pydantic's ``model_json_schema()`` always includes the model's own class name as
    ``title`` (e.g. ``"ChatAnswerOutput"``), which already satisfies that pattern; the
    substitution below only guards against a schema built some other way.
    """
    title = schema.get("title") or "response"
    return _SCHEMA_NAME_RE.sub("_", title)


def _strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Tighten a Pydantic v2 JSON Schema into OpenAI/Azure Structured Outputs' strict
    form, without needing the originating Pydantic model.

    Strict mode requires **every** property of **every** object node — top-level and
    nested, via ``$defs`` — to appear in that node's ``required`` list, including ones
    Pydantic considers optional (it only lists fields *without* a default there).
    Optionality still round-trips correctly because every optional field in
    ``app.ai.schemas`` is already typed ``X | None``, which Pydantic already renders as
    an ``anyOf`` union with ``null`` — strict mode only needs the key to be *present*
    (as `null` when unset), never that it holds a non-null value. ``additionalProperties:
    false`` is normally already present here too (every ``AIBase`` subclass sets
    ``extra="forbid"``), but is set defensively in case a schema without that config
    ever reaches this function.
    """
    tightened = copy.deepcopy(schema)

    def _tighten(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                node["required"] = list(node["properties"].keys())
                node.setdefault("additionalProperties", False)
            for value in node.values():
                _tighten(value)
        elif isinstance(node, list):
            for item in node:
                _tighten(item)

    _tighten(tightened)
    return tightened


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
