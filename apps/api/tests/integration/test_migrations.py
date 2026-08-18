"""Migrations must produce exactly the schema the ORM models describe.

The test suite builds its schema with ``Base.metadata.create_all`` for speed. That is only
legitimate if the migrations produce the same result — otherwise the tests would validate a
schema that never ships. This module closes that gap by running the real migrations against a
scratch database and diffing.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.db.base import Base

pytestmark = pytest.mark.integration


@pytest.fixture
async def migrated_engine(database_url: str):  # noqa: ANN201
    """A throwaway database with `alembic upgrade head` applied."""
    from alembic.config import Config

    from alembic import command
    from app.core.config import API_DIR

    scratch = f"havbeat_mig_{uuid.uuid4().hex[:12]}"
    admin = create_async_engine(database_url, isolation_level="AUTOCOMMIT")
    async with admin.connect() as connection:
        await connection.execute(text(f'CREATE DATABASE "{scratch}"'))
    await admin.dispose()

    scratch_url = database_url.rsplit("/", 1)[0] + f"/{scratch}"

    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(API_DIR / "alembic"))
    config.set_main_option("sqlalchemy.url", scratch_url)

    # Alembic's env.py reads the URL from application settings, so point those at the
    # scratch database for the duration of the upgrade.
    from app.core.config import settings

    original = settings.DATABASE_URL
    settings.DATABASE_URL = scratch_url
    try:
        # `alembic/env.py` calls `asyncio.run()`, which cannot nest inside the already-running
        # test loop, so the upgrade runs on a worker thread with its own event loop.
        await asyncio.to_thread(command.upgrade, config, "head")
    finally:
        settings.DATABASE_URL = original

    engine = create_async_engine(scratch_url)
    try:
        yield engine
    finally:
        await engine.dispose()
        admin = create_async_engine(database_url, isolation_level="AUTOCOMMIT")
        async with admin.connect() as connection:
            await connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :name AND pid <> pg_backend_pid()"
                ),
                {"name": scratch},
            )
            await connection.execute(text(f'DROP DATABASE IF EXISTS "{scratch}"'))
        await admin.dispose()


async def test_migrations_match_the_orm_metadata(migrated_engine: AsyncEngine) -> None:
    """`alembic upgrade head` must leave no autogenerate diff against the models."""

    def _diff(connection) -> list:  # noqa: ANN001
        context = MigrationContext.configure(
            connection,
            opts={"compare_type": True, "compare_server_default": True},
        )
        return compare_metadata(context, Base.metadata)

    async with migrated_engine.connect() as connection:
        diff = await connection.run_sync(_diff)

    assert diff == [], f"Migrations drifted from the models: {diff}"


async def test_migrations_create_every_expected_table(migrated_engine: AsyncEngine) -> None:
    async with migrated_engine.connect() as connection:
        result = await connection.execute(
            text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
        )
        tables = {row[0] for row in result}

    expected = set(Base.metadata.tables) | {"alembic_version"}
    assert expected <= tables, f"Missing tables: {expected - tables}"


async def test_partial_unique_indexes_exist_after_migration(
    migrated_engine: AsyncEngine,
) -> None:
    """These indexes carry invariants that application code alone cannot enforce."""
    async with migrated_engine.connect() as connection:
        result = await connection.execute(
            text("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'")
        )
        indexes = {row[0]: row[1] for row in result}

    live_log = indexes["uq_action_logs_active_action_date"]
    assert "UNIQUE" in live_log
    assert "superseded_by_id IS NULL" in live_log

    idem = indexes["uq_action_logs_user_idempotency_key"]
    assert "UNIQUE" in idem
    assert "idempotency_key IS NOT NULL" in idem

    active_version = indexes["uq_metric_versions_single_active"]
    assert "UNIQUE" in active_version


async def test_supersede_foreign_key_is_deferrable(migrated_engine: AsyncEngine) -> None:
    """Deferring this FK is what makes the supersede-before-insert ordering legal."""
    async with migrated_engine.connect() as connection:
        result = await connection.execute(
            text(
                "SELECT condeferrable, condeferred FROM pg_constraint "
                "WHERE conname = 'fk_action_logs_superseded_by_id_action_logs'"
            )
        )
        row = result.one()
    assert row[0] is True, "constraint must be DEFERRABLE"
    assert row[1] is True, "constraint must be INITIALLY DEFERRED"


async def test_metric_version_v1_is_seeded_and_active(migrated_engine: AsyncEngine) -> None:
    """Migration 0002 must leave a usable active version behind."""
    async with migrated_engine.connect() as connection:
        result = await connection.execute(
            text("SELECT version, is_active FROM metric_versions ORDER BY version")
        )
        rows = result.all()

    assert ("v1", True) in [(row[0], row[1]) for row in rows]
    assert sum(1 for row in rows if row[1]) == 1, "exactly one version may be active"


async def test_unique_metric_constraints_exist(migrated_engine: AsyncEngine) -> None:
    async with migrated_engine.connect() as connection:
        result = await connection.execute(
            text(
                "SELECT conname FROM pg_constraint WHERE contype = 'u' "
                "AND conrelid::regclass::text IN ('daily_metrics', 'weekly_metrics')"
            )
        )
        names = {row[0] for row in result}

    assert "uq_daily_metrics_goal_date_version" in names
    assert "uq_weekly_metrics_goal_week_version" in names
