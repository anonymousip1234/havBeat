"""Shared pagination primitives used by every list endpoint."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, Generic, TypeVar

from fastapi import Query
from pydantic import BaseModel, Field

T = TypeVar("T")

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200


class PageParams(BaseModel):
    """Offset/limit pagination parameters.

    Used as a FastAPI dependency so `?limit=&offset=` is documented automatically.
    """

    limit: Annotated[
        int,
        Query(ge=1, le=MAX_PAGE_SIZE, description="Maximum number of items to return."),
    ] = DEFAULT_PAGE_SIZE
    offset: Annotated[int, Query(ge=0, description="Number of items to skip.")] = 0


class PageMeta(BaseModel):
    total: int = Field(description="Total number of matching items, ignoring pagination.")
    limit: int
    offset: int
    has_more: bool


class PageResponse(BaseModel, Generic[T]):
    """Envelope for every paginated collection response."""

    items: list[T]
    meta: PageMeta

    @classmethod
    def build(cls, items: Sequence[T], *, total: int, params: PageParams) -> PageResponse[T]:
        return cls(
            items=list(items),
            meta=PageMeta(
                total=total,
                limit=params.limit,
                offset=params.offset,
                has_more=params.offset + len(items) < total,
            ),
        )
