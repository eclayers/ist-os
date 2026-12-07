"""Ops Broadcasts, SLA Tickets & SSE SLA Radar router."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette import EventSourceResponse, ServerSentEvent

from ist_api.core.db import get_rls_session
from ist_api.core.deps import get_temporal_signals, get_valkey
from ist_api.core.guards import require_roles
from ist_api.core.security import AuthPrincipal, get_current_principal
from ist_api.core.temporal import TemporalSignalClient
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.identity.models import RoleTier
from ist_api.domains.ops import service
from ist_api.domains.ops.schemas import (
    BroadcastListResponse,
    BroadcastRespondRequest,
    BroadcastRespondResponse,
    CreateBroadcastRequest,
    CreateBroadcastResponse,
    CreateTicketRequest,
    NudgeUnreadResponse,
    ResolveTicketResponse,
    TicketListResponse,
    TicketResponse,
)

router = APIRouter(tags=["ops"])


@router.get("/api/v1/ops/broadcasts", response_model=BroadcastListResponse)
async def list_broadcasts_route(
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> BroadcastListResponse:
    """List actionable campus broadcast cards and caller acknowledgement status."""
    return await service.list_broadcasts(principal=principal, session=session)


@router.get("/api/v1/ops/tickets", response_model=TicketListResponse)
async def list_tickets_route(
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> TicketListResponse:
    """List SLA tickets (reporter-scoped for students; full campus for Ops/HOD/Exec)."""
    return await service.list_tickets(principal=principal, session=session)


@router.post("/api/v1/ops/broadcasts", response_model=CreateBroadcastResponse)
async def create_broadcast_route(
    req: CreateBroadcastRequest,
    principal: Annotated[
        AuthPrincipal,
        Depends(require_roles(RoleTier.FACULTY, RoleTier.CAMPUS_OPS, RoleTier.HOD_DEAN)),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> CreateBroadcastResponse:
    """Create actionable JSON broadcast card."""
    return await service.create_broadcast(principal=principal, session=session, req=req)


@router.post(
    "/api/v1/ops/broadcasts/{broadcast_id}/respond",
    response_model=BroadcastRespondResponse,
)
async def respond_broadcast_route(
    broadcast_id: UUID,
    req: BroadcastRespondRequest,
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> BroadcastRespondResponse:
    """Acknowledge or respond to an actionable broadcast card."""
    return await service.respond_to_broadcast(
        principal=principal,
        session=session,
        broadcast_id=broadcast_id,
        req=req,
    )


@router.post(
    "/api/v1/ops/broadcasts/{broadcast_id}/nudge-unread",
    response_model=NudgeUnreadResponse,
)
async def nudge_unread_route(
    broadcast_id: UUID,
    principal: Annotated[
        AuthPrincipal,
        Depends(require_roles(RoleTier.FACULTY, RoleTier.CAMPUS_OPS, RoleTier.HOD_DEAN)),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> NudgeUnreadResponse:
    """Nudge only non-responding recipients for an actionable broadcast."""
    return await service.nudge_unread_broadcast(
        principal=principal,
        session=session,
        broadcast_id=broadcast_id,
    )


@router.post("/api/v1/ops/tickets", response_model=TicketResponse)
async def create_ticket_route(
    req: CreateTicketRequest,
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> TicketResponse:
    """Open SLA-tracked ticket (P1:4h, P2:24h, P3:72h) and enqueue TicketSLAWorkflow."""
    return await service.create_sla_ticket(
        principal=principal,
        session=session,
        req=req,
        valkey=valkey,
    )


@router.get("/api/v1/ops/tickets/{ticket_id}", response_model=TicketResponse)
async def get_ticket_route(
    ticket_id: UUID,
    _principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> TicketResponse:
    """Get SLA ticket strictly inside SET LOCAL campus RLS scope."""
    return await service.get_ticket_by_id(session=session, ticket_id=ticket_id)


@router.post("/api/v1/ops/tickets/{ticket_id}/resolve", response_model=ResolveTicketResponse)
async def resolve_ticket_route(
    ticket_id: UUID,
    principal: Annotated[
        AuthPrincipal,
        Depends(require_roles(RoleTier.CAMPUS_OPS, RoleTier.HOD_DEAN)),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
    temporal_signals: Annotated[TemporalSignalClient, Depends(get_temporal_signals)],
) -> ResolveTicketResponse:
    """Resolve ticket, remove from Valkey watchdog, and signal TicketSLAWorkflow."""
    return await service.resolve_sla_ticket(
        principal=principal,
        session=session,
        ticket_id=ticket_id,
        valkey=valkey,
        temporal_signals=temporal_signals,
    )


@router.get("/sse/v1/ops/sla-radar")
async def ops_sla_radar_sse(
    request: Request,
    principal: Annotated[
        AuthPrincipal,
        Depends(require_roles(RoleTier.CAMPUS_OPS, RoleTier.HOD_DEAN)),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
    max_events: int | None = Query(default=None, ge=1, le=100),
) -> EventSourceResponse:
    """SSE stream (Bearer or HttpOnly cookie) pushing SLA countdown ticks & escalations."""
    open_rows = (
        await session.execute(
            text(
                """
                SELECT id, severity, status, escalation_level, sla_due_at
                FROM ops_sla.tickets
                WHERE status IN ('OPEN', 'IN_PROGRESS')
                ORDER BY sla_due_at ASC
                LIMIT 50
                """
            )
        )
    ).mappings().all()
    await session.commit()

    snapshot = [
        {
            "ticket_id": str(r["id"]),
            "severity": str(r["severity"]),
            "status": str(r["status"]),
            "escalation_level": int(r["escalation_level"]),
            "sla_due_at": r["sla_due_at"].isoformat(),
        }
        for r in open_rows
    ]

    async def _event_stream() -> AsyncIterator[ServerSentEvent]:
        sent = 0
        yield ServerSentEvent(
            event="snapshot",
            data=json.dumps({"campus_id": str(principal.campus_id), "tickets": snapshot}),
        )
        sent += 1
        if max_events is not None and sent >= max_events:
            return

        pubsub = valkey.raw.pubsub()
        channel = valkey.ops_sla_channel(str(principal.campus_id))
        await pubsub.subscribe(channel)
        last_tick = asyncio.get_running_loop().time()
        try:
            while True:
                if await request.is_disconnected():
                    break
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
                if msg is not None and msg.get("data") is not None:
                    yield ServerSentEvent(event="sla_event", data=str(msg["data"]))
                    sent += 1
                    if max_events is not None and sent >= max_events:
                        break
                now_loop = asyncio.get_running_loop().time()
                if now_loop - last_tick >= 15.0:
                    last_tick = now_loop
                    yield ServerSentEvent(
                        event="tick",
                        data=json.dumps({"ts": datetime.now(UTC).isoformat()}),
                    )
                    sent += 1
                    if max_events is not None and sent >= max_events:
                        break
        finally:
            await pubsub.unsubscribe(channel)
            close_fn = cast(Callable[[], Awaitable[None]], pubsub.aclose)
            await close_fn()

    return EventSourceResponse(
        _event_stream(),
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
        ping=10,
    )
