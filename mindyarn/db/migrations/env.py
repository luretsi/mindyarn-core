"""Alembic migration environment for MindYarn.

This file is loaded by Alembic on every ``alembic`` CLI invocation.  It
connects to the database specified in ``mindyarn.config.Settings.database.url``
(or the ``MINDYARN_DB_URL`` environment variable) and provides Alembic's
``target_metadata`` so that ``alembic revision --autogenerate`` can diff the
ORM models against the live schema.

Usage
-----
Generate a new migration after changing models::

    alembic revision --autogenerate -m "add workflow_instances table"

Apply all pending migrations::

    alembic upgrade head

Roll back the last migration::

    alembic downgrade -1
"""

from __future__ import annotations

import asyncio
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

# ---------------------------------------------------------------------------
# Import project metadata
# ---------------------------------------------------------------------------

# We import Base so Alembic can see all mapped models.
from mindyarn.db import Base
from mindyarn.config import get_settings

# ---------------------------------------------------------------------------
# Alembic Config object (provides .ini file values)
# ---------------------------------------------------------------------------

config = context.config

# Python logging configuration from alembic.ini (if present).
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Point Alembic at our ORM metadata so autogenerate works.
target_metadata = Base.metadata


# ---------------------------------------------------------------------------
# Helper: resolve database URL
# ---------------------------------------------------------------------------


def _get_url() -> str:
    """Return the database URL from settings or environment override."""
    # Allow ``MINDYARN_ALEMBIC_URL`` to override for migration-specific DSNs
    # (e.g. a superuser account with schema-creation privileges).
    override = os.environ.get("MINDYARN_ALEMBIC_URL")
    if override:
        return override
    return get_settings().database.url


# ---------------------------------------------------------------------------
# Offline migrations (no live DB connection required)
# ---------------------------------------------------------------------------


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    Generates SQL DDL to stdout without connecting to the database.  Useful
    for review or for applying migrations manually.
    """
    url = _get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


# ---------------------------------------------------------------------------
# Online migrations (async engine)
# ---------------------------------------------------------------------------


def do_run_migrations(connection) -> None:
    """Execute migrations within an already-open connection."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create an async engine and run migrations within a connection."""
    url = _get_url()
    connectable = create_async_engine(url, poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode via asyncio."""
    asyncio.run(run_async_migrations())


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
