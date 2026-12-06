"""SQLAlchemy 2.0.59 async ORM models for Schema 01: identity."""

from __future__ import annotations

import enum
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSTZRANGE
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from ist_api.db.base import Base


class RoleTier(enum.StrEnum):
    """Canonical 8-tier RBAC roles across IST OS."""

    STUDENT = "STUDENT"
    CR_LEAD = "CR_LEAD"
    FACULTY = "FACULTY"
    INDUSTRY_MENTOR = "INDUSTRY_MENTOR"
    CAMPUS_OPS = "CAMPUS_OPS"
    HOD_DEAN = "HOD_DEAN"
    EXEC_MANAGEMENT = "EXEC_MANAGEMENT"
    EXTERNAL_SCOPED = "EXTERNAL_SCOPED"


class WorkspaceLens(enum.StrEnum):
    """Canonical UI operational lenses."""

    DEFAULT = "DEFAULT"
    EXAM_FOCUS = "EXAM_FOCUS"
    BUILDER = "BUILDER"


class Campus(Base):
    """Multi-campus tenant configuration and academic ordinance matrix."""

    __tablename__ = "campuses"
    __table_args__ = (
        CheckConstraint(
            "attendance_eval_mode IN ('PER_SUBJECT', 'AGGREGATE_AND_SUBJECT')",
            name="attendance_eval_mode",
        ),
        {"schema": "identity"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    code: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    partner_univ: Mapped[str | None] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'Asia/Kolkata'")
    )
    geofence_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    attendance_min_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, server_default=text("75.00")
    )
    attendance_eval_mode: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'PER_SUBJECT'")
    )
    condonation_band_min: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, server_default=text("65.00")
    )
    late_attendance_weight: Mapped[Decimal] = mapped_column(
        Numeric(3, 2), nullable=False, server_default=text("0.50")
    )
    nisp_founder_relief: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    event_finance_threshold: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("10000.00")
    )
    medical_doc_retention_days: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("180")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class User(Base):
    """Institutional user account with DPDP minor/guardian profiling guard."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("campus_id", "institutional_id"),
        CheckConstraint(
            "NOT (is_minor = true AND behavioral_profiling_enabled = true)",
            name="users_minor_no_profiling",
        ),
        Index("ix_identity_users_campus_id", "campus_id"),
        {"schema": "identity"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    institutional_id: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    date_of_birth: Mapped[date] = mapped_column(Date, nullable=False)
    is_minor: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    has_lawful_guardian: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    behavioral_profiling_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    base_role: Mapped[RoleTier] = mapped_column(
        Enum(RoleTier, name="role_tier", schema="identity", create_type=False),
        nullable=False,
        server_default=text("'STUDENT'"),
    )
    active_lens: Mapped[WorkspaceLens] = mapped_column(
        Enum(WorkspaceLens, name="workspace_lens", schema="identity", create_type=False),
        nullable=False,
        server_default=text("'DEFAULT'"),
    )
    ui_preferences: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ParentalConsent(Base):
    """DPDP Rules 10-11 verifiable parental/lawful-guardian consent registry."""

    __tablename__ = "parental_consents"
    __table_args__ = (
        CheckConstraint(
            "consent_scope IN ('PULSE_SOCIAL', 'LIVE_ROOMS', 'ALL_NON_ACADEMIC')",
            name="consent_scope",
        ),
        CheckConstraint(
            "verification_method IN ('DIGILOCKER_TOKEN', 'VERIFIED_ADULT_ACCOUNT')",
            name="verification_method",
        ),
        {"schema": "identity"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    student_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity.users.id", ondelete="CASCADE"),
        nullable=False,
    )
    guardian_full_name: Mapped[str] = mapped_column(Text, nullable=False)
    guardian_contact_hash: Mapped[str] = mapped_column(Text, nullable=False)
    consent_scope: Mapped[str] = mapped_column(Text, nullable=False)
    verification_method: Mapped[str] = mapped_column(Text, nullable=False)
    verification_token_hash: Mapped[str] = mapped_column(Text, nullable=False)
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(Text)


class Passkey(Base):
    """WebAuthn FIDO2 passkey credential bound to campus_id for O(1) RLS."""

    __tablename__ = "passkeys"
    __table_args__ = (
        Index("ix_identity_passkeys_campus_user", "campus_id", "user_id"),
        {"schema": "identity"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity.users.id", ondelete="CASCADE"),
        nullable=False,
    )
    credential_id: Mapped[bytes] = mapped_column(LargeBinary, unique=True, nullable=False)
    public_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    sign_count: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    aaguid: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    transports: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'")
    )
    device_label: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BoundDevice(Base):
    """Hardware-bound primary mobile device with 24h swap cooldown."""

    __tablename__ = "bound_devices"
    __table_args__ = (
        CheckConstraint(
            "platform IN ('ANDROID_STRONGBOX', 'IOS_SECURE_ENCLAVE', 'WEB_PASSKEY')",
            name="platform",
        ),
        Index("ix_identity_bound_devices_campus_user", "campus_id", "user_id"),
        {"schema": "identity"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity.users.id", ondelete="CASCADE"),
        nullable=False,
    )
    device_fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    hardware_pubkey_hash: Mapped[str] = mapped_column(Text, nullable=False)
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    is_primary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    bound_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class JitRoleGrant(Base):
    """Time-bounded JIT elevated privilege window indexed via GiST."""

    __tablename__ = "jit_role_grants"
    __table_args__ = (
        Index("ix_jit_role_grants_campus_id", "campus_id"),
        {"schema": "identity"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity.users.id", ondelete="CASCADE"),
        nullable=False,
    )
    scope_prefix: Mapped[str] = mapped_column(Text, nullable=False)
    permissions: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'")
    )
    valid_window: Mapped[Any] = mapped_column(TSTZRANGE, nullable=False)
    granted_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.users.id")
    )
    source_event_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    revoked_early: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
