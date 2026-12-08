"""Pydantic 2.14.4 schemas for Attendance Sessions, Check-In, Simulator & Exemptions."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from ist_api.domains.attendance.models import MarkSource, MarkStatus


class CreateAttendanceSessionRequest(BaseModel):
    course_id: UUID
    batch_id: UUID
    venue_id: UUID
    timetable_slot_id: UUID | None = None
    qr_rotation_sec: int = Field(default=5, ge=3, le=30)
    grace_window_min: int = Field(default=10, ge=0, le=60)
    session_weight: Decimal = Field(default=Decimal("1.0"), gt=0, le=5)


class CreateAttendanceSessionResponse(BaseModel):
    session_id: UUID
    course_id: UUID
    batch_id: UUID
    venue_id: UUID
    qr_rotation_sec: int
    grace_window_min: int
    opened_at: datetime
    hmac_secret_b64: str
    initial_qr_slot: int
    initial_qr_hmac: str
    ws_ticket: str
    ws_url: str
    server_now_epoch_ms: int


class AttendanceSessionSummary(BaseModel):
    session_id: UUID
    course_id: UUID
    course_code: str
    course_title: str
    batch_id: UUID
    batch_code: str
    venue_id: UUID
    venue_code: str
    faculty_id: UUID
    qr_rotation_sec: int
    grace_window_min: int
    opened_at: datetime
    closed_at: datetime | None = None
    is_locked: bool
    accepted_count: int


class AttendanceSessionListResponse(BaseModel):
    server_now_epoch_ms: int
    sessions: list[AttendanceSessionSummary] = Field(default_factory=list)


class AttendanceCheckInRequest(BaseModel):
    session_id: UUID
    qr_slot: int = Field(ge=0)
    qr_nonce: str = Field(min_length=4, max_length=128)
    qr_hmac: str = Field(min_length=64, max_length=64)
    idempotency_key: str = Field(min_length=8, max_length=160)
    channel: Literal["MOBILE_TRIPLE_SIGNAL", "WEB_QR"] = "MOBILE_TRIPLE_SIGNAL"
    device_pubkey_pem: str | None = Field(default=None, min_length=32, max_length=4096)
    device_signature_b64: str | None = Field(default=None, min_length=16, max_length=1024)
    client_captured_at: datetime
    is_offline_sync: bool = False
    ble_beacon_id: str | None = Field(default=None, max_length=64)
    ble_rssi: int | None = Field(default=None, ge=-120, le=0)
    wifi_bssid: str | None = Field(default=None, max_length=32)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)


class AttendanceCheckInResponse(BaseModel):
    recorded: bool
    idempotent_replay: bool
    session_id: UUID
    student_id: UUID
    status: MarkStatus
    source: MarkSource
    channel: Literal["MOBILE_TRIPLE_SIGNAL", "WEB_QR"] = "MOBILE_TRIPLE_SIGNAL"
    course_code: str | None = None
    course_title: str | None = None
    marked_at: datetime


class ManualOverrideRequest(BaseModel):
    student_id: UUID
    status: MarkStatus = MarkStatus.PRESENT
    override_reason: str = Field(min_length=5, max_length=500)


class ManualOverrideResponse(BaseModel):
    record_id: UUID
    session_id: UUID
    student_id: UUID
    status: MarkStatus
    source: MarkSource
    override_reason: str


class CourseStandingItem(BaseModel):
    course_id: UUID
    course_code: str
    course_title: str
    threshold_pct: Decimal
    weighted_attended: Decimal
    weighted_total: Decimal
    attendance_pct: Decimal
    b_safe: int
    r_needed: int
    band_status: Literal["ELIGIBLE", "CONDONATION_BAND", "DETAINED_RISK"]


class AttendanceSimulatorResponse(BaseModel):
    student_id: UUID
    eval_mode: str
    condonation_band_min: Decimal
    aggregate_pct: Decimal
    courses: list[CourseStandingItem]


class ExemptionRequestCreate(BaseModel):
    exemption_type: Literal["EVENT_OD", "MEDICAL_LEAVE", "NISP_FOUNDER"]
    event_id: UUID | None = None
    window_start: datetime
    window_end: datetime
    s3_object_key: str | None = Field(default=None, max_length=512)
    trigger_ocr_async: bool = False


class ExemptionRequestResponse(BaseModel):
    exemption_id: UUID
    exemption_type: str
    status: str
    event_id: UUID | None = None
    s3_object_key: str | None = None
    created_at: datetime
