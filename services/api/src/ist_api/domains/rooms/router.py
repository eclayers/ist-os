"""Multi-Mode Live Rooms FastAPI router: DPDP LIVE_ROOMS gated LiveKit, Hocuspocus & Clock."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette import EventSourceResponse, ServerSentEvent

from ist_api.core.db import get_rls_session
from ist_api.core.deps import get_valkey
from ist_api.core.guards import require_dpdp_consent
from ist_api.core.security import AuthPrincipal
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.rooms import service
from ist_api.domains.rooms.schemas import (
    CreateRoomRequest,
    KaraokeQueueAddRequest,
    KaraokeQueueItemSummary,
    KaraokeQueueResponse,
    RoomClockStateResponse,
    RoomClockUpdateRequest,
    RoomJoinResponse,
    RoomListResponse,
    SwitchRoomModeRequest,
    SwitchRoomModeResponse,
)

router = APIRouter(tags=["rooms"])


@router.get("/api/v1/rooms", response_model=RoomListResponse)
async def list_rooms_route(
    _principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("LIVE_ROOMS"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> RoomListResponse:
    """List active Multi-Mode Live Rooms (DPDP LIVE_ROOMS gated)."""
    return await service.list_rooms(session=session)


@router.post("/api/v1/rooms", response_model=RoomJoinResponse)
async def create_room_route(
    req: CreateRoomRequest,
    principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("LIVE_ROOMS"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> RoomJoinResponse:
    """Create LiveKit + Hocuspocus 4.9.0 Live Room and return signed session tokens."""
    return await service.create_room(
        principal=principal,
        session=session,
        req=req,
        valkey=valkey,
    )


@router.post("/api/v1/rooms/{room_id}/join", response_model=RoomJoinResponse)
async def join_room_route(
    room_id: UUID,
    principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("LIVE_ROOMS"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> RoomJoinResponse:
    """Mint Stage/Audience LiveKit JWT + Hocuspocus Ed25519 room token."""
    return await service.join_room(
        principal=principal,
        session=session,
        room_id=room_id,
        valkey=valkey,
    )


@router.patch("/api/v1/rooms/{room_id}/mode", response_model=SwitchRoomModeResponse)
async def switch_room_mode_route(
    room_id: UUID,
    req: SwitchRoomModeRequest,
    principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("LIVE_ROOMS"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> SwitchRoomModeResponse:
    """Atomically swap active_mode and broadcast over LiveKit DataChannel & Valkey."""
    return await service.switch_room_mode(
        principal=principal,
        session=session,
        room_id=room_id,
        new_mode=req.active_mode,
        valkey=valkey,
    )


@router.get("/api/v1/rooms/{room_id}/karaoke/queue", response_model=KaraokeQueueResponse)
async def list_karaoke_queue_route(
    room_id: UUID,
    _principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("LIVE_ROOMS"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> KaraokeQueueResponse:
    """List Karaoke/Jam stage singer queue."""
    return await service.list_karaoke_queue(session=session, room_id=room_id)


@router.post("/api/v1/rooms/{room_id}/karaoke/queue", response_model=KaraokeQueueItemSummary)
async def add_karaoke_queue_route(
    room_id: UUID,
    req: KaraokeQueueAddRequest,
    principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("LIVE_ROOMS"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> KaraokeQueueItemSummary:
    """Add track to Karaoke/Jam stage queue."""
    return await service.add_karaoke_queue_item(
        principal=principal,
        session=session,
        room_id=room_id,
        req=req,
        valkey=valkey,
    )


@router.post(
    "/api/v1/rooms/{room_id}/karaoke/stage/{item_id}/activate",
    response_model=RoomClockStateResponse,
)
async def activate_karaoke_stage_route(
    room_id: UUID,
    item_id: UUID,
    principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("LIVE_ROOMS"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> RoomClockStateResponse:
    """Promote queued singer to Stage and start Valkey Master Clock."""
    return await service.activate_karaoke_stage_item(
        principal=principal,
        session=session,
        room_id=room_id,
        item_id=item_id,
        valkey=valkey,
    )


@router.post("/api/v1/rooms/{room_id}/clock", response_model=RoomClockStateResponse)
async def update_room_clock_route(
    room_id: UUID,
    req: RoomClockUpdateRequest,
    principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("LIVE_ROOMS"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> RoomClockStateResponse:
    """Update Valkey room:clock:{room_id} for Karaoke or Study Pomodoro sync."""
    return await service.update_room_clock(
        principal=principal,
        session=session,
        room_id=room_id,
        req=req,
        valkey=valkey,
    )


@router.get("/api/v1/rooms/{room_id}/clock", response_model=RoomClockStateResponse)
async def get_room_clock_route(
    room_id: UUID,
    _principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("LIVE_ROOMS"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> RoomClockStateResponse:
    """Get authoritative Valkey Master Clock + server_now_ms for 3-ping RTT alignment."""
    return await service.get_room_clock(session=session, room_id=room_id, valkey=valkey)


@router.get("/sse/v1/rooms/{room_id}/events")
async def room_events_sse(
    room_id: UUID,
    request: Request,
    _principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("LIVE_ROOMS"))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
    max_events: int | None = Query(default=None, ge=1, le=100),
) -> EventSourceResponse:
    """SSE stream pushing mode switches, clock sync, and stage updates in < 100ms."""
    clock = await service.get_room_clock(session=session, room_id=room_id, valkey=valkey)
    await session.commit()

    async def _event_stream() -> AsyncIterator[ServerSentEvent]:
        sent = 0
        yield ServerSentEvent(
            event="room_snapshot",
            data=clock.model_dump_json(),
        )
        sent += 1
        if max_events is not None and sent >= max_events:
            return

        pubsub = valkey.raw.pubsub()
        channel = valkey.room_events_channel(str(room_id))
        await pubsub.subscribe(channel)
        try:
            while True:
                if await request.is_disconnected():
                    break
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
                if msg is not None and msg.get("data") is not None:
                    yield ServerSentEvent(event="room_event", data=str(msg["data"]))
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
