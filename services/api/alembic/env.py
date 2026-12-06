"""Async Alembic environment connecting directly to PostgreSQL (:5432) as ist_migrator."""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from ist_api.core.config import settings
from ist_api.db.base import Base

# Import domain models so Base.metadata registers all 9 logical schemas for autogenerate parity.
from ist_api.domains.academics import models as _academics_models  # noqa: F401
from ist_api.domains.arena import models as _arena_models  # noqa: F401
from ist_api.domains.attendance import models as _attendance_models  # noqa: F401
from ist_api.domains.audit import models as _audit_models  # noqa: F401
from ist_api.domains.forge import models as _forge_models  # noqa: F401
from ist_api.domains.identity import models as _identity_models  # noqa: F401
from ist_api.domains.ops import models as _ops_models  # noqa: F401
from ist_api.domains.pulse import models as _pulse_models  # noqa: F401
from ist_api.domains.rooms import models as _rooms_models  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _get_migrator_url() -> str:
    url = config.get_main_option("sqlalchemy.url") or settings.migrator_database_url
    if ":6432" in url:
        raise RuntimeError(
            "Alembic MUST connect directly to PostgreSQL (:5432) as ist_migrator, "
            "never through PgBouncer (:6432)."
        )
    return url


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = _get_migrator_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        include_schemas=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Execute migrations inside an active SQLAlchemy connection."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_schemas=True,
        version_table_schema="public",
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create a NullPool async engine against direct :5432 and run migrations."""
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = _get_migrator_url()
    connectable = async_engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
