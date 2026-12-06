"""SQLAlchemy 2.0.59 async ORM models for Schema 04: arena_events."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, MACADDR, TSTZRANGE
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from ist_api.db.base import Base
from ist_api.domains.identity.models import RoleTier


class Venue(Base):
    """Campus classroom, lab, or auditorium venue."""

    __tablename__ = "venues"
    __table_args__ = (
        UniqueConstraint("campus_id", "code"),
        CheckConstraint("capacity > 0", name="capacity_positive"),
        {"schema": "arena_events"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    code: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    ble_beacon_mac: Mapped[str | None] = mapped_column(MACADDR)
    av_inventory: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )


class Event(Base):
    """Campus meetup, hackathon, fest, or cross-campus event."""

    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint(
            "scope IN ("
            "'CLUB_MEETUP', 'HACKATHON', 'FLAGSHIP_FEST', 'ACADEMIC_SEMINAR', 'CROSS_CAMPUS'"
            ")",
            name="scope",
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'IN_APPROVAL', 'APPROVED', 'LIVE', 'COMPLETED', 'CANCELLED')",
            name="status",
        ),
        Index("ix_arena_events_campus_status", "campus_id", "status"),
        {"schema": "arena_events"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    organizer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.users.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    is_od_eligible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    budget_inr: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0.00")
    )
    event_window: Mapped[Any] = mapped_column(TSTZRANGE, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'DRAFT'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class VenueBooking(Base):
    """Atomic venue slot lock guarded by partial GiST exclusion constraint."""

    __tablename__ = "venue_bookings"
    __table_args__ = (
        CheckConstraint(
            "status IN ('HELD', 'CONFIRMED', 'RELEASED', 'REJECTED')",
            name="status",
        ),
        Index("ix_arena_venue_bookings_campus_venue", "campus_id", "venue_id"),
        {"schema": "arena_events"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    venue_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("arena_events.venues.id"), nullable=False
    )
    event_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("arena_events.events.id")
    )
    booked_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.users.id"), nullable=False
    )
    booking_slot: Mapped[Any] = mapped_column(TSTZRANGE, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'HELD'")
    )


class ApprovalNode(Base):
    """Parallel approval DAG node evaluated by Temporal ApprovalDAGWorkflow."""

    __tablename__ = "approval_nodes"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('PENDING', 'APPROVED', 'REJECTED', 'SKIPPED')",
            name="decision",
        ),
        Index("ix_arena_approval_nodes_campus_event", "campus_id", "event_id"),
        {"schema": "arena_events"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    event_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("arena_events.events.id", ondelete="CASCADE"),
        nullable=False,
    )
    stage_name: Mapped[str] = mapped_column(Text, nullable=False)
    depends_on_node_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)), nullable=False, server_default=text("'{}'")
    )
    approver_role: Mapped[RoleTier] = mapped_column(
        Enum(RoleTier, name="role_tier", schema="identity", create_type=False),
        nullable=False,
    )
    assigned_to: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.users.id")
    )
    decision: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'PENDING'")
    )
    decided_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.users.id")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    comment: Mapped[str | None] = mapped_column(Text)


class EventPass(Base):
    """Dynamic QR entry pass and verifiable post-event certificate record."""

    __tablename__ = "event_passes"
    __table_args__ = (
        Index("ix_arena_event_passes_campus_event", "campus_id", "event_id"),
        {"schema": "arena_events"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    event_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("arena_events.events.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.users.id")
    )
    guest_name: Mapped[str | None] = mapped_column(Text)
    guest_kyc_hash: Mapped[str | None] = mapped_column(Text)
    pass_code_hash: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    certificate_sha256: Mapped[str | None] = mapped_column(Text)
    certificate_s3_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
