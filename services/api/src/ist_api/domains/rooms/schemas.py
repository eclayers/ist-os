"""Pydantic v2 contracts for Multi-Mode Live Rooms (LiveKit + Hocuspocus 4.9.0 + Valkey Clock)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

RoomMode = Literal["BUILD", "KARAOKE_JAM", "GAMING", "STUDY_LIBRARY"]
ClockState = Literal["STOPPED", "PLAYING", "PAUSED"]
PomodoroPhase = Literal["FOCUS_25", "BREAK_5", "FOCUS_50", "BREAK_10"]


class RoomClockStateResponse(BaseModel):
    """Server-authoritative Valkey Master-Clock state with server_now_ms for RTT skew sync."""

    room_id: UUID
    server_now_ms: int
    mode: RoomMode
    state: ClockState
    track_id: str | None = None
    track_title: str | None = None
    started_at_ms: int = 0
    offset_ms: int = 0
    pomodoro_phase: PomodoroPhase = "FOCUS_25"
    pomodoro_duration_ms: int = 25 * 60 * 1000
    active_singer_id: str | None = None


class CreateRoomRequest(BaseModel):
    """Create a Multi-Mode Live Room backed by LiveKit v1.9 + Hocuspocus 4.9.0."""

    title: str = Field(min_length=2, max_length=120)
    slug: str | None = Field(default=None, max_length=64)
    guild_id: UUID | None = None
    active_mode: RoomMode = "BUILD"
    is_cross_campus: bool = True


class RoomSummary(BaseModel):
    """Live Room metadata record."""

    id: UUID
    campus_id: UUID
    host_user_id: UUID
    guild_id: UUID | None
    slug: str
    title: str
    active_mode: RoomMode
    is_cross_campus: bool
    livekit_room_name: str
    is_active: bool
    created_at: datetime


class RoomListResponse(BaseModel):
    """List of active campus & cross-campus Live Rooms."""

    rooms: list[RoomSummary]


class RoomJoinResponse(BaseModel):
    """Credentials & endpoints to connect to LiveKit SFU and Hocuspocus 4.9.0 CRDT."""

    room: RoomSummary
    livekit_ws_url: str
    livekit_token: str
    can_publish: bool
    is_stage_performer: bool
    hocuspocus_token: str
    hocuspocus_ws_urls: list[str]
    clock: RoomClockStateResponse


class SwitchRoomModeRequest(BaseModel):
    """Atomically swap active_mode (BUILD / KARAOKE_JAM / GAMING / STUDY_LIBRARY)."""

    active_mode: RoomMode


class SwitchRoomModeResponse(BaseModel):
    """Updated room mode broadcast state."""

    room_id: UUID
    active_mode: RoomMode
    livekit_dispatched: bool
    switched_at_ms: int


class KaraokeQueueAddRequest(BaseModel):
    """Enqueue a song into Karaoke/Jam stage queue."""

    track_id: str = Field(min_length=1, max_length=80)
    track_title: str = Field(min_length=1, max_length=160)
    artist: str = Field(default="IST Backing Track", max_length=120)
    duration_ms: int = Field(default=180_000, ge=5000, le=900_000)


class KaraokeQueueItemSummary(BaseModel):
    """Karaoke stage queue entry."""

    id: UUID
    room_id: UUID
    user_id: UUID
    display_name: str
    track_id: str
    track_title: str
    artist: str
    duration_ms: int
    status: str
    created_at: datetime


class KaraokeQueueResponse(BaseModel):
    """Current Karaoke/Jam queue for a room."""

    room_id: UUID
    items: list[KaraokeQueueItemSummary]


class RoomClockUpdateRequest(BaseModel):
    """Update Valkey Master Clock for Karaoke backing track or Study Pomodoro."""

    state: ClockState = "PLAYING"
    track_id: str | None = Field(default=None, max_length=80)
    track_title: str | None = Field(default=None, max_length=160)
    offset_ms: int = Field(default=0, ge=0)
    pomodoro_phase: PomodoroPhase = "FOCUS_25"
    pomodoro_duration_ms: int = Field(default=25 * 60 * 1000, ge=60_000, le=3_600_000)
