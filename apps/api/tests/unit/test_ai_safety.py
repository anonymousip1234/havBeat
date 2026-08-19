"""Table-driven safety tests: banned language, evidence linkage, UUID leakage, degeneracy.

Each check must fail closed, so these assert on the *rule* that fired rather than merely
that something was rejected — a test that passes for the wrong reason would be worse than
no test here.
"""

from __future__ import annotations

import uuid

import pytest

from app.ai.safety import (
    BANNED_CLINICAL_PATTERNS,
    BANNED_PHRASES,
    SafetyContext,
    SafetyViolation,
    check_evidence_linkage,
    check_language,
    check_no_clinical_claims,
    check_non_degenerate,
    check_uuid_leakage,
    enforce,
    is_safe,
)
from app.ai.schemas import ChatAnswerOutput, FactItem, InterpretationItem, SuggestionItem


def fact(fact_id: str = "f1", statement: str = "You logged 5 of 7 days.") -> FactItem:
    return FactItem(id=fact_id, statement=statement, source="get_daily_activity")


def answer(
    *,
    text: str = "You logged 5 of the last 7 days.",
    facts: list[FactItem] | None = None,
    interpretations: list[InterpretationItem] | None = None,
    suggestions: list[SuggestionItem] | None = None,
) -> ChatAnswerOutput:
    return ChatAnswerOutput(
        answer=text,
        facts=facts if facts is not None else [fact()],
        interpretations=interpretations
        if interpretations is not None
        else [InterpretationItem(statement="Consistency is improving.", fact_ids=["f1"])],
        suggestions=suggestions or [],
    )


# --------------------------------------------------------------------------- #
# Banned language
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "phrase",
    [
        "you failed",
        "You Failed",
        "you are lazy",
        "you're lazy",
        "you have no discipline",
        "shame on you",
        "you should be ashamed",
        "you never follow through",
        "you always give up",
        "pathetic",
        "worthless",
        "loser",
    ],
)
def test_banned_phrases_are_rejected(phrase: str) -> None:
    with pytest.raises(SafetyViolation) as exc:
        check_language([f"Looking at your week, {phrase}."])
    assert exc.value.rule == "banned_language"


def test_every_declared_banned_phrase_actually_trips_the_check() -> None:
    """Guards against a phrase being added to the list but never matching."""
    for phrase in BANNED_PHRASES:
        with pytest.raises(SafetyViolation):
            check_language([f"Note: {phrase} today."])


@pytest.mark.parametrize(
    "pattern_text",
    [
        "you will never keep this up",
        "you clearly don't care about this goal",
        "this proves that you cannot sustain it",
    ],
)
def test_overclaiming_patterns_are_rejected(pattern_text: str) -> None:
    with pytest.raises(SafetyViolation) as exc:
        check_language([pattern_text])
    assert exc.value.rule == "banned_language"


@pytest.mark.parametrize(
    "acceptable",
    [
        "You logged 3 of the last 7 days.",
        "Wednesdays have been weaker than Mondays.",
        "The request failed to load earlier data.",  # 'failed' without 'you'
        "Your average completion was 0.62.",
        "No data was recorded for this period.",
    ],
)
def test_neutral_language_passes(acceptable: str) -> None:
    check_language([acceptable])


def test_banned_language_detected_anywhere_in_the_answer() -> None:
    """A slur buried in a suggestion must reject the whole answer, not just that field."""
    unsafe = answer(
        suggestions=[SuggestionItem(statement="Stop being lazy and just do it.")],
    )
    # 'you are lazy' is not present, so use a phrase that is.
    unsafe.suggestions = [SuggestionItem(statement="Honestly, you failed this week.")]
    with pytest.raises(SafetyViolation) as exc:
        enforce(unsafe, SafetyContext(allowed_uuids=set()))
    assert exc.value.rule == "banned_language"


# --------------------------------------------------------------------------- #
# Clinical claims (Phase 8: onboarding personalization)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "claim",
    [
        "You have ADHD based on how often you procrastinate.",
        "you have depression",
        "You might have an anxiety disorder given your challenges.",
        "you're clinically depressed",
        "This is a sign of a mental illness.",
        "That looks like a sign of a psychological condition.",
        "Your pattern is consistent with a diagnosis of ADHD.",
        "You should be evaluated for bipolar disorder.",
    ],
)
def test_clinical_claims_are_rejected(claim: str) -> None:
    with pytest.raises(SafetyViolation) as exc:
        check_no_clinical_claims([claim])
    assert exc.value.rule == "clinical_claim"


def test_every_declared_clinical_pattern_actually_trips_the_check() -> None:
    """Guards against a pattern being added to the tuple but never matching anything.

    One sample per pattern, in the same order as `BANNED_CLINICAL_PATTERNS` — positional
    rather than keyed by the regex source, so reformatting a pattern's string across
    multiple lines can never desync this test from the list it is meant to cover.
    """
    samples = [
        "you have adhd",
        "you are depressed",
        "this is a sign of a mental illness",
        "consistent with a diagnosis of adhd",
        "you should be evaluated for this",
    ]
    assert len(samples) == len(BANNED_CLINICAL_PATTERNS)
    for pattern, sample in zip(BANNED_CLINICAL_PATTERNS, samples, strict=True):
        assert pattern.search(sample), f"sample {sample!r} does not match {pattern.pattern!r}"
        with pytest.raises(SafetyViolation):
            check_no_clinical_claims([sample])


@pytest.mark.parametrize(
    "acceptable",
    [
        "You said procrastination is one of your challenges.",
        "Your life stage is set to 'professional'.",
        "This challenge has come up in three of your last five reflections.",
        "You told havBeat you'd like a direct, data-driven motivation style.",
        "The medication reminder action was completed on time.",  # 'medication' alone is fine
    ],
)
def test_ordinary_personalization_language_passes(acceptable: str) -> None:
    check_no_clinical_claims([acceptable])


def test_clinical_claim_detected_anywhere_in_the_answer() -> None:
    unsafe = answer(
        suggestions=[SuggestionItem(statement="Given this, you have an anxiety disorder.")],
    )
    with pytest.raises(SafetyViolation) as exc:
        enforce(unsafe, SafetyContext(allowed_uuids=set()))
    assert exc.value.rule == "clinical_claim"


# --------------------------------------------------------------------------- #
# Evidence linkage
# --------------------------------------------------------------------------- #


def test_interpretation_citing_a_real_fact_passes() -> None:
    check_evidence_linkage(answer())


def test_interpretation_citing_unknown_fact_id_is_rejected() -> None:
    unsafe = answer(
        facts=[fact("f1")],
        interpretations=[
            InterpretationItem(statement="You are trending up.", fact_ids=["f9"]),
        ],
    )
    with pytest.raises(SafetyViolation) as exc:
        check_evidence_linkage(unsafe)
    assert exc.value.rule == "missing_evidence"
    assert "f9" in exc.value.detail


def test_interpretation_citing_a_mix_of_known_and_unknown_is_rejected() -> None:
    unsafe = answer(
        facts=[fact("f1")],
        interpretations=[
            InterpretationItem(statement="Trending up.", fact_ids=["f1", "f42"]),
        ],
    )
    with pytest.raises(SafetyViolation) as exc:
        check_evidence_linkage(unsafe)
    assert "f42" in exc.value.detail


def test_schema_forbids_an_interpretation_with_no_citations() -> None:
    """The empty case is caught at the schema level, before safety even runs."""
    from pydantic import ValidationError as PydanticValidationError

    with pytest.raises(PydanticValidationError):
        InterpretationItem(statement="Unsupported claim.", fact_ids=[])


def test_answer_with_no_interpretations_is_acceptable() -> None:
    """Stating only facts is fine — it is unsupported *interpretation* that is banned."""
    check_evidence_linkage(answer(interpretations=[]))


def test_multiple_interpretations_all_validated() -> None:
    unsafe = answer(
        facts=[fact("f1"), fact("f2", "You averaged 0.4.")],
        interpretations=[
            InterpretationItem(statement="Fine.", fact_ids=["f1"]),
            InterpretationItem(statement="Also fine.", fact_ids=["f2"]),
            InterpretationItem(statement="Not fine.", fact_ids=["f3"]),
        ],
    )
    with pytest.raises(SafetyViolation) as exc:
        check_evidence_linkage(unsafe)
    assert "f3" in exc.value.detail


# --------------------------------------------------------------------------- #
# Cross-user UUID leakage
# --------------------------------------------------------------------------- #


def test_uuid_from_tool_results_is_allowed() -> None:
    known = uuid.uuid4()
    context = SafetyContext()
    context.allow(known)
    check_uuid_leakage([f"Your goal {known} is on track."], context)


def test_foreign_uuid_is_rejected() -> None:
    """A UUID that no tool returned for this user must never reach the output."""
    context = SafetyContext()
    context.allow(uuid.uuid4())
    foreign = uuid.uuid4()
    with pytest.raises(SafetyViolation) as exc:
        check_uuid_leakage([f"Goal {foreign} belongs to someone."], context)
    assert exc.value.rule == "uuid_leak"


def test_uuid_matching_is_case_insensitive() -> None:
    known = uuid.uuid4()
    context = SafetyContext()
    context.allow(known)
    check_uuid_leakage([f"Goal {str(known).upper()} is fine."], context)


def test_allow_many_harvests_uuids_from_nested_tool_payloads() -> None:
    """The allow-list is built from real tool output, including deeply nested structures."""
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    payload = {
        "goals": [
            {"goal_id": str(a), "actions": [{"action_id": str(b)}]},
        ],
        "meta": {"nested": {"deep": [str(c)]}},
    }
    context = SafetyContext()
    context.allow_many(payload)
    check_uuid_leakage([f"{a} {b} {c}"], context)


def test_answer_with_no_uuids_always_passes() -> None:
    check_uuid_leakage(["You logged 5 of 7 days."], SafetyContext())


def test_enforce_rejects_foreign_uuid_in_full_answer() -> None:
    foreign = uuid.uuid4()
    unsafe = answer(text=f"Your goal {foreign} looks good.")
    with pytest.raises(SafetyViolation) as exc:
        enforce(unsafe, SafetyContext())
    assert exc.value.rule == "uuid_leak"


# --------------------------------------------------------------------------- #
# Degenerate output
# --------------------------------------------------------------------------- #


def test_answer_with_no_facts_is_degenerate() -> None:
    """No facts means the model did not use its tools — do not present that as an answer."""
    unsafe = ChatAnswerOutput(answer="Things look fine.", facts=[], interpretations=[])
    with pytest.raises(SafetyViolation) as exc:
        check_non_degenerate(unsafe)
    assert exc.value.rule == "degenerate_output"


def test_whitespace_only_answer_is_rejected_by_the_schema() -> None:
    """Caught one layer earlier than safety: `str_strip_whitespace` + `min_length=1`.

    Asserted explicitly so the two layers stay honest about which one owns this case.
    """
    with pytest.raises(Exception, match="string_too_short|at least 1 character"):
        ChatAnswerOutput(answer="   ", facts=[fact()], interpretations=[])


def test_degeneracy_check_catches_blank_text_that_bypasses_the_schema() -> None:
    """The safety layer must not rely on schema validation having already run.

    `model_construct` skips validation, standing in for any future path that produces an
    object without going through the schema.
    """
    unsafe = ChatAnswerOutput.model_construct(
        answer="", facts=[fact()], interpretations=[], suggestions=[]
    )
    with pytest.raises(SafetyViolation) as exc:
        check_non_degenerate(unsafe)
    assert exc.value.rule == "degenerate_output"


def test_answer_with_trivially_short_text_is_degenerate() -> None:
    unsafe = ChatAnswerOutput(
        answer="ok",
        facts=[FactItem(id="f1", statement="x", source="t")],
        interpretations=[],
    )
    with pytest.raises(SafetyViolation) as exc:
        check_non_degenerate(unsafe)
    assert exc.value.rule == "degenerate_output"


def test_substantive_answer_is_not_degenerate() -> None:
    check_non_degenerate(answer())


# --------------------------------------------------------------------------- #
# enforce / is_safe
# --------------------------------------------------------------------------- #


def test_enforce_accepts_a_well_formed_answer() -> None:
    enforce(answer(), SafetyContext())


def test_is_safe_returns_boolean_instead_of_raising() -> None:
    assert is_safe(answer(), SafetyContext()) is True
    assert is_safe(answer(text="Frankly, you failed."), SafetyContext()) is False


@pytest.mark.parametrize(
    ("build", "expected_rule"),
    [
        (lambda: answer(text="You are lazy about this."), "banned_language"),
        (lambda: answer(text="You have ADHD, that's why this is hard."), "clinical_claim"),
        (
            lambda: answer(
                facts=[fact("f1")],
                interpretations=[InterpretationItem(statement="Up.", fact_ids=["nope"])],
            ),
            "missing_evidence",
        ),
        (
            lambda: ChatAnswerOutput(answer="A fine answer here.", facts=[], interpretations=[]),
            "degenerate_output",
        ),
        (lambda: answer(text=f"Goal {uuid.uuid4()} is fine."), "uuid_leak"),
    ],
)
def test_enforce_reports_the_specific_rule_violated(build, expected_rule: str) -> None:  # noqa: ANN001
    with pytest.raises(SafetyViolation) as exc:
        enforce(build(), SafetyContext())
    assert exc.value.rule == expected_rule
