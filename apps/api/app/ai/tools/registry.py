"""Tool registry: name -> (input schema, output schema, handler).

Two invariants make the tool surface safe:

* **`user_id` is never a tool argument.** It is injected into every handler from
  :class:`ToolExecutionContext`, which the orchestrator builds from the authenticated
  request. There is no wire representation of "whose data", so the model cannot ask for
  someone else's.
* **Every input schema sets ``extra="forbid"``.** A hallucinated argument — most
  importantly a smuggled ``user_id`` — is a validation error, not a silently dropped field.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models.user import User

logger = get_logger(__name__)


class ToolInput(BaseModel):
    """Base for every tool's argument model.

    ``extra="forbid"`` is the load-bearing part: it turns an attempt to pass ``user_id``
    (or any other unexpected key) into an explicit failure.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ToolOutput(BaseModel):
    """Base for every tool's result model."""

    model_config = ConfigDict(extra="forbid")


@dataclass(slots=True)
class ToolExecutionContext:
    """Server-side execution context. The only source of identity for a tool call.

    ``mutations_proposed`` is collected so the orchestrator can (a) stop retrying once a
    non-idempotent step has run and (b) surface pending proposals in the API response.
    """

    session: AsyncSession
    user: User
    correlation_id: str | None = None
    conversation_id: uuid.UUID | None = None
    #: Ids of `ai_mutation_proposals` rows created during this run.
    mutations_proposed: list[uuid.UUID] = field(default_factory=list)

    @property
    def user_id(self) -> uuid.UUID:
        return self.user.id

    @property
    def timezone_name(self) -> str:
        return self.user.timezone


ToolHandler = Callable[[ToolExecutionContext, ToolInput], Awaitable[ToolOutput]]


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    name: str
    description: str
    input_model: type[ToolInput]
    output_model: type[ToolOutput]
    handler: ToolHandler
    #: Read tools are safe to retry; mutation tools are not.
    mutating: bool = False

    def json_schema(self) -> dict[str, Any]:
        """JSON Schema advertised to the model."""
        schema = self.input_model.model_json_schema()
        schema.pop("title", None)
        return schema


class ToolRegistry:
    """In-process registry of callable tools."""

    _instance: ClassVar[ToolRegistry | None] = None

    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, definition: ToolDefinition) -> ToolDefinition:
        if definition.name in self._tools:
            raise ValueError(f"Tool '{definition.name}' is already registered.")
        self._validate_no_user_id(definition)
        self._tools[definition.name] = definition
        return definition

    @staticmethod
    def _validate_no_user_id(definition: ToolDefinition) -> None:
        """Structural guarantee that identity cannot be model-supplied.

        Enforced at registration rather than review time, so a future tool that adds a
        ``user_id`` field fails loudly at import.
        """
        forbidden = {"user_id", "userid", "owner_id", "account_id"}
        offending = forbidden.intersection(definition.input_model.model_fields)
        if offending:
            raise ValueError(
                f"Tool '{definition.name}' must not accept {sorted(offending)}; "
                "identity is injected from ToolExecutionContext."
            )
        if definition.input_model.model_config.get("extra") != "forbid":
            raise ValueError(f"Tool '{definition.name}' input model must set extra='forbid'.")

    def get(self, name: str) -> ToolDefinition | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def definitions(self, *, include_mutations: bool = True) -> list[ToolDefinition]:
        return [
            definition
            for definition in (self._tools[name] for name in self.names())
            if include_mutations or not definition.mutating
        ]

    async def execute(
        self, name: str, arguments: dict[str, Any], context: ToolExecutionContext
    ) -> ToolOutput:
        """Validate arguments and run the handler.

        Raises :class:`UnknownToolError` or :class:`ToolInputError`; the orchestrator turns
        both into a tool-role message so the model can correct itself.
        """
        definition = self.get(name)
        if definition is None:
            raise UnknownToolError(name)

        try:
            parsed = definition.input_model.model_validate(arguments)
        except Exception as exc:  # noqa: BLE001 - pydantic ValidationError
            raise ToolInputError(name, str(exc)) from exc

        logger.info(
            "ai_tool_execute",
            extra={"tool": name, "mutating": definition.mutating},
        )
        return await definition.handler(context, parsed)


class UnknownToolError(Exception):
    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"Unknown tool '{name}'.")


class ToolInputError(Exception):
    def __init__(self, name: str, detail: str) -> None:
        self.name = name
        self.detail = detail
        super().__init__(f"Invalid arguments for '{name}': {detail}")


#: Process-wide registry. Populated by importing the tool modules (see `get_registry`).
registry = ToolRegistry()


def get_registry() -> ToolRegistry:
    """Return the populated registry, importing the tool modules on first use.

    The late import breaks the cycle between the tool modules (which need
    ``registry`` and ``ToolInput``) and this module.
    """
    if not registry.names():
        from app.ai.tools import mutation_tools, read_tools  # noqa: F401

    return registry


# --------------------------------------------------------------------------- #
# Small shared helpers for tool implementations
# --------------------------------------------------------------------------- #


def clamp_days(days: int, *, maximum: int = 180) -> int:
    """Bound a model-supplied window so one tool call cannot scan a whole history."""
    return max(1, min(days, maximum))


def window_for(today: date, days: int) -> tuple[date, date]:
    from datetime import timedelta

    bounded = clamp_days(days)
    return today - timedelta(days=bounded - 1), today
