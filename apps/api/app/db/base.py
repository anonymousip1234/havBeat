"""Declarative base and shared column/mixin conventions.

The naming convention matters: without it Alembic autogenerate produces migrations
with database-assigned constraint names that differ between environments, which makes
later `alter`/`drop` migrations unreproducible.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, MetaData, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Base(DeclarativeBase):
    """Root of the ORM hierarchy."""

    metadata = metadata

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        pk = getattr(self, "id", None)
        return f"<{type(self).__name__} id={pk}>"


class UUIDPrimaryKeyMixin:
    """UUID v4 primary key generated application-side.

    Note that ``default`` is applied by SQLAlchemy at **flush** time, not at construction:
    ``Model().id`` is ``None`` until the object is flushed. Code that needs an id before the
    INSERT (the action-log supersede flow, which must reference a not-yet-inserted row) must
    pass ``id=uuid.uuid4()`` explicitly.
    """

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )


def _utcnow() -> datetime:
    return datetime.now(UTC)


class TimestampMixin:
    """`created_at` / `updated_at`.

    ``server_default`` keeps rows correct even when written outside the ORM (data
    migrations, manual SQL). ``onupdate`` is deliberately a **Python** callable rather than
    ``func.now()``: a SQL-side onupdate leaves the attribute expired after flush, so the very
    next attribute read triggers lazy IO — which raises ``MissingGreenlet`` under asyncio and
    would force a ``refresh()`` round trip after every single update.
    """

    @declared_attr
    @classmethod
    def created_at(cls) -> Mapped[datetime]:
        return mapped_column(
            DateTime(timezone=True),
            nullable=False,
            default=_utcnow,
            server_default=func.now(),
            index=True,
        )

    @declared_attr
    @classmethod
    def updated_at(cls) -> Mapped[datetime]:
        return mapped_column(
            DateTime(timezone=True),
            nullable=False,
            default=_utcnow,
            server_default=func.now(),
            onupdate=_utcnow,
        )


class SoftDeleteMixin:
    """Soft deletion via a nullable timestamp.

    Rows are retained because historical metrics reference them: an action deleted
    today must not retroactively change last month's scores.
    """

    @declared_attr
    @classmethod
    def deleted_at(cls) -> Mapped[datetime | None]:
        return mapped_column(DateTime(timezone=True), nullable=True, index=True)

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None
