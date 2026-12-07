"""SQLAlchemy 2.0.59 async ORM models for Schema 07: live_rooms."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from ist_api.db.base import Base


class Room(Base):
    """Multi-mode LiveKit + Hocuspocus room shell."""

    __tablename__ = "rooms"
    __table_args__ = (
        CheckConstraint(
            "active_mode IN ('BUILD', 'KARAOKE_JAM', 'GAMING', 'STUDY_LIBRARY')",
            name="active_mode",
        ),
        Index("ix_live_rooms_campus_active", "campus_id", "is_active"),
        {"schema": "live_rooms"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    host_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.users.id"), nullable=False
    )
    guild_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("forge_pulse.guilds.id")
    )
    slug: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    active_mode: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'BUILD'")
    )
    is_cross_campus: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    livekit_room_name: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class YjsSnapshot(Base):
    """Debounced binary Yjs CRDT state snapshot with direct campus_id for O(1) RLS."""

    __tablename__ = "yjs_snapshots"
    __table_args__ = (
        Index("ix_live_rooms_yjs_campus_room", "campus_id", "room_id"),
        {"schema": "live_rooms"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    room_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("live_rooms.rooms.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    state_vector: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class KaraokeQueueItem(Base):
    """Stage singer queue for Multi-Mode Live Rooms KARAOKE_JAM mode."""

    __tablename__ = "karaoke_queue"
    __table_args__ = (
        CheckConstraint("duration_ms > 0", name="duration_ms"),
        CheckConstraint(
            "status IN ('QUEUED', 'ON_STAGE', 'DONE', 'SKIPPED')",
            name="status",
        ),
        Index("ix_karaoke_queue_room_status", "room_id", "status", "created_at"),
        {"schema": "live_rooms"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    room_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("live_rooms.rooms.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity.users.id", ondelete="CASCADE"),
        nullable=False,
    )
    display_name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    track_id: Mapped[str] = mapped_column(Text, nullable=False)
    track_title: Mapped[str] = mapped_column(Text, nullable=False)
    artist: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    duration_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("180000")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'QUEUED'"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
