"""Multi-Mode Live Rooms domain service: LiveKit v1.9, Hocuspocus 4.9.0 tokens, Valkey Clock."""

from __future__ import annotations

import json
import re
import time
from uuid import UUID, uuid4

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.config import settings
from ist_api.core.errors import AppProblemError
from ist_api.core.security import AuthPrincipal, issue_hocuspocus_room_token
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.identity.models import RoleTier, User
from ist_api.domains.rooms.livekit_service import (
    broadcast_livekit_data,
    ensure_livekit_room,
    mint_livekit_room_token,
)
from ist_api.domains.rooms.models import KaraokeQueueItem, Room
from ist_api.domains.rooms.schemas import (
    ClockState,
    CreateRoomRequest,
    KaraokeQueueAddRequest,
    KaraokeQueueItemSummary,
    KaraokeQueueResponse,
    PomodoroPhase,
    RoomClockStateResponse,
    RoomClockUpdateRequest,
    RoomJoinResponse,
    RoomListResponse,
    RoomMode,
    RoomSummary,
    SwitchRoomModeResponse,
)

_SLUG_RE = re.compile(r"[^a-z0-9-]+")


def _now_ms() -> int:
    return int(time.time() * 1000)


def _to_room_summary(room: Room) -> RoomSummary:
    return RoomSummary(
        id=room.id,
        campus_id=room.campus_id,
        host_user_id=room.host_user_id,
        guild_id=room.guild_id,
        slug=room.slug,
        title=room.title,
        active_mode=room.active_mode,  # type: ignore[arg-type]
        is_cross_campus=room.is_cross_campus,
        livekit_room_name=room.livekit_room_name,
        is_active=room.is_active,
        created_at=room.created_at,
    )


def _parse_clock_hash(
    room_id: UUID,
    active_mode: RoomMode,
    raw: dict[str, str],
) -> RoomClockStateResponse:
    state_raw = raw.get("state", "STOPPED")
    state: ClockState = (
        state_raw if state_raw in ("STOPPED", "PLAYING", "PAUSED") else "STOPPED"  # type: ignore[assignment]
    )
    phase_raw = raw.get("pomodoro_phase", "FOCUS_25")
    phase: PomodoroPhase = (
        phase_raw
        if phase_raw in ("FOCUS_25", "BREAK_5", "FOCUS_50", "BREAK_10")
        else "FOCUS_25"  # type: ignore[assignment]
    )
    return RoomClockStateResponse(
        room_id=room_id,
        server_now_ms=_now_ms(),
        mode=active_mode,
        state=state,
        track_id=raw.get("track_id") or None,
        track_title=raw.get("track_title") or None,
        started_at_ms=int(raw.get("started_at_ms", "0") or 0),
        offset_ms=int(raw.get("offset_ms", "0") or 0),
        pomodoro_phase=phase,
        pomodoro_duration_ms=int(raw.get("pomodoro_duration_ms", str(25 * 60 * 1000))),
        active_singer_id=raw.get("active_singer_id") or None,
    )


async def list_rooms(*, session: AsyncSession) -> RoomListResponse:
    """List active campus and cross-campus Live Rooms."""
    rooms = (
        await session.execute(
            select(Room).where(Room.is_active.is_(True)).order_by(Room.created_at.desc()).limit(50)
        )
    ).scalars().all()
    return RoomListResponse(rooms=[_to_room_summary(r) for r in rooms])


async def create_room(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    req: CreateRoomRequest,
    valkey: ValkeyClient,
) -> RoomJoinResponse:
    """Create a Multi-Mode Live Room, provision LiveKit room, and mint join tokens."""
    base_slug = _SLUG_RE.sub("-", (req.slug or req.title).lower()).strip("-")[:42] or "room"
    slug = f"{base_slug}-{uuid4().hex[:6]}"
    lk_room_name = f"ist-{slug}"

    room = Room(
        campus_id=principal.campus_id,
        host_user_id=principal.user_id,
        guild_id=req.guild_id,
        slug=slug,
        title=req.title.strip(),
        active_mode=req.active_mode,
        is_cross_campus=req.is_cross_campus,
        livekit_room_name=lk_room_name,
        is_active=True,
    )
    session.add(room)
    await session.flush()

    await ensure_livekit_room(
        livekit_room_name=lk_room_name,
        metadata={
            "room_id": str(room.id),
            "campus_id": str(room.campus_id),
            "active_mode": room.active_mode,
        },
    )

    clock_fields = {
        "mode": room.active_mode,
        "state": "STOPPED",
        "track_id": "",
        "track_title": "",
        "started_at_ms": "0",
        "offset_ms": "0",
        "pomodoro_phase": "FOCUS_25",
        "pomodoro_duration_ms": str(25 * 60 * 1000),
        "active_singer_id": str(principal.user_id),
    }
    await valkey.set_room_clock(str(room.id), clock_fields, ttl_seconds=7200)

    return await _build_join_response(
        principal=principal,
        session=session,
        room=room,
        valkey=valkey,
        force_stage=True,
    )


async def join_room(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    room_id: UUID,
    valkey: ValkeyClient,
) -> RoomJoinResponse:
    """Join an existing Live Room and mint Stage/Audience LiveKit + Hocuspocus tokens."""
    room = (await session.execute(select(Room).where(Room.id == room_id))).scalar_one_or_none()
    if room is None:
        raise AppProblemError(
            status=404,
            code="ROOM_NOT_FOUND",
            title="Live Room Not Found",
            detail="Requested Live Room does not exist or is outside your campus access.",
        )
    return await _build_join_response(
        principal=principal,
        session=session,
        room=room,
        valkey=valkey,
    )


async def _build_join_response(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    room: Room,
    valkey: ValkeyClient,
    force_stage: bool = False,
) -> RoomJoinResponse:
    user_row = (
        await session.execute(select(User.full_name).where(User.id == principal.user_id))
    ).first()
    display_name = str(user_row[0]) if user_row is not None else str(principal.user_id)[:8]

    raw_clock = await valkey.get_room_clock(str(room.id))
    active_singer_id = raw_clock.get("active_singer_id") or None

    is_stage = (
        force_stage
        or room.host_user_id == principal.user_id
        or active_singer_id == str(principal.user_id)
    )
    # In KARAOKE_JAM, strictly separate Stage (canPublish=True) vs Audience (canPublish=False)
    can_publish = is_stage if room.active_mode == "KARAOKE_JAM" else True

    lk_token = mint_livekit_room_token(
        identity=str(principal.user_id),
        display_name=display_name,
        livekit_room_name=room.livekit_room_name,
        can_publish=can_publish,
        metadata={
            "campus_id": str(principal.campus_id),
            "role": principal.role.value,
            "stage": is_stage,
        },
    )
    hocuspocus_token, _ = issue_hocuspocus_room_token(
        user_id=principal.user_id,
        user_campus_id=principal.campus_id,
        room_id=room.id,
        room_campus_id=room.campus_id,
        room_mode=room.active_mode,
        can_write=True,
        is_cross_campus=room.is_cross_campus,
    )

    clock = _parse_clock_hash(room.id, room.active_mode, raw_clock)  # type: ignore[arg-type]
    return RoomJoinResponse(
        room=_to_room_summary(room),
        livekit_ws_url=settings.livekit_ws_url,
        livekit_token=lk_token,
        can_publish=can_publish,
        is_stage_performer=is_stage,
        hocuspocus_token=hocuspocus_token,
        hocuspocus_ws_urls=list(settings.yjs_ws_urls),
        clock=clock,
    )


async def _assert_host_or_marshal(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    room: Room,
) -> None:
    if room.host_user_id == principal.user_id or principal.role in (
        RoleTier.FACULTY,
        RoleTier.CAMPUS_OPS,
        RoleTier.HOD_DEAN,
    ):
        return
    jit = (
        await session.execute(
            text(
                """
                SELECT id FROM identity.jit_role_grants
                WHERE user_id = :uid
                  AND scope_prefix = 'EVENT_MARSHAL'
                  AND valid_window @> now()
                  AND NOT revoked_early
                LIMIT 1
                """
            ),
            {"uid": principal.user_id},
        )
    ).first()
    if jit is None:
        raise AppProblemError(
            status=403,
            code="ROOM_HOST_REQUIRED",
            title="Room Host or Marshal Required",
            detail="Only the room host or an active EVENT_MARSHAL may switch room modes.",
        )


async def switch_room_mode(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    room_id: UUID,
    new_mode: RoomMode,
    valkey: ValkeyClient,
) -> SwitchRoomModeResponse:
    """Atomically swap room active_mode and broadcast state over LiveKit & Valkey Pub/Sub."""
    room = (
        await session.execute(select(Room).where(Room.id == room_id).with_for_update())
    ).scalar_one_or_none()
    if room is None:
        raise AppProblemError(
            status=404,
            code="ROOM_NOT_FOUND",
            title="Live Room Not Found",
            detail="Requested Live Room does not exist.",
        )

    await _assert_host_or_marshal(principal=principal, session=session, room=room)
    room.active_mode = new_mode
    await session.flush()

    switched_ms = _now_ms()
    await valkey.set_room_clock(
        str(room.id),
        {"mode": new_mode},
        ttl_seconds=7200,
    )
    event_payload = {
        "type": "MODE_SWITCHED",
        "room_id": str(room.id),
        "active_mode": new_mode,
        "switched_at_ms": switched_ms,
    }
    await valkey.publish_room_event(str(room.id), json.dumps(event_payload))
    lk_sent = await broadcast_livekit_data(
        livekit_room_name=room.livekit_room_name,
        payload=event_payload,
    )

    return SwitchRoomModeResponse(
        room_id=room.id,
        active_mode=new_mode,
        livekit_dispatched=lk_sent,
        switched_at_ms=switched_ms,
    )


async def add_karaoke_queue_item(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    room_id: UUID,
    req: KaraokeQueueAddRequest,
    valkey: ValkeyClient,
) -> KaraokeQueueItemSummary:
    """Add a singer/track to the Karaoke/Jam queue."""
    room = (await session.execute(select(Room).where(Room.id == room_id))).scalar_one_or_none()
    if room is None:
        raise AppProblemError(
            status=404,
            code="ROOM_NOT_FOUND",
            title="Live Room Not Found",
            detail="Requested Live Room does not exist.",
        )

    user_row = (
        await session.execute(select(User.full_name).where(User.id == principal.user_id))
    ).first()
    display_name = str(user_row[0]) if user_row is not None else "IST Singer"

    item = KaraokeQueueItem(
        campus_id=room.campus_id,
        room_id=room.id,
        user_id=principal.user_id,
        display_name=display_name,
        track_id=req.track_id.strip(),
        track_title=req.track_title.strip(),
        artist=req.artist.strip(),
        duration_ms=req.duration_ms,
        status="QUEUED",
    )
    session.add(item)
    await session.flush()

    await valkey.publish_room_event(
        str(room.id),
        json.dumps(
            {
                "type": "QUEUE_UPDATED",
                "room_id": str(room.id),
                "item_id": str(item.id),
            }
        ),
    )
    return KaraokeQueueItemSummary(
        id=item.id,
        room_id=item.room_id,
        user_id=item.user_id,
        display_name=item.display_name,
        track_id=item.track_id,
        track_title=item.track_title,
        artist=item.artist,
        duration_ms=item.duration_ms,
        status=item.status,
        created_at=item.created_at,
    )


async def list_karaoke_queue(
    *,
    session: AsyncSession,
    room_id: UUID,
) -> KaraokeQueueResponse:
    """List queued and on-stage Karaoke tracks for a Live Room."""
    items = (
        await session.execute(
            select(KaraokeQueueItem)
            .where(
                KaraokeQueueItem.room_id == room_id,
                KaraokeQueueItem.status.in_(("QUEUED", "ON_STAGE")),
            )
            .order_by(KaraokeQueueItem.created_at.asc())
        )
    ).scalars().all()
    return KaraokeQueueResponse(
        room_id=room_id,
        items=[
            KaraokeQueueItemSummary(
                id=i.id,
                room_id=i.room_id,
                user_id=i.user_id,
                display_name=i.display_name,
                track_id=i.track_id,
                track_title=i.track_title,
                artist=i.artist,
                duration_ms=i.duration_ms,
                status=i.status,
                created_at=i.created_at,
            )
            for i in items
        ],
    )


async def activate_karaoke_stage_item(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    room_id: UUID,
    item_id: UUID,
    valkey: ValkeyClient,
) -> RoomClockStateResponse:
    """Promote singer to Stage and start authoritative Valkey Master Clock."""
    room = (await session.execute(select(Room).where(Room.id == room_id))).scalar_one_or_none()
    if room is None:
        raise AppProblemError(
            status=404,
            code="ROOM_NOT_FOUND",
            title="Live Room Not Found",
            detail="Requested Live Room does not exist.",
        )

    item = (
        await session.execute(
            select(KaraokeQueueItem).where(
                KaraokeQueueItem.id == item_id,
                KaraokeQueueItem.room_id == room_id,
            )
        )
    ).scalar_one_or_none()
    if item is None:
        raise AppProblemError(
            status=404,
            code="QUEUE_ITEM_NOT_FOUND",
            title="Karaoke Queue Item Not Found",
            detail="Requested track was not found in the room queue.",
        )

    if principal.user_id != room.host_user_id and principal.user_id != item.user_id:
        await _assert_host_or_marshal(principal=principal, session=session, room=room)

    await session.execute(
        text(
            """
            UPDATE live_rooms.karaoke_queue
            SET status = 'DONE'
            WHERE room_id = :rid AND status = 'ON_STAGE'
            """
        ),
        {"rid": room_id},
    )
    item.status = "ON_STAGE"
    await session.flush()

    started_ms = _now_ms()
    clock_fields = {
        "mode": room.active_mode,
        "state": "PLAYING",
        "track_id": item.track_id,
        "track_title": item.track_title,
        "started_at_ms": str(started_ms),
        "offset_ms": "0",
        "active_singer_id": str(item.user_id),
    }
    await valkey.set_room_clock(str(room.id), clock_fields, ttl_seconds=7200)

    event_payload = {
        "type": "CLOCK_SYNC",
        "room_id": str(room.id),
        "track_id": item.track_id,
        "track_title": item.track_title,
        "started_at_ms": started_ms,
        "offset_ms": 0,
        "state": "PLAYING",
        "active_singer_id": str(item.user_id),
    }
    await valkey.publish_room_event(str(room.id), json.dumps(event_payload))
    await broadcast_livekit_data(livekit_room_name=room.livekit_room_name, payload=event_payload)

    return _parse_clock_hash(room.id, room.active_mode, clock_fields)  # type: ignore[arg-type]


async def update_room_clock(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    room_id: UUID,
    req: RoomClockUpdateRequest,
    valkey: ValkeyClient,
) -> RoomClockStateResponse:
    """Update Valkey room:clock:{room_id} for Karaoke NTP sync or Study Pomodoro."""
    room = (await session.execute(select(Room).where(Room.id == room_id))).scalar_one_or_none()
    if room is None:
        raise AppProblemError(
            status=404,
            code="ROOM_NOT_FOUND",
            title="Live Room Not Found",
            detail="Requested Live Room does not exist.",
        )

    started_ms = _now_ms() if req.state == "PLAYING" else 0
    clock_fields = {
        "mode": room.active_mode,
        "state": req.state,
        "track_id": req.track_id or "",
        "track_title": req.track_title or "",
        "started_at_ms": str(started_ms),
        "offset_ms": str(req.offset_ms),
        "pomodoro_phase": req.pomodoro_phase,
        "pomodoro_duration_ms": str(req.pomodoro_duration_ms),
        "active_singer_id": str(principal.user_id),
    }
    await valkey.set_room_clock(str(room.id), clock_fields, ttl_seconds=7200)

    event_payload = {
        "type": "CLOCK_SYNC",
        "room_id": str(room.id),
        **clock_fields,
        "started_at_ms": started_ms,
        "offset_ms": req.offset_ms,
        "pomodoro_duration_ms": req.pomodoro_duration_ms,
    }
    await valkey.publish_room_event(str(room.id), json.dumps(event_payload))
    await broadcast_livekit_data(livekit_room_name=room.livekit_room_name, payload=event_payload)
    return _parse_clock_hash(room.id, room.active_mode, clock_fields)  # type: ignore[arg-type]


async def get_room_clock(
    *,
    session: AsyncSession,
    room_id: UUID,
    valkey: ValkeyClient,
) -> RoomClockStateResponse:
    """Return authoritative Valkey room:clock:{room_id} + server_now_ms for RTT skew math."""
    room = (await session.execute(select(Room).where(Room.id == room_id))).scalar_one_or_none()
    if room is None:
        raise AppProblemError(
            status=404,
            code="ROOM_NOT_FOUND",
            title="Live Room Not Found",
            detail="Requested Live Room does not exist.",
        )
    raw = await valkey.get_room_clock(str(room.id))
    return _parse_clock_hash(room.id, room.active_mode, raw)  # type: ignore[arg-type]
