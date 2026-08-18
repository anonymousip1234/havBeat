"""Async engine, session factory, and the `get_db` FastAPI dependency."""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings


def create_engine(url: str | None = None, *, echo: bool | None = None) -> AsyncEngine:
    """Build an async engine.

    ``pool_pre_ping`` guards against stale connections after a database restart, which
    is common in local Docker workflows.
    """
    return create_async_engine(
        url or settings.DATABASE_URL,
        echo=settings.DB_ECHO if echo is None else echo,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_pre_ping=True,
        future=True,
    )


engine: AsyncEngine = create_engine()

SessionFactory: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db() -> AsyncIterator[AsyncSession]:
    """Request-scoped database session.

    One transaction per request: committed if the handler returns normally, rolled
    back if it raises. Services therefore never need to commit explicitly, which is
    what lets an action-log write and its metric recomputation share a transaction.
    """
    async with SessionFactory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def dispose_engine() -> None:
    """Close all pooled connections (called on application shutdown)."""
    await engine.dispose()
