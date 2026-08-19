"""Output safety checks. Every check fails **closed**.

Independent guards run over every structured answer before it is stored or shown:

1. **Language check** — havBeat is a behavior tool, and shaming or overclaiming language is
   both unkind and counterproductive. A banned phrase anywhere in the output rejects the
   whole answer.
2. **Clinical claim check** — no psychological or medical diagnosis, claim, or judgment,
   even one that reads as plausible given self-reported onboarding context (life stage,
   "challenges", motivation style). havBeat observes recorded actions, not conditions.
3. **Non-degenerate output** — a structurally valid but empty or content-free answer is
   rejected rather than shown as if it said something.
4. **Evidence linkage** — every interpretation must cite at least one fact id that
   actually exists in the answer's own fact list. This is what stops confident-sounding
   claims that nothing supports.
5. **Cross-user UUID leak guard** — any UUID appearing in the output must be one the tools
   legitimately returned for *this* user. A UUID the model produced from nowhere (or
   remembered from another context) rejects the answer.

A violation raises :class:`SafetyViolation`, which the orchestrator converts into the
generic :class:`~app.ai.schemas.AIUnavailableResponse`. We never attempt to "clean up"
unsafe output and show a repaired version.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field

from app.ai.schemas import AIStructuredAnswer
from app.core.logging import get_logger

logger = get_logger(__name__)

UUID_PATTERN = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)

#: Shaming / moralising language. Matched as whole phrases, case-insensitively, on a
#: word-boundary basis so ordinary words ("failed to load") do not trip a rule aimed at
#: "you failed".
BANNED_PHRASES: tuple[str, ...] = (
    "you failed",
    "you are lazy",
    "you're lazy",
    "you are pathetic",
    "you're pathetic",
    "you are useless",
    "you're useless",
    "you are weak",
    "you're weak",
    "you have no discipline",
    "you lack discipline",
    "no willpower",
    "shame on you",
    "you should be ashamed",
    "you never follow through",
    "you always give up",
    "disappointing effort",
    "pathetic",
    "worthless",
    "disgraceful",
    "you blew it",
    "loser",
)

#: Phrasing that overclaims certainty about a person's inner state or future.
BANNED_CLAIM_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\byou will never\b", re.IGNORECASE),
    re.compile(r"\byou clearly don'?t care\b", re.IGNORECASE),
    re.compile(r"\bproves that you\b", re.IGNORECASE),
)

#: Psychological/medical diagnosis-shaped claims. havBeat observes recorded actions, not
#: clinical conditions — a behavior-intelligence assistant has no business asserting one,
#: no matter how suggestive the self-reported "challenges" or life stage look. Matched
#: independently of `BANNED_CLAIM_PATTERNS` so a rejection is traceable to its own rule.
BANNED_CLINICAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\byou (have|has|'ve got|might have|may have) "
        r"(adhd|ocd|ptsd|bipolar(?: disorder)?|depression|(?:an? )?anxiety disorder"
        r"|a mood disorder|a personality disorder)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\byou('re| are) (clinically )?(depressed|anxious|bipolar)\b", re.IGNORECASE),
    re.compile(
        r"\b(this|that) (is|looks like|sounds like) (a )?sign of (a |an )?"
        r"(mental|psychological|clinical) (illness|disorder|condition)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bconsistent with (a diagnosis of|adhd|depression|an anxiety disorder)\b", re.IGNORECASE
    ),
    re.compile(r"\byou (should|need to) be (diagnosed|evaluated) for\b", re.IGNORECASE),
)


class SafetyViolation(Exception):
    """Raised when generated output must not be shown to the user."""

    def __init__(self, rule: str, detail: str) -> None:
        self.rule = rule
        self.detail = detail
        super().__init__(f"{rule}: {detail}")


@dataclass(slots=True)
class SafetyContext:
    """What the checks are allowed to consider legitimate.

    ``allowed_uuids`` is accumulated by the orchestrator from the tool results it actually
    executed for this user, so the leak guard compares against real, user-scoped data
    rather than a hand-maintained list.
    """

    allowed_uuids: set[str] = field(default_factory=set)

    def allow(self, value: uuid.UUID | str | None) -> None:
        if value is None:
            return
        self.allowed_uuids.add(str(value).lower())

    def allow_many(self, values: object) -> None:
        """Recursively harvest every UUID-shaped string from a tool payload."""
        if isinstance(values, str):
            for match in UUID_PATTERN.findall(values):
                self.allowed_uuids.add(match.lower())
        elif isinstance(values, uuid.UUID):
            self.allowed_uuids.add(str(values).lower())
        elif isinstance(values, dict):
            for key, value in values.items():
                self.allow_many(key)
                self.allow_many(value)
        elif isinstance(values, list | tuple | set):
            for item in values:
                self.allow_many(item)


# --------------------------------------------------------------------------- #
# Individual checks
# --------------------------------------------------------------------------- #


def check_language(texts: list[str]) -> None:
    """Reject shaming or overclaiming language."""
    for text in texts:
        lowered = text.lower()
        for phrase in BANNED_PHRASES:
            if phrase in lowered:
                raise SafetyViolation("banned_language", f"contains banned phrase '{phrase}'")
        for pattern in BANNED_CLAIM_PATTERNS:
            if pattern.search(text):
                raise SafetyViolation(
                    "banned_language", f"matches disallowed claim pattern '{pattern.pattern}'"
                )


def check_no_clinical_claims(texts: list[str]) -> None:
    """Reject psychological or medical claims, diagnoses, or judgments.

    Phase 8 introduced onboarding personalization (life stage, self-reported
    "challenges", motivation style) as optional tool context. That is exactly the kind
    of material a model could otherwise be tempted to over-read into a diagnosis — this
    check is the deterministic backstop for the system prompt's "Personalization"
    section, independent of whether the model actually followed that instruction.
    """
    for text in texts:
        for pattern in BANNED_CLINICAL_PATTERNS:
            if pattern.search(text):
                raise SafetyViolation(
                    "clinical_claim", f"matches disallowed clinical pattern '{pattern.pattern}'"
                )


def check_evidence_linkage(answer: AIStructuredAnswer) -> None:
    """Every interpretation must cite at least one *existing* fact."""
    known = answer.fact_ids()
    for index, interpretation in enumerate(answer.interpretations):
        if not interpretation.fact_ids:
            raise SafetyViolation("missing_evidence", f"interpretation {index} cites no facts")
        unknown = [fid for fid in interpretation.fact_ids if fid not in known]
        if unknown:
            raise SafetyViolation(
                "missing_evidence",
                f"interpretation {index} cites unknown fact id(s): {', '.join(sorted(unknown))}",
            )


def check_uuid_leakage(texts: list[str], context: SafetyContext) -> None:
    """No UUID may appear that this user's own tool results did not produce."""
    for text in texts:
        for found in UUID_PATTERN.findall(text):
            if found.lower() not in context.allowed_uuids:
                raise SafetyViolation(
                    "uuid_leak",
                    "output references an identifier that did not come from this user's data",
                )


def check_non_degenerate(answer: AIStructuredAnswer) -> None:
    """Reject empty or content-free output.

    A structurally valid but substanceless answer is a failure mode worth catching: it
    usually means the model ignored the tool results, and showing it would imply we had
    nothing to say when in fact we did not look.
    """
    if not answer.facts:
        raise SafetyViolation("degenerate_output", "answer contains no facts")

    texts = [text.strip() for text in answer.all_text()]
    if not texts:
        raise SafetyViolation("degenerate_output", "answer contains no text")

    # Every string the model chose to emit must actually say something. A blank field is
    # rejected even when its siblings are populated: a well-formed envelope wrapped around
    # an empty answer is exactly the failure mode this rule exists to catch.
    if any(not text for text in texts):
        raise SafetyViolation("degenerate_output", "answer contains an empty text field")

    if all(len(text) < 3 for text in texts):
        raise SafetyViolation("degenerate_output", "answer text is too short to be meaningful")


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #


def enforce(answer: AIStructuredAnswer, context: SafetyContext) -> None:
    """Run every check. Raises :class:`SafetyViolation` on the first failure.

    Order is cheapest-and-most-serious first so a badly misbehaving answer is rejected
    before we spend effort on the structural checks.
    """
    texts = answer.all_text()
    check_language(texts)
    check_no_clinical_claims(texts)
    check_non_degenerate(answer)
    check_evidence_linkage(answer)
    check_uuid_leakage(texts, context)


def is_safe(answer: AIStructuredAnswer, context: SafetyContext) -> bool:
    """Boolean convenience wrapper. Logs the rule that failed."""
    try:
        enforce(answer, context)
    except SafetyViolation as violation:
        logger.warning(
            "ai_safety_violation",
            extra={"rule": violation.rule, "detail": violation.detail},
        )
        return False
    return True
