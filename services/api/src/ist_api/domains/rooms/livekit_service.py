"""LiveKit v1.9.12 SFU token minting and RoomService DataChannel integration."""

from __future__ import annotations

import json
import logging
from datetime import timedelta
from typing import Any

from livekit import api as lk_api
from livekit.protocol.models import DataPacket
from livekit.protocol.room import CreateRoomRequest, SendDataRequest

from ist_api.core.config import settings

_LOGGER = logging.getLogger("ist_api.rooms.livekit")


def mint_livekit_room_token(
    *,
    identity: str,
    display_name: str,
    livekit_room_name: str,
    can_publish: bool,
    metadata: dict[str, Any] | None = None,
    ttl_seconds: int = 3600,
) -> str:
    """Mint a short-lived LiveKit room JWT with strict Stage vs Audience publish grants."""
    grants = lk_api.VideoGrants(
        room_join=True,
        room=livekit_room_name,
        can_publish=can_publish,
        can_subscribe=True,
        can_publish_data=True,
        can_update_own_metadata=True,
    )
    token = (
        lk_api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity(identity)
        .with_name(display_name)
        .with_ttl(timedelta(seconds=ttl_seconds))
        .with_grants(grants)
    )
    if metadata is not None:
        token = token.with_metadata(json.dumps(metadata, separators=(",", ":")))
    return token.to_jwt()


async def ensure_livekit_room(
    *,
    livekit_room_name: str,
    metadata: dict[str, Any],
) -> bool:
    """Create or ensure room exists on LiveKit v1.9.12 SFU."""
    try:
        async with lk_api.LiveKitAPI(
            url=settings.livekit_url,
            api_key=settings.livekit_api_key,
            api_secret=settings.livekit_api_secret,
        ) as lk:
            await lk.room.create_room(
                CreateRoomRequest(
                    name=livekit_room_name,
                    empty_timeout=600,
                    max_participants=100,
                    metadata=json.dumps(metadata, separators=(",", ":")),
                )
            )
        return True
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning(
            "LiveKit ensure_room failed room=%s err=%s",
            livekit_room_name,
            type(exc).__name__,
        )
        return False


async def broadcast_livekit_data(
    *,
    livekit_room_name: str,
    payload: dict[str, Any],
) -> bool:
    """Broadcast authoritative room mode/clock state over LiveKit DataChannel."""
    try:
        async with lk_api.LiveKitAPI(
            url=settings.livekit_url,
            api_key=settings.livekit_api_key,
            api_secret=settings.livekit_api_secret,
        ) as lk:
            await lk.room.send_data(
                SendDataRequest(
                    room=livekit_room_name,
                    data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
                    kind=DataPacket.Kind.RELIABLE,
                    topic="ist-room-state",
                )
            )
        return True
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning(
            "LiveKit send_data failed room=%s err=%s",
            livekit_room_name,
            type(exc).__name__,
        )
        return False
