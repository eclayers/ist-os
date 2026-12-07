"""IST Pulse FastAPI router: DPDP Rule 10 gated Guilds, Typed Posts, HNSW & Exam-Lens SSE."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette import EventSourceResponse, ServerSentEvent

from ist_api.core.db import get_rls_session
from ist_api.core.deps import get_valkey
from ist_api.core.guards import require_dpdp_consent
from ist_api.core.security import AuthPrincipal
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.identity.models import User, WorkspaceLens
from ist_api.domains.pulse import service
from ist_api.domains.pulse.schemas import (
    CreateGuildRequest,
    CreatePulsePostRequest,
    GuildListResponse,
    GuildSummary,
    PulseFeedResponse,
    PulseMatchmakingResponse,
    PulsePostSummary,
)

router = APIRouter(tags=["pulse"])


@router.get("/api/v1/pulse/guilds", response_model=GuildListResponse)
async def list_guilds_route(
    principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("PULSE_SOCIAL"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> GuildListResponse:
    """List cross-campus engineering Guilds (DPDP PULSE_SOCIAL gated)."""
    return await service.list_guilds(principal=principal, session=session)


@router.post("/api/v1/pulse/guilds", response_model=GuildSummary)
async def create_guild_route(
    req: CreateGuildRequest,
    principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("PULSE_SOCIAL"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> GuildSummary:
    """Create a cross-campus Guild (DPDP PULSE_SOCIAL gated)."""
    return await service.create_guild(principal=principal, session=session, req=req)


@router.post("/api/v1/pulse/guilds/{guild_id}/join", response_model=GuildSummary)
async def join_guild_route(
    guild_id: UUID,
    principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("PULSE_SOCIAL"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> GuildSummary:
    """Join a cross-campus Guild (DPDP PULSE_SOCIAL gated)."""
    return await service.join_guild(principal=principal, session=session, guild_id=guild_id)


@router.post("/api/v1/pulse/posts", response_model=PulsePostSummary)
async def create_pulse_post_route(
    req: CreatePulsePostRequest,
    principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("PULSE_SOCIAL"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> PulsePostSummary:
    """Publish a typed IST Pulse post and fan out to Valkey Guild feeds."""
    return await service.create_pulse_post(
        principal=principal,
        session=session,
        req=req,
        valkey=valkey,
    )


@router.get("/api/v1/pulse/feed", response_model=PulseFeedResponse)
async def get_pulse_feed_route(
    principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("PULSE_SOCIAL"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
    campus: Annotated[str | None, Query()] = None,
    guild_id: Annotated[UUID | None, Query()] = None,
    post_type: Annotated[str | None, Query()] = None,
    lens: Annotated[WorkspaceLens | None, Query()] = None,
    mode: Annotated[str, Query()] = "chronological",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> PulseFeedResponse:
    """Return DPDP-safe, Exam-Lens-filtered cross-campus Pulse feed."""
    return await service.get_pulse_feed(
        principal=principal,
        session=session,
        valkey=valkey,
        campus_filter=campus,
        guild_id=guild_id,
        post_type=post_type,
        lens_override=lens,
        mode=mode,
        limit=limit,
    )


@router.get("/api/v1/pulse/matchmaking", response_model=PulseMatchmakingResponse)
async def pulse_matchmaking_route(
    principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("PULSE_SOCIAL"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    q: str = Query(default="distributed systems python react", min_length=2, max_length=200),
    limit: int = Query(default=10, ge=1, le=30),
) -> PulseMatchmakingResponse:
    """pgvector 0.8.7 iterative HNSW matchmaking (zero profiling for minors)."""
    return await service.get_cross_campus_matchmaking(
        principal=principal,
        session=session,
        skills_query=q,
        limit=limit,
    )


@router.get("/sse/v1/pulse/stream")
async def pulse_events_sse(
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("PULSE_SOCIAL"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
    max_events: int | None = Query(default=None, ge=1, le=100),
) -> EventSourceResponse:
    """Stream real-time Pulse fan-out events while muting non-academic events in EXAM_FOCUS."""
    user = (
        await session.execute(select(User).where(User.id == principal.user_id))
    ).scalar_one()
    exam_muted = user.active_lens == WorkspaceLens.EXAM_FOCUS
    await session.commit()

    async def _event_stream() -> AsyncIterator[ServerSentEvent]:
        sent = 0
        yield ServerSentEvent(
            event="ready",
            data=json.dumps({"exam_focus_muted": exam_muted}),
        )
        sent += 1
        if max_events is not None and sent >= max_events:
            return

        pubsub = valkey.raw.pubsub()
        channel = valkey.pulse_events_channel(str(principal.campus_id))
        await pubsub.subscribe(channel)
        try:
            while True:
                if await request.is_disconnected():
                    break
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
                if msg is not None and msg.get("data") is not None:
                    raw = str(msg["data"])
                    parsed = json.loads(raw)
                    if exam_muted and not bool(parsed.get("is_academic_safe", False)):
                        yield ServerSentEvent(
                            event="suppressed",
                            data=json.dumps({"suppressed": True}),
                        )
                    else:
                        yield ServerSentEvent(event="pulse_post", data=raw)
                    sent += 1
                    if max_events is not None and sent >= max_events:
                        break
        finally:
            await pubsub.unsubscribe(channel)
            close_fn = cast(Callable[[], Awaitable[None]], pubsub.aclose)
            await close_fn()

    return EventSourceResponse(
        _event_stream(),
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        ping=15,
    )
