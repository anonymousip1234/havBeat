"""Shared schema building blocks: base config, error envelope, common validators."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated
from zoneinfo import ZoneInfo, available_timezones

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.core.pagination import PageMeta, PageResponse

__all__ = [
    "ErrorDetail",
    "ErrorResponse",
    "ORMSchema",
    "PageMeta",
    "PageResponse",
    "Schema",
    "TimezoneName",
    "TrimmedStr",
    "validate_timezone",
]


class Schema(BaseModel):
    """Base for request bodies: unknown fields are rejected outright.

    Forbidding extras means a client typo becomes a 422 instead of a silently ignored
    field, which matters most for AI-supplied payloads.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ORMSchema(BaseModel):
    """Base for response models constructed from ORM instances."""

    model_config = ConfigDict(from_attributes=True)


# --------------------------------------------------------------------------- #
# Reusable field types
# --------------------------------------------------------------------------- #


def validate_timezone(value: str) -> str:
    """Ensure a string is a resolvable IANA timezone name.

    Validated here rather than at the database layer because `local_date` correctness
    depends entirely on this value being loadable by `zoneinfo`.
    """
    try:
        ZoneInfo(value)
    except Exception as exc:  # noqa: BLE001 - ZoneInfoNotFoundError and friends
        raise ValueError(
            f"'{value}' is not a valid IANA timezone name (e.g. 'Europe/Berlin', 'UTC')."
        ) from exc
    return value


TimezoneName = Annotated[str, Field(max_length=64), AfterValidator(validate_timezone)]

TrimmedStr = Annotated[str, Field(min_length=1)]


def known_timezones() -> set[str]:
    return available_timezones()


# --------------------------------------------------------------------------- #
# Error envelope (documented in OpenAPI so clients can code against it)
# --------------------------------------------------------------------------- #


class ErrorDetail(BaseModel):
    code: str = Field(description="Stable machine-readable error code.")
    message: str = Field(description="Human-readable description. Safe to display.")
    correlation_id: str | None = Field(
        default=None, description="Request id; quote this when reporting a problem."
    )
    details: dict | None = Field(
        default=None, description="Optional structured context, e.g. per-field errors."
    )


class ErrorResponse(BaseModel):
    """The single error shape returned by every failing endpoint."""

    error: ErrorDetail


class DateRange(Schema):
    """An inclusive date range used by metric and reflection queries."""

    start_date: date
    end_date: date

    def validate_order(self) -> DateRange:
        if self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        return self


class Message(BaseModel):
    """Trivial acknowledgement body for endpoints with nothing to return."""

    message: str


class Timestamped(ORMSchema):
    created_at: datetime
    updated_at: datetime
