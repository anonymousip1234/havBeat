"""Shared test fixtures.

Database resolution order:

1. ``TEST_DATABASE_URL`` if set — used directly. Works without a Docker daemon.
2. Otherwise a ``postgres:16`` **testcontainer** is started for the session.

Real PostgreSQL is required either way, not SQLite: the schema depends on partial unique
indexes, a deferrable self-referential foreign key, native enums, and JSONB — none of which
SQLite can express. Testing against a different engine than production would mean the most
important invariants were never actually exercised.

Isolation: each test runs inside an outer transaction with a nested savepoint, and
everything is rolled back afterwards. Tests therefore never see each other's rows, and the
suite needs no truncation step between tests.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession, create_async_engine

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-used-anywhere-else")
# Belt and braces: the app already defaults to the mock provider, but pinning it here means
# no test can accidentally reach a real model even if the default were changed.
os.environ.setdefault("AI_PROVIDER", "mock")
os.environ.setdefault("RATE_LIMIT_ENABLED", "false")

from app.core.config import get_settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.models import (  # noqa: E402, F401
    Action,
    ActionLog,
    Goal,
    MetricVersion,
    User,
)
from app.services.scoring_service import CURRENT_ALGORITHM_VERSION  # noqa: E402

# --------------------------------------------------------------------------- #
# Database provisioning
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """Resolve a PostgreSQL URL, starting a testcontainer only if needed."""
    explicit = os.environ.get("TEST_DATABASE_URL")
    if explicit:
        yield explicit
        return

    try:
        from testcontainers.postgres import PostgresContainer
    except ImportError as exc:  # pragma: no cover
        pytest.skip(f"Set TEST_DATABASE_URL or install testcontainers: {exc}")
        return

    with PostgresContainer("postgres:16", driver="asyncpg") as container:
        yield container.get_connection_url()


@pytest.fixture(scope="session")
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    """Session-scoped engine with the schema created once."""
    test_engine = create_async_engine(database_url, echo=False, pool_pre_ping=True)

    async with test_engine.begin() as connection:
        # `create_all` rather than `alembic upgrade head`: the migration is verified
        # separately, and building from metadata keeps the suite fast and independent of
        # migration history. `tests/integration/test_migrations.py` asserts the two agree.
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)

    # Seed the active scoring version, exactly as migration 0002 does.
    async with test_engine.begin() as connection:
        await connection.execute(
            text(
                "INSERT INTO metric_versions (id, version, is_active, description, "
                "created_at, updated_at) VALUES (:id, :version, true, :description, now(), now())"
            ),
            {
                "id": uuid.uuid4(),
                "version": CURRENT_ALGORITHM_VERSION,
                "description": "Seeded by the test suite (mirrors migration 0002).",
            },
        )

    yield test_engine
    await test_engine.dispose()


@pytest.fixture
async def connection(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """An outer transaction that is always rolled back."""
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            yield conn
        finally:
            await transaction.rollback()


@pytest.fixture
async def db_session(connection: AsyncConnection) -> AsyncIterator[AsyncSession]:
    """Session bound to the rolled-back outer transaction.

    ``join_transaction_mode="create_savepoint"`` means the session's own ``commit()`` calls
    release a savepoint instead of committing for real, so service code can commit normally
    while the test still discards everything at the end.
    """
    session = AsyncSession(
        bind=connection,
        expire_on_commit=False,
        autoflush=False,
        join_transaction_mode="create_savepoint",
    )
    try:
        yield session
    finally:
        await session.close()


# --------------------------------------------------------------------------- #
# Application / HTTP client
# --------------------------------------------------------------------------- #


@pytest.fixture
def app(db_session: AsyncSession):  # noqa: ANN201
    """The FastAPI app with `get_db` overridden to the test session."""
    from app.db.session import get_db
    from app.main import create_app

    application = create_app()

    async def _override_get_db() -> AsyncIterator[AsyncSession]:
        yield db_session

    application.dependency_overrides[get_db] = _override_get_db
    return application


@pytest.fixture
async def client(app) -> AsyncIterator[AsyncClient]:  # noqa: ANN001
    """Unauthenticated HTTP client speaking directly to the ASGI app (no network)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client


@pytest.fixture
async def auth_client(app, user: User) -> AsyncIterator[AsyncClient]:  # noqa: ANN001
    """Client authenticated as :func:`user`, via a dependency override.

    Overriding `get_current_user` rather than minting a real token keeps tests focused on
    the endpoint under test. `tests/integration/test_auth_api.py` exercises the genuine
    token path end to end.
    """
    from app.api.deps import get_current_user

    async def _override_current_user() -> User:
        return user

    app.dependency_overrides[get_current_user] = _override_current_user
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client


@pytest.fixture
def client_for(app):  # noqa: ANN001, ANN201
    """Factory returning a client authenticated as an arbitrary user.

    Used by the ownership-enforcement suite, which needs two users at once.
    """
    from app.api.deps import get_current_user

    def _make(target: User) -> AsyncClient:
        async def _override() -> User:
            return target

        app.dependency_overrides[get_current_user] = _override
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")

    return _make


# --------------------------------------------------------------------------- #
# Factories
# --------------------------------------------------------------------------- #


@pytest.fixture
def settings():  # noqa: ANN201
    return get_settings()


async def create_user(
    session: AsyncSession,
    *,
    email: str | None = None,
    timezone: str = "UTC",
    password: str = "TestPassw0rd!",
) -> User:
    """Insert a user with a real bcrypt hash."""
    from app.core.security import hash_password

    entity = User(
        email=email or f"user-{uuid.uuid4().hex[:12]}@example.com",
        password_hash=hash_password(password),
        display_name="Test User",
        timezone=timezone,
        is_active=True,
    )
    session.add(entity)
    await session.flush()
    return entity


async def create_goal(
    session: AsyncSession,
    user: User,
    *,
    title: str | None = None,
    start_date: date | None = None,
    target_date: date | None = None,
) -> Goal:
    entity = Goal(
        user_id=user.id,
        title=title or f"Goal {uuid.uuid4().hex[:8]}",
        description=None,
        start_date=start_date or (date.today() - timedelta(days=30)),
        target_date=target_date,
    )
    session.add(entity)
    await session.flush()
    return entity


async def create_action(
    session: AsyncSession,
    goal: Goal,
    *,
    title: str | None = None,
    weight: Decimal | str = "1.00",
    target_quantity: Decimal | str | None = None,
    unit: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> Action:
    entity = Action(
        user_id=goal.user_id,
        goal_id=goal.id,
        title=title or f"Action {uuid.uuid4().hex[:8]}",
        weight=Decimal(str(weight)),
        target_quantity=Decimal(str(target_quantity)) if target_quantity is not None else None,
        unit=unit,
        start_date=start_date or goal.start_date,
        end_date=end_date,
    )
    session.add(entity)
    await session.flush()
    return entity


@pytest.fixture
async def user(db_session: AsyncSession) -> User:
    return await create_user(db_session)


@pytest.fixture
async def other_user(db_session: AsyncSession) -> User:
    """A second, unrelated account — the attacker in the ownership tests."""
    return await create_user(db_session, email=f"other-{uuid.uuid4().hex[:12]}@example.com")


@pytest.fixture
async def goal(db_session: AsyncSession, user: User) -> Goal:
    return await create_goal(db_session, user)


@pytest.fixture
async def action(db_session: AsyncSession, goal: Goal) -> Action:
    return await create_action(db_session, goal)


@pytest.fixture
def factories():  # noqa: ANN201
    """Bundle of factory helpers, for tests that build their own fixtures."""

    class _Factories:
        user = staticmethod(create_user)
        goal = staticmethod(create_goal)
        action = staticmethod(create_action)

    return _Factories()
