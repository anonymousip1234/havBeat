"""The tool-calling loop.

Reliability design, and the reasoning behind each piece:

* **Timeout** — the whole run is wrapped in one deadline, not per-call, so a model that
  loops through cheap calls still cannot hold a request open indefinitely.
* **Retry with backoff, but only before any mutation.** Retrying a read is free; retrying
  after a mutation tool has run risks a second proposal row. The loop tracks whether a
  non-idempotent step has executed and stops retrying once one has.
* **Circuit breaker** — a simple in-process counter. After N consecutive provider failures
  the breaker opens and subsequent calls fail immediately for a cooldown, so a provider
  outage degrades fast instead of making every request wait for its timeout.
* **Structured-output validation with exactly one corrective retry**, then **fail closed**.
  If the model cannot produce schema-valid, safety-passing output twice, the user gets a
  generic :class:`~app.ai.schemas.AIUnavailableResponse` and no model-authored text.

Safety failures are never repaired. We do not edit unsafe output into something acceptable;
we discard it.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from app.ai import prompts, safety
from app.ai.provider import LLMMessage, LLMProvider, LLMResponse, ToolSpec, build_provider
from app.ai.schemas import AIStructuredAnswer, AIUnavailableResponse
from app.ai.tools.registry import (
    ToolExecutionContext,
    ToolInputError,
    UnknownToolError,
    get_registry,
)
from app.core.config import settings
from app.core.exceptions import DomainError
from app.core.logging import get_correlation_id, get_logger

logger = get_logger(__name__)

AnswerT = TypeVar("AnswerT", bound=AIStructuredAnswer)

#: Backoff schedule for retryable, pre-mutation provider failures.
RETRY_BACKOFF_SECONDS: tuple[float, ...] = (0.2, 0.6)


# --------------------------------------------------------------------------- #
# Circuit breaker
# --------------------------------------------------------------------------- #


class CircuitBreaker:
    """Minimal in-process breaker: N consecutive failures open it for a cooldown.

    Deliberately per-process and in-memory. A shared/distributed breaker would need Redis,
    which is out of scope; per-process is enough to stop one worker hammering a dead
    provider.
    """

    def __init__(self, *, threshold: int, cooldown_seconds: float) -> None:
        self.threshold = threshold
        self.cooldown_seconds = cooldown_seconds
        self._failures = 0
        self._opened_at: float | None = None

    @property
    def is_open(self) -> bool:
        if self._opened_at is None:
            return False
        if time.monotonic() - self._opened_at >= self.cooldown_seconds:
            # Cooldown elapsed: half-open, let the next call through.
            self._opened_at = None
            self._failures = 0
            return False
        return True

    def record_success(self) -> None:
        self._failures = 0
        self._opened_at = None

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self.threshold and self._opened_at is None:
            self._opened_at = time.monotonic()
            logger.warning(
                "ai_circuit_breaker_opened",
                extra={"failures": self._failures, "cooldown": self.cooldown_seconds},
            )

    def reset(self) -> None:
        self._failures = 0
        self._opened_at = None


#: Shared breaker for the default provider.
_breaker = CircuitBreaker(
    threshold=settings.AI_CIRCUIT_BREAKER_THRESHOLD,
    cooldown_seconds=settings.AI_CIRCUIT_BREAKER_COOLDOWN_SECONDS,
)


def get_breaker() -> CircuitBreaker:
    return _breaker


# --------------------------------------------------------------------------- #
# Result types
# --------------------------------------------------------------------------- #


@dataclass(slots=True)
class ToolInvocation:
    name: str
    ok: bool
    detail: str | None = None


@dataclass(slots=True)
class OrchestratorResult:
    """Outcome of one run."""

    #: Validated structured answer, or None when we failed closed.
    answer: AIStructuredAnswer | None
    #: Set when ``answer`` is None.
    unavailable: AIUnavailableResponse | None
    tool_invocations: list[ToolInvocation] = field(default_factory=list)
    proposal_ids: list[uuid.UUID] = field(default_factory=list)
    provider: str = "unknown"
    model: str | None = None
    latency_ms: int = 0

    @property
    def ok(self) -> bool:
        return self.answer is not None


class Orchestrator:
    """Runs one request against the model, executing tools as asked."""

    def __init__(
        self,
        provider: LLMProvider | None = None,
        *,
        breaker: CircuitBreaker | None = None,
        max_iterations: int | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        self.provider = provider or build_provider()
        self.breaker = breaker or get_breaker()
        self.max_iterations = max_iterations or settings.AI_MAX_TOOL_ITERATIONS
        self.timeout_seconds = timeout_seconds or settings.AI_REQUEST_TIMEOUT_SECONDS

    # ------------------------------------------------------------------ #
    # Public entry point
    # ------------------------------------------------------------------ #

    async def run(
        self,
        *,
        context: ToolExecutionContext,
        messages: list[LLMMessage],
        response_model: type[AnswerT],
        include_mutation_tools: bool = True,
    ) -> OrchestratorResult:
        """Execute the loop and return a validated answer, or fail closed.

        Never raises for provider problems: a failure becomes an
        :class:`AIUnavailableResponse` in the result. Genuine programming errors still
        propagate.
        """
        started = time.monotonic()

        if self.breaker.is_open:
            logger.warning("ai_request_rejected_circuit_open")
            return self._unavailable("circuit_open", started)

        try:
            async with asyncio.timeout(self.timeout_seconds):
                return await self._run_inner(
                    context=context,
                    messages=messages,
                    response_model=response_model,
                    include_mutation_tools=include_mutation_tools,
                    started=started,
                )
        except TimeoutError:
            self.breaker.record_failure()
            logger.warning("ai_request_timeout", extra={"timeout": self.timeout_seconds})
            return self._unavailable("timeout", started)
        except DomainError:
            # Ownership/validation failures raised by a tool are real answers about the
            # user's data, not provider failures. Let them surface as normal HTTP errors.
            raise
        except Exception:  # noqa: BLE001 - fail closed on anything unexpected
            self.breaker.record_failure()
            logger.exception("ai_request_failed")
            return self._unavailable("provider_error", started)

    # ------------------------------------------------------------------ #
    # Loop
    # ------------------------------------------------------------------ #

    async def _run_inner(
        self,
        *,
        context: ToolExecutionContext,
        messages: list[LLMMessage],
        response_model: type[AnswerT],
        include_mutation_tools: bool,
        started: float,
    ) -> OrchestratorResult:
        registry = get_registry()
        definitions = registry.definitions(include_mutations=include_mutation_tools)
        specs = [
            ToolSpec(
                name=definition.name,
                description=definition.description,
                parameters=definition.json_schema(),
            )
            for definition in definitions
        ]
        schema = response_model.model_json_schema()

        transcript = list(messages)
        invocations: list[ToolInvocation] = []
        safety_context = safety.SafetyContext()
        # Every id the user legitimately owns is allowed in output.
        safety_context.allow(context.user_id)

        #: Once a non-idempotent tool has run we must not replay the provider call.
        mutation_executed = False
        model_name: str | None = None
        correction_used = False

        for _iteration in range(self.max_iterations):
            response = await self._complete(
                transcript, specs, schema, allow_retry=not mutation_executed
            )
            model_name = response.model or model_name

            if response.wants_tools:
                transcript.append(
                    LLMMessage(
                        role="assistant",
                        # Carries the model's own tool-call ids via `tool_calls` (not
                        # flattened into `content`) so a provider that requires strict
                        # tool-call/tool-result threading can replay this message
                        # correctly — see `LLMMessage.tool_calls`'s docstring.
                        content="",
                        tool_calls=list(response.tool_calls),
                    )
                )
                for call in response.tool_calls:
                    definition = registry.get(call.name)
                    if definition is not None and definition.mutating:
                        mutation_executed = True

                    payload, invocation = await self._execute_tool(
                        registry, call.name, call.arguments, context
                    )
                    invocations.append(invocation)
                    safety_context.allow_many(payload)
                    transcript.append(
                        LLMMessage(
                            role="tool",
                            content=self._render_tool_payload(call.name, payload),
                            tool_call_id=call.id,
                            tool_name=call.name,
                        )
                    )
                continue

            # No tool calls: this should be the final answer.
            validated, error_detail = self._validate(response, response_model, safety_context)
            if validated is not None:
                self.breaker.record_success()
                return OrchestratorResult(
                    answer=validated,
                    unavailable=None,
                    tool_invocations=invocations,
                    proposal_ids=list(context.mutations_proposed),
                    provider=self.provider.name,
                    model=model_name,
                    latency_ms=self._elapsed_ms(started),
                )

            if correction_used:
                # Second failure. Fail closed rather than looping — repeated invalid output
                # means the model is not going to get there, and we will not show partial
                # or unsafe content.
                logger.warning("ai_output_rejected_twice", extra={"detail": error_detail})
                self.breaker.record_failure()
                return self._unavailable(
                    "invalid_output",
                    started,
                    invocations=invocations,
                    proposal_ids=list(context.mutations_proposed),
                )

            correction_used = True
            transcript.append(
                LLMMessage(
                    role="user",
                    content=prompts.corrective_retry_message(error_detail or "invalid output"),
                )
            )

        logger.warning("ai_max_iterations_exhausted", extra={"iterations": self.max_iterations})
        return self._unavailable(
            "max_iterations",
            started,
            invocations=invocations,
            proposal_ids=list(context.mutations_proposed),
        )

    # ------------------------------------------------------------------ #
    # Provider call with bounded retry
    # ------------------------------------------------------------------ #

    async def _complete(
        self,
        transcript: list[LLMMessage],
        specs: list[ToolSpec],
        schema: dict[str, Any],
        *,
        allow_retry: bool,
    ) -> LLMResponse:
        """Call the provider, retrying with backoff only when it is safe to do so.

        ``allow_retry`` is False once a mutation tool has executed: replaying the call could
        produce a duplicate proposal, and a duplicate proposal is a real (if recoverable)
        user-visible defect.
        """
        attempts = len(RETRY_BACKOFF_SECONDS) + 1 if allow_retry else 1
        last_error: Exception | None = None

        for attempt in range(attempts):
            try:
                return await self.provider.complete(
                    messages=transcript, tools=specs, response_schema=schema
                )
            except Exception as exc:  # noqa: BLE001 - provider SDKs raise broadly
                last_error = exc
                if attempt + 1 >= attempts:
                    break
                delay = RETRY_BACKOFF_SECONDS[attempt]
                logger.info(
                    "ai_provider_retry",
                    extra={"attempt": attempt + 1, "delay": delay, "error": str(exc)},
                )
                await asyncio.sleep(delay)

        assert last_error is not None
        raise last_error

    # ------------------------------------------------------------------ #
    # Tool execution
    # ------------------------------------------------------------------ #

    async def _execute_tool(
        self,
        registry: Any,
        name: str,
        arguments: dict[str, Any],
        context: ToolExecutionContext,
    ) -> tuple[Any, ToolInvocation]:
        """Run one tool, converting expected failures into data the model can react to.

        A bad tool call is not a request failure: telling the model "that tool does not
        exist" or "that argument is invalid" lets it correct course, which is strictly
        better than aborting the user's request.
        """
        try:
            result = await registry.execute(name, arguments, context)
            return result.model_dump(mode="json"), ToolInvocation(name=name, ok=True)
        except UnknownToolError as exc:
            return {"error": "unknown_tool", "detail": str(exc)}, ToolInvocation(
                name=name, ok=False, detail="unknown_tool"
            )
        except ToolInputError as exc:
            return {"error": "invalid_arguments", "detail": exc.detail}, ToolInvocation(
                name=name, ok=False, detail="invalid_arguments"
            )
        except DomainError as exc:
            # e.g. NotFoundError for a goal the user does not own. Surfaced to the model as
            # a plain result so it can say "I could not find that" instead of guessing.
            return {"error": exc.code, "detail": exc.message}, ToolInvocation(
                name=name, ok=False, detail=exc.code
            )
        except ValueError as exc:
            return {"error": "invalid_request", "detail": str(exc)}, ToolInvocation(
                name=name, ok=False, detail="invalid_request"
            )

    @staticmethod
    def _render_tool_payload(tool_name: str, payload: Any) -> str:
        """Serialise a tool result, wrapping any user-authored prose it contains.

        A tool that returns reflections sets ``contains_user_text``, which routes its bodies
        through the `<user_text>` delimiters instead of straight into the transcript.
        """
        if isinstance(payload, dict) and payload.get("contains_user_text"):
            reflections = payload.get("reflections") or []
            wrapped = prompts.reflections_block(
                [item for item in reflections if isinstance(item, dict)]
            )
            scaffold = {
                key: value
                for key, value in payload.items()
                if key not in {"reflections", "contains_user_text"}
            }
            return f"{prompts.tool_result_message(tool_name, scaffold)}\n\n{wrapped}"
        return prompts.tool_result_message(tool_name, payload)

    # ------------------------------------------------------------------ #
    # Validation + safety
    # ------------------------------------------------------------------ #

    def _validate(
        self,
        response: LLMResponse,
        response_model: type[AnswerT],
        safety_context: safety.SafetyContext,
    ) -> tuple[AnswerT | None, str | None]:
        """Parse, schema-validate, then safety-check. Returns (answer, error_detail)."""
        raw = (response.content or "").strip()
        if not raw:
            return None, "response was empty"

        payload = self._extract_json(raw)
        if payload is None:
            return None, "response was not valid JSON"

        try:
            answer = response_model.model_validate(payload)
        except PydanticValidationError as exc:
            errors = exc.errors()
            if not errors:
                return None, "schema validation failed"
            first = errors[0]
            location = ".".join(str(part) for part in first["loc"])
            return None, f"schema validation failed at '{location}': {first['msg']}"

        try:
            safety.enforce(answer, safety_context)
        except safety.SafetyViolation as violation:
            logger.warning(
                "ai_safety_rejected",
                extra={
                    "rule": violation.rule,
                    "detail": violation.detail,
                    "correlation_id": get_correlation_id(),
                },
            )
            return None, f"{violation.rule}: {violation.detail}"

        return answer, None

    @staticmethod
    def _extract_json(raw: str) -> dict[str, Any] | None:
        """Parse JSON, tolerating a markdown code fence around it.

        Fences are a common formatting artefact rather than a safety problem, so we strip
        them; anything else malformed is rejected.
        """
        text = raw
        if text.startswith("```"):
            lines = [line for line in text.splitlines() if not line.strip().startswith("```")]
            text = "\n".join(lines).strip()
        try:
            parsed = json.loads(text)
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #

    @staticmethod
    def _elapsed_ms(started: float) -> int:
        return int((time.monotonic() - started) * 1000)

    def _unavailable(
        self,
        reason: str,
        started: float,
        *,
        invocations: list[ToolInvocation] | None = None,
        proposal_ids: list[uuid.UUID] | None = None,
    ) -> OrchestratorResult:
        return OrchestratorResult(
            answer=None,
            unavailable=AIUnavailableResponse(reason=reason),
            tool_invocations=invocations or [],
            proposal_ids=proposal_ids or [],
            provider=self.provider.name,
            model=None,
            latency_ms=self._elapsed_ms(started),
        )


def structured_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON Schema for a response model, used when asking for structured output."""
    return model.model_json_schema()
