"""Orchestrator reliability: validation retry, fail-closed behaviour, breaker, retry policy.

Uses scripted fake providers rather than the mock provider, so each failure mode can be
provoked deterministically. No database and no network.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from app.ai.orchestrator import CircuitBreaker, Orchestrator
from app.ai.provider import LLMMessage, LLMResponse, LLMToolCall, ToolSpec
from app.ai.schemas import ChatAnswerOutput


def valid_payload(answer: str = "You logged 5 of the last 7 days.") -> dict[str, Any]:
    return {
        "answer": answer,
        "facts": [{"id": "f1", "statement": "5 of 7 days logged.", "source": "get_daily_activity"}],
        "interpretations": [
            {"statement": "Consistency is holding.", "fact_ids": ["f1"], "confidence": "medium"}
        ],
        "suggestions": [],
    }


class ScriptedProvider:
    """Returns queued responses in order, recording the transcripts it was given."""

    name = "scripted"

    def __init__(self, responses: list[LLMResponse | Exception]) -> None:
        self._responses = list(responses)
        self.calls: list[list[LLMMessage]] = []

    async def complete(
        self,
        *,
        messages: list[LLMMessage],
        tools: list[ToolSpec],
        response_schema: dict[str, Any] | None = None,
        temperature: float = 0.2,
    ) -> LLMResponse:
        self.calls.append(list(messages))
        if not self._responses:
            raise AssertionError("provider called more times than scripted")
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def fresh_breaker() -> CircuitBreaker:
    return CircuitBreaker(threshold=3, cooldown_seconds=60)


def build(provider: object, **kwargs: Any) -> Orchestrator:
    return Orchestrator(
        provider,  # type: ignore[arg-type]
        breaker=kwargs.pop("breaker", fresh_breaker()),
        **kwargs,
    )


async def run(orchestrator: Orchestrator, content: str = "How am I doing?"):  # noqa: ANN201
    """Run with a context whose session/user are never touched (no tools execute)."""
    from app.ai.tools.registry import ToolExecutionContext

    class _User:
        id = uuid.uuid4()
        timezone = "UTC"

    context = ToolExecutionContext(session=None, user=_User())  # type: ignore[arg-type]
    return await orchestrator.run(
        context=context,
        messages=[LLMMessage(role="user", content=content)],
        response_model=ChatAnswerOutput,
    )


# --------------------------------------------------------------------------- #
# Happy path
# --------------------------------------------------------------------------- #


async def test_valid_first_response_is_accepted() -> None:
    provider = ScriptedProvider([LLMResponse(content=json.dumps(valid_payload()))])
    result = await run(build(provider))

    assert result.ok
    assert isinstance(result.answer, ChatAnswerOutput)
    assert result.answer.answer.startswith("You logged")
    assert len(provider.calls) == 1


async def test_json_wrapped_in_a_markdown_fence_is_parsed() -> None:
    """Code fences are a formatting artefact, not a safety problem."""
    fenced = f"```json\n{json.dumps(valid_payload())}\n```"
    result = await run(build(ScriptedProvider([LLMResponse(content=fenced)])))
    assert result.ok


# --------------------------------------------------------------------------- #
# One corrective retry, then fail closed
# --------------------------------------------------------------------------- #


async def test_invalid_json_gets_one_corrective_retry_then_succeeds() -> None:
    provider = ScriptedProvider(
        [
            LLMResponse(content="this is not json at all"),
            LLMResponse(content=json.dumps(valid_payload())),
        ]
    )
    result = await run(build(provider))

    assert result.ok
    assert len(provider.calls) == 2
    # The corrective nudge was appended, and did not echo the bad output back.
    correction = provider.calls[1][-1]
    assert correction.role == "user"
    assert "rejected" in correction.content
    assert "not json at all" not in correction.content


async def test_two_invalid_responses_fail_closed() -> None:
    """No third attempt, and no model-authored text in the response."""
    provider = ScriptedProvider(
        [LLMResponse(content="garbage one"), LLMResponse(content="garbage two")]
    )
    result = await run(build(provider))

    assert not result.ok
    assert result.answer is None
    assert result.unavailable is not None
    assert result.unavailable.reason == "invalid_output"
    assert result.unavailable.ok is False
    assert len(provider.calls) == 2


async def test_schema_violation_is_retried_then_fails_closed() -> None:
    """Structurally wrong output (missing required field) is not shown to the user."""
    broken = {"facts": [], "interpretations": []}  # no `answer`
    provider = ScriptedProvider(
        [LLMResponse(content=json.dumps(broken)), LLMResponse(content=json.dumps(broken))]
    )
    result = await run(build(provider))
    assert not result.ok
    assert result.unavailable is not None


async def test_unsafe_output_fails_closed_rather_than_being_cleaned_up() -> None:
    """Shaming language must never be repaired and shown — it is discarded."""
    unsafe = valid_payload(answer="Frankly, you failed this week and you are lazy.")
    provider = ScriptedProvider(
        [LLMResponse(content=json.dumps(unsafe)), LLMResponse(content=json.dumps(unsafe))]
    )
    result = await run(build(provider))

    assert not result.ok
    assert result.unavailable is not None
    assert result.unavailable.reason == "invalid_output"
    # The offending text appears nowhere in what we would return.
    assert "lazy" not in result.unavailable.message


async def test_unsafe_output_can_be_corrected_on_the_retry() -> None:
    unsafe = valid_payload(answer="You failed again.")
    provider = ScriptedProvider(
        [
            LLMResponse(content=json.dumps(unsafe)),
            LLMResponse(content=json.dumps(valid_payload())),
        ]
    )
    result = await run(build(provider))
    assert result.ok
    assert "failed" not in result.answer.answer  # type: ignore[union-attr]


async def test_unlinked_interpretation_fails_closed() -> None:
    payload = valid_payload()
    payload["interpretations"] = [
        {"statement": "You are improving.", "fact_ids": ["does-not-exist"]}
    ]
    provider = ScriptedProvider(
        [LLMResponse(content=json.dumps(payload)), LLMResponse(content=json.dumps(payload))]
    )
    result = await run(build(provider))
    assert not result.ok


async def test_foreign_uuid_in_output_fails_closed() -> None:
    """No tool returned this id, so it must not reach the user."""
    payload = valid_payload(answer=f"Your goal {uuid.uuid4()} is going well.")
    provider = ScriptedProvider(
        [LLMResponse(content=json.dumps(payload)), LLMResponse(content=json.dumps(payload))]
    )
    result = await run(build(provider))
    assert not result.ok


async def test_empty_response_fails_closed() -> None:
    provider = ScriptedProvider([LLMResponse(content=""), LLMResponse(content="")])
    result = await run(build(provider))
    assert not result.ok


# --------------------------------------------------------------------------- #
# Provider failures, retry policy, timeouts
# --------------------------------------------------------------------------- #


async def test_transient_provider_error_is_retried_before_any_mutation() -> None:
    """Retrying a read is free, so a flaky first call should not surface to the user."""
    provider = ScriptedProvider(
        [RuntimeError("connection reset"), LLMResponse(content=json.dumps(valid_payload()))]
    )
    result = await run(build(provider))
    assert result.ok
    assert len(provider.calls) == 2


async def test_persistent_provider_error_fails_closed() -> None:
    provider = ScriptedProvider([RuntimeError("down"), RuntimeError("down"), RuntimeError("down")])
    result = await run(build(provider))
    assert not result.ok
    assert result.unavailable is not None
    assert result.unavailable.reason == "provider_error"


async def test_timeout_fails_closed() -> None:
    import asyncio

    class SlowProvider:
        name = "slow"

        async def complete(self, **kwargs: Any) -> LLMResponse:
            await asyncio.sleep(5)
            raise AssertionError("should have timed out")

    result = await run(build(SlowProvider(), timeout_seconds=0.05))
    assert not result.ok
    assert result.unavailable is not None
    assert result.unavailable.reason == "timeout"


async def test_max_iterations_is_bounded() -> None:
    """A model that only ever asks for tools must not loop forever."""

    class ToolLoopProvider:
        name = "looper"

        def __init__(self) -> None:
            self.count = 0

        async def complete(self, **kwargs: Any) -> LLMResponse:
            self.count += 1
            return LLMResponse(
                tool_calls=[LLMToolCall(id=f"c{self.count}", name="does_not_exist", arguments={})]
            )

    provider = ToolLoopProvider()
    result = await run(build(provider, max_iterations=3))

    assert not result.ok
    assert result.unavailable is not None
    assert result.unavailable.reason == "max_iterations"
    assert provider.count == 3


async def test_unknown_tool_is_reported_to_the_model_not_fatal() -> None:
    """A bad tool name should let the model correct course, not abort the request."""
    provider = ScriptedProvider(
        [
            LLMResponse(tool_calls=[LLMToolCall(id="c1", name="no_such_tool", arguments={})]),
            LLMResponse(content=json.dumps(valid_payload())),
        ]
    )
    result = await run(build(provider))

    assert result.ok
    assert [call.name for call in result.tool_invocations] == ["no_such_tool"]
    assert result.tool_invocations[0].ok is False
    # The failure was handed back as a tool message.
    tool_messages = [m for m in provider.calls[1] if m.role == "tool"]
    assert tool_messages and "unknown_tool" in tool_messages[0].content


# --------------------------------------------------------------------------- #
# Circuit breaker
# --------------------------------------------------------------------------- #


def test_breaker_opens_after_threshold_failures() -> None:
    breaker = CircuitBreaker(threshold=3, cooldown_seconds=60)
    assert not breaker.is_open

    for _ in range(2):
        breaker.record_failure()
    assert not breaker.is_open

    breaker.record_failure()
    assert breaker.is_open


def test_breaker_resets_on_success() -> None:
    breaker = CircuitBreaker(threshold=3, cooldown_seconds=60)
    breaker.record_failure()
    breaker.record_failure()
    breaker.record_success()
    breaker.record_failure()
    assert not breaker.is_open


def test_breaker_closes_after_cooldown() -> None:
    """Half-open behaviour: the next call is allowed through once the cooldown elapses."""
    breaker = CircuitBreaker(threshold=1, cooldown_seconds=0.0)
    breaker.record_failure()
    assert not breaker.is_open  # cooldown of zero has already elapsed


async def test_open_breaker_short_circuits_without_calling_the_provider() -> None:
    """A dead provider should fail fast rather than making every request wait."""
    breaker = CircuitBreaker(threshold=1, cooldown_seconds=60)
    breaker.record_failure()
    assert breaker.is_open

    provider = ScriptedProvider([LLMResponse(content=json.dumps(valid_payload()))])
    result = await run(build(provider, breaker=breaker))

    assert not result.ok
    assert result.unavailable is not None
    assert result.unavailable.reason == "circuit_open"
    assert provider.calls == []  # provider was never invoked


async def test_successful_run_records_breaker_success() -> None:
    breaker = CircuitBreaker(threshold=2, cooldown_seconds=60)
    breaker.record_failure()

    provider = ScriptedProvider([LLMResponse(content=json.dumps(valid_payload()))])
    result = await run(build(provider, breaker=breaker))

    assert result.ok
    breaker.record_failure()
    assert not breaker.is_open  # the earlier failure was cleared


# --------------------------------------------------------------------------- #
# Domain errors propagate
# --------------------------------------------------------------------------- #


async def test_domain_errors_from_tools_are_not_swallowed_as_provider_failures() -> None:
    """A NotFoundError is a fact about the user's data, not an AI outage.

    It must surface as its own HTTP status rather than being flattened into a 503.
    """
    from app.core.exceptions import NotFoundError

    class RaisingProvider:
        name = "raiser"

        async def complete(self, **kwargs: Any) -> LLMResponse:
            raise NotFoundError("Goal not found.")

    with pytest.raises(NotFoundError):
        await run(build(RaisingProvider()))
