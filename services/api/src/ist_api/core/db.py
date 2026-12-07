"""Async SQLAlchemy 2.0.59 engine, NullPool PgBouncer contract, and SET LOCAL RLS helpers."""

from __future__ import annotations

import ssl
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends
from sqlalchemy import NullPool, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from ist_api.core.config import settings
from ist_api.core.security import AuthPrincipal, get_current_principal


def build_async_engine(
    url: str | None = None,
    *,
    ssl_verify_full: bool | None = None,
) -> AsyncEngine:
    """Build an AsyncEngine configured with NullPool for PgBouncer transaction pooling."""
    target_url = url or settings.database_url
    use_ssl = settings.db_ssl_verify_full if ssl_verify_full is None else ssl_verify_full

    connect_args: dict[str, Any] = {}
    if use_ssl:
        ctx = ssl.create_default_context()
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
        connect_args["ssl"] = ctx

    return create_async_engine(
        target_url,
        poolclass=NullPool,
        connect_args=connect_args,
    )


engine: AsyncEngine = build_async_engine()
AsyncSessionFactory: async_sessionmaker[AsyncSession] = async_sessionmaker(
    engine,
    expire_on_commit=False,
)


async def set_rls_context(
    session: AsyncSession,
    *,
    campus_id: UUID | str,
    user_id: UUID | str | None = None,
    cross_campus: bool = False,
    statement_timeout_ms: int | None = None,
) -> None:
    """Apply transaction-local PostgreSQL RLS GUC settings and statement_timeout via SET LOCAL."""
    timeout_ms = (
        settings.db_statement_timeout_ms
        if statement_timeout_ms is None
        else statement_timeout_ms
    )
    await session.execute(
        text(
            "SELECT set_config('app.campus_id', :cid, true), "
            "       set_config('app.user_id', :uid, true), "
            "       set_config('app.cross_campus', :xc, true), "
            "       set_config('statement_timeout', :timeout_ms, true)"
        ),
        {
            "cid": str(campus_id),
            "uid": "" if user_id is None else str(user_id),
            "xc": "true" if cross_campus else "false",
            "timeout_ms": str(timeout_ms),
        },
    )


@asynccontextmanager
async def rls_transaction(
    *,
    campus_id: UUID | str,
    user_id: UUID | str | None = None,
    cross_campus: bool = False,
    statement_timeout_ms: int | None = None,
    session_factory: async_sessionmaker[AsyncSession] = AsyncSessionFactory,
) -> AsyncIterator[AsyncSession]:
    """Open an explicit transaction with SET LOCAL tenant context for RLS enforcement."""
    async with session_factory() as session, session.begin():
        await set_rls_context(
            session,
            campus_id=campus_id,
            user_id=user_id,
            cross_campus=cross_campus,
            statement_timeout_ms=statement_timeout_ms,
        )
        yield session


async def get_rls_session(
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
) -> AsyncGenerator[AsyncSession]:
    """Mandatory FastAPI dependency opening a SET LOCAL RLS transaction from verified JWT."""
    async with AsyncSessionFactory() as session, session.begin():
        await set_rls_context(
            session,
            campus_id=principal.campus_id,
            user_id=principal.user_id,
            cross_campus=principal.cross_campus_allowed,
        )
        yield session
