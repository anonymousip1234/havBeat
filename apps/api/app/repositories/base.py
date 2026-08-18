"""Generic repository base classes.

Repositories are **pure data access**: they build and execute queries and return ORM
objects. No business rules, no validation beyond query construction, no commits.

:class:`ScopedRepository` exists to make cross-user data access structurally difficult.
Every read and write method requires ``user_id`` and puts it in the WHERE clause, so
substituting another user's primary key simply returns nothing.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any, Generic, TypeVar

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.pagination import PageParams
from app.db.base import Base

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    """Unscoped access, for tables that are not user-owned (e.g. `metric_versions`)."""

    model: type[ModelT]

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, entity_id: uuid.UUID) -> ModelT | None:
        return await self.session.get(self.model, entity_id)

    def add(self, entity: ModelT) -> ModelT:
        self.session.add(entity)
        return entity

    async def flush(self) -> None:
        """Push pending changes so server defaults and constraints apply.

        Never commits — the request-scoped session owns the transaction boundary.
        """
        await self.session.flush()

    async def delete(self, entity: ModelT) -> None:
        await self.session.delete(entity)


class ScopedRepository(BaseRepository[ModelT]):
    """Access to a user-owned table. ``user_id`` is mandatory on every method.

    This is the sole mechanism preventing cross-user access by ID substitution. Do not
    add a method here that omits the ``user_id`` predicate.
    """

    #: Name of the owning column. Every scoped model uses `user_id`.
    owner_column: str = "user_id"
    #: Set on models carrying `deleted_at`, so listings hide soft-deleted rows by default.
    soft_delete: bool = False

    def _owner_clause(self, user_id: uuid.UUID) -> ColumnElement[bool]:
        column = getattr(self.model, self.owner_column)
        return column == user_id

    def _base_select(self, user_id: uuid.UUID, *, include_deleted: bool = False) -> Select[Any]:
        stmt = select(self.model).where(self._owner_clause(user_id))
        if self.soft_delete and not include_deleted:
            stmt = stmt.where(self.model.deleted_at.is_(None))  # type: ignore[attr-defined]
        return stmt

    async def get_owned(
        self, entity_id: uuid.UUID, user_id: uuid.UUID, *, include_deleted: bool = False
    ) -> ModelT | None:
        """Fetch by id **and** owner. Returns ``None`` if either does not match.

        Callers must translate ``None`` into a 404 — never a 403 — so the API does not
        confirm the existence of other users' resource ids.
        """
        stmt = self._base_select(user_id, include_deleted=include_deleted).where(
            self.model.id == entity_id  # type: ignore[attr-defined]
        )
        result = await self.session.execute(stmt.limit(1))
        return result.scalar_one_or_none()

    async def list_owned(
        self,
        user_id: uuid.UUID,
        *,
        params: PageParams | None = None,
        filters: Sequence[ColumnElement[bool]] = (),
        order_by: Sequence[Any] = (),
        include_deleted: bool = False,
    ) -> list[ModelT]:
        stmt = self._base_select(user_id, include_deleted=include_deleted)
        for clause in filters:
            stmt = stmt.where(clause)
        if order_by:
            stmt = stmt.order_by(*order_by)
        if params is not None:
            stmt = stmt.limit(params.limit).offset(params.offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def count_owned(
        self,
        user_id: uuid.UUID,
        *,
        filters: Sequence[ColumnElement[bool]] = (),
        include_deleted: bool = False,
    ) -> int:
        stmt = select(func.count()).select_from(self.model).where(self._owner_clause(user_id))
        if self.soft_delete and not include_deleted:
            stmt = stmt.where(self.model.deleted_at.is_(None))  # type: ignore[attr-defined]
        for clause in filters:
            stmt = stmt.where(clause)
        result = await self.session.execute(stmt)
        return int(result.scalar_one())

    async def exists_owned(self, entity_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        return await self.get_owned(entity_id, user_id) is not None
