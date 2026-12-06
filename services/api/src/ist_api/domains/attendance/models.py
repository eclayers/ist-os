"""SQLAlchemy 2.0.59 async ORM models for Schema 03: attendance."""

from __future__ import annotations

import enum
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
    LargeBinary,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, MACADDR, TSTZRANGE
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from ist_api.db.base import Base


class MarkStatus(enum.StrEnum):
    """Canonical attendance record status enum."""

    PRESENT = "PRESENT"
    LATE = "LATE"
    ABSENT = "ABSENT"
    ON_DUTY = "ON_DUTY"
    MEDICAL_EXCUSED = "MEDICAL_EXCUSED"


class MarkSource(enum.StrEnum):
    """Canonical attendance verification source enum."""

    QR_BLE = "QR_BLE"
    QR_WIFI = "QR_WIFI"
    OFFLINE_SYNC = "OFFLINE_SYNC"
    FACULTY_MANUAL = "FACULTY_MANUAL"
    OD_AUTO = "OD_AUTO"
    MEDICAL_OCR = "MEDICAL_OCR"
    NISP_WAIVER = "NISP_WAIVER"


class AttendanceSession(Base):
    """Live faculty attendance capture session."""

    __tablename__ = "sessions"
    __table_args__ = (
        Index("ix_attendance_sessions_campus_course", "campus_id", "course_id", "opened_at"),
        {"schema": "attendance"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    timetable_slot_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("academics.timetable_slots.id")
    )
    course_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("academics.courses.id"), nullable=False
    )
    batch_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("academics.student_batches.id"), nullable=False
    )
    faculty_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.users.id"), nullable=False
    )
    venue_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("arena_events.venues.id"), nullable=False
    )
    hmac_secret_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    qr_rotation_sec: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("5")
    )
    grace_window_min: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("10")
    )
    session_weight: Mapped[Decimal] = mapped_column(
        Numeric(3, 1), nullable=False, server_default=text("1.0")
    )
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_locked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )


class AttendanceRecord(Base):
    """ACID source-of-truth attendance mark with deterministic offline idempotency."""

    __tablename__ = "records"
    __table_args__ = (
        UniqueConstraint("session_id", "student_id"),
        UniqueConstraint("campus_id", "idempotency_key"),
        Index("ix_attendance_records_campus_student", "campus_id", "student_id", "marked_at"),
        {"schema": "attendance"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    session_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("attendance.sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    student_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.users.id"), nullable=False
    )
    status: Mapped[MarkStatus] = mapped_column(
        Enum(MarkStatus, name="mark_status", schema="attendance", create_type=False),
        nullable=False,
    )
    source: Mapped[MarkSource] = mapped_column(
        Enum(MarkSource, name="mark_source", schema="attendance", create_type=False),
        nullable=False,
    )
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    exemption_req_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    marked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    override_reason: Mapped[str | None] = mapped_column(Text)


class ScanTelemetry(Base):
    """TimescaleDB hypertable for raw Triple-Signal scan telemetry (zero incoming FKs)."""

    __tablename__ = "scan_telemetry"
    __table_args__ = (
        CheckConstraint(
            "verdict IN ("
            "'ACCEPTED', 'REJECT_EXPIRED_QR', 'REJECT_PROXIMITY', "
            "'REJECT_COOLDOWN', 'REJECT_REPLAY'"
            ")",
            name="verdict",
        ),
        Index(
            "ix_scan_telemetry_campus_session_scanned",
            "campus_id",
            "session_id",
            "scanned_at",
        ),
        {"schema": "attendance"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    session_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    student_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    device_pubkey_hash: Mapped[str] = mapped_column(Text, nullable=False)
    qr_nonce: Mapped[str] = mapped_column(Text, nullable=False)
    ble_beacon_id: Mapped[str | None] = mapped_column(Text)
    ble_rssi: Mapped[int | None] = mapped_column(SmallInteger)
    wifi_bssid: Mapped[str | None] = mapped_column(MACADDR)
    client_captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    scanned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True, server_default=text("now()")
    )
    verdict: Mapped[str] = mapped_column(Text, nullable=False)


class ExemptionRequest(Base):
    """Event OD, Medical OCR, and NISP Founder relief requests."""

    __tablename__ = "exemption_requests"
    __table_args__ = (
        CheckConstraint(
            "exemption_type IN ('EVENT_OD', 'MEDICAL_LEAVE', 'NISP_FOUNDER')",
            name="exemption_type",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED')",
            name="status",
        ),
        Index("ix_attendance_exemptions_campus_student", "campus_id", "student_id", "status"),
        {"schema": "attendance"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    student_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity.users.id", ondelete="CASCADE"),
        nullable=False,
    )
    exemption_type: Mapped[str] = mapped_column(Text, nullable=False)
    event_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("arena_events.events.id")
    )
    affected_window: Mapped[Any] = mapped_column(TSTZRANGE, nullable=False)
    s3_object_key: Mapped[str | None] = mapped_column(Text)
    ocr_extracted_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    tamper_risk_score: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'PENDING'")
    )
    reviewed_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.users.id")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class StudentCourseStanding(Base):
    """Read-only security_barrier view over student_course_standing_mv."""

    __tablename__ = "student_course_standing"
    __table_args__ = {"schema": "attendance", "info": {"is_view": True}}

    campus_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    student_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    course_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    threshold_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    weighted_attended: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    weighted_total: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    attendance_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    b_safe: Mapped[int] = mapped_column(Integer)
    r_needed: Mapped[int] = mapped_column(Integer)
