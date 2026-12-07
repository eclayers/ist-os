"""Isolated NullPool SQLAlchemy engine for anon_vault (ist_anon_writer ONLY)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import NullPool, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from ist_anon_pulse.config import settings


def build_anon_engine(url: str | None = None) -> AsyncEngine:
    """Create NullPool async engine connecting via PgBouncer as ist_anon_writer."""
    return create_async_engine(url or settings.database_url, poolclass=NullPool)


engine: AsyncEngine = build_anon_engine()
AnonSessionFactory: async_sessionmaker[AsyncSession] = async_sessionmaker(
    engine, expire_on_commit=False
)


@asynccontextmanager
async def anon_tx(
    session_factory: async_sessionmaker[AsyncSession] = AnonSessionFactory,
) -> AsyncIterator[AsyncSession]:
    """Open an isolated transaction with statement_timeout for anon_vault writes."""
    async with session_factory() as session, session.begin():
        await session.execute(
            text("SELECT set_config('statement_timeout', :tms, true)"),
            {"tms": str(settings.db_statement_timeout_ms)},
        )
        yield session
