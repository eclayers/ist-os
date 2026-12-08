"""Attendance domain service: 5s rotating QR HMAC, Triple-Signal check-in, overrides, exemptions."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.config import settings
from ist_api.core.errors import AppProblemError
from ist_api.core.security import AuthPrincipal, verify_ecdsa_device_signature
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.attendance.models import (
    AttendanceSession,
    MarkSource,
    MarkStatus,
)
from ist_api.domains.attendance.schemas import (
    AttendanceCheckInRequest,
    AttendanceCheckInResponse,
    AttendanceSessionListResponse,
    AttendanceSessionSummary,
    AttendanceSimulatorResponse,
    CourseStandingItem,
    CreateAttendanceSessionRequest,
    CreateAttendanceSessionResponse,
    ExemptionRequestCreate,
    ExemptionRequestResponse,
    ManualOverrideRequest,
    ManualOverrideResponse,
)
from ist_api.domains.audit.models import AuditEvent
from ist_api.domains.identity.models import Campus, RoleTier
from ist_api.domains.ops.models import TemporalOutbox


def compute_qr_hmac(hmac_secret: bytes, session_id: UUID, slot: int) -> str:
    """Compute deterministic HMAC-SHA256 for a projected 5-second classroom QR slot."""
    msg = f"{session_id}:{slot}".encode("ascii")
    return hmac.new(hmac_secret, msg, hashlib.sha256).hexdigest()


async def open_attendance_session(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    req: CreateAttendanceSessionRequest,
    valkey: ValkeyClient,
) -> CreateAttendanceSessionResponse:
    """Open live faculty attendance session after ABAC slot-owner verification."""
    if req.timetable_slot_id is not None:
        slot_row = (
            await session.execute(
                text(
                    """
                    SELECT faculty_id
                    FROM academics.timetable_slots
                    WHERE id = :slot_id
                    """
                ),
                {"slot_id": req.timetable_slot_id},
            )
        ).first()
        if slot_row is None:
            raise AppProblemError(
                status=404,
                code="TIMETABLE_SLOT_NOT_FOUND",
                title="Timetable Slot Not Found",
                detail="Specified timetable slot does not exist in campus tenant.",
            )
        if slot_row[0] != principal.user_id and principal.role != RoleTier.HOD_DEAN:
            raise AppProblemError(
                status=403,
                code="ABAC_SLOT_OWNER_REQUIRED",
                title="Slot Ownership Required",
                detail="Only the assigned faculty owner may open attendance for this slot.",
            )

    hmac_secret = secrets.token_bytes(32)
    att_session = AttendanceSession(
        campus_id=principal.campus_id,
        timetable_slot_id=req.timetable_slot_id,
        course_id=req.course_id,
        batch_id=req.batch_id,
        faculty_id=principal.user_id,
        venue_id=req.venue_id,
        hmac_secret_enc=hmac_secret,
        qr_rotation_sec=req.qr_rotation_sec,
        grace_window_min=req.grace_window_min,
        session_weight=req.session_weight,
    )
    session.add(att_session)
    await session.flush()

    now_slot = int(time.time()) // req.qr_rotation_sec
    initial_hmac = compute_qr_hmac(hmac_secret, att_session.id, now_slot)

    ws_ticket = secrets.token_urlsafe(24)
    await valkey.store_ws_ticket(
        ws_ticket,
        json.dumps(
            {
                "user_id": str(principal.user_id),
                "campus_id": str(principal.campus_id),
                "role": principal.role.value,
                "session_id": str(att_session.id),
            }
        ),
        ttl_seconds=30,
    )
    await session.commit()

    return CreateAttendanceSessionResponse(
        session_id=att_session.id,
        course_id=att_session.course_id,
        batch_id=att_session.batch_id,
        venue_id=att_session.venue_id,
        qr_rotation_sec=att_session.qr_rotation_sec,
        grace_window_min=att_session.grace_window_min,
        opened_at=att_session.opened_at,
        hmac_secret_b64=base64.b64encode(hmac_secret).decode("ascii"),
        initial_qr_slot=now_slot,
        initial_qr_hmac=initial_hmac,
        ws_ticket=ws_ticket,
        ws_url=f"/ws/v1/attendance/{att_session.id}?ticket={ws_ticket}",
        server_now_epoch_ms=int(time.time() * 1000),
    )


async def _record_telemetry_and_commit(
    session: AsyncSession,
    *,
    campus_id: UUID,
    session_id: UUID,
    student_id: UUID,
    device_pubkey_hash: str,
    qr_nonce: str,
    ble_beacon_id: str | None,
    ble_rssi: int | None,
    wifi_bssid: str | None,
    client_captured_at: datetime,
    verdict: str,
) -> None:
    await session.execute(
        text(
            """
            INSERT INTO attendance.scan_telemetry (
                campus_id, session_id, student_id, device_pubkey_hash,
                qr_nonce, ble_beacon_id, ble_rssi, wifi_bssid,
                client_captured_at, verdict
            )
            VALUES (
                :cid, :sid, :uid, :pk_hash,
                :nonce, :ble_id, :ble_rssi, CAST(:wifi_bssid AS macaddr),
                :captured_at, :verdict
            )
            """
        ),
        {
            "cid": campus_id,
            "sid": session_id,
            "uid": student_id,
            "pk_hash": device_pubkey_hash,
            "nonce": qr_nonce,
            "ble_id": ble_beacon_id,
            "ble_rssi": ble_rssi,
            "wifi_bssid": wifi_bssid,
            "captured_at": client_captured_at,
            "verdict": verdict,
        },
    )


async def triple_signal_checkin(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    req: AttendanceCheckInRequest,
    valkey: ValkeyClient,
) -> AttendanceCheckInResponse:
    """Execute strict 5-stage Triple-Signal (or WEB_QR fallback) check-in with nonce lock."""
    now_epoch = time.time()
    now_dt = datetime.fromtimestamp(now_epoch, tz=UTC)
    is_web_qr = req.channel == "WEB_QR"

    if is_web_qr:
        if settings.environment == "production" and not settings.allow_web_qr_checkin:
            raise AppProblemError(
                status=403,
                code="WEB_QR_DISABLED",
                title="Web QR Check-In Disabled",
                detail="Browser Web QR check-in is disabled in this environment.",
            )
        if req.is_offline_sync:
            raise AppProblemError(
                status=400,
                code="WEB_QR_OFFLINE_UNSUPPORTED",
                title="Offline Web QR Unsupported",
                detail="Live browser Web QR check-in cannot be submitted as offline sync.",
            )
    elif not req.device_pubkey_pem or not req.device_signature_b64:
        raise AppProblemError(
            status=422,
            code="DEVICE_ATTESTATION_REQUIRED",
            title="Hardware Device Attestation Required",
            detail="device_pubkey_pem and device_signature_b64 are required for mobile check-in.",
        )

    # Stage 1: Sliding-Window Rate Limit (Valkey): > 5 attempts per device/student per 10s
    within_cap = await valkey.check_sliding_window_rate_limit(
        "attendance_checkin",
        f"{req.session_id}:{principal.user_id}",
        now_ms=int(now_epoch * 1000),
        window_ms=10_000,
        max_requests=5,
        member_id=f"{req.idempotency_key}:{secrets.token_hex(4)}",
    )
    if not within_cap:
        raise AppProblemError(
            status=429,
            code="RATE_LIMITED",
            title="Scan Rate Limit Exceeded",
            detail="Exceeded 5 scan attempts per 10 seconds.",
        )

    # Fetch session + course + venue + enrollment + active bound device in 1 SQL round-trip
    att_row = (
        await session.execute(
            text(
                """
                SELECT s.id, s.hmac_secret_enc, s.qr_rotation_sec, s.grace_window_min,
                       s.opened_at, s.closed_at, s.is_locked, v.ble_beacon_mac::text,
                       c.course_code, c.title AS course_title,
                       EXISTS (
                           SELECT 1 FROM academics.batch_memberships bm
                           WHERE bm.batch_id = s.batch_id AND bm.student_id = :uid
                       ) AS is_enrolled,
                       bd.id AS device_id,
                       bd.hardware_pubkey_hash AS device_pubkey_hash,
                       bd.cooldown_until AS device_cooldown_until
                FROM attendance.sessions s
                JOIN academics.courses c ON c.id = s.course_id
                JOIN arena_events.venues v ON v.id = s.venue_id
                LEFT JOIN identity.bound_devices bd
                    ON bd.user_id = :uid AND bd.is_primary = true AND bd.revoked_at IS NULL
                WHERE s.id = :sid
                LIMIT 1
                """
            ),
            {"sid": req.session_id, "uid": principal.user_id},
        )
    ).mappings().first()
    if att_row is None:
        raise AppProblemError(
            status=404,
            code="SESSION_NOT_FOUND",
            title="Attendance Session Not Found",
            detail="Attendance session does not exist in your campus tenant.",
        )

    if bool(att_row["is_locked"]) and not req.is_offline_sync:
        raise AppProblemError(
            status=409,
            code="SESSION_LOCKED",
            title="Attendance Session Locked",
            detail="This attendance session is closed and locked.",
        )

    if is_web_qr and not bool(att_row["is_enrolled"]):
        raise AppProblemError(
            status=403,
            code="NOT_ENROLLED_IN_BATCH",
            title="Batch Enrollment Required",
            detail="You are not enrolled in this attendance session's batch.",
        )

    if not is_web_qr and att_row["device_id"] is None:
        raise AppProblemError(
            status=403,
            code="DEVICE_NOT_BOUND",
            title="Primary Device Not Bound",
            detail="A hardware-bound primary device is required for this operation.",
        )

    course_code = str(att_row["course_code"])
    course_title = str(att_row["course_title"])
    device_pubkey_hash = (
        str(att_row["device_pubkey_hash"])
        if att_row["device_pubkey_hash"] is not None
        else f"web_qr:{principal.user_id}"
    )
    device_cooldown_until: datetime | None = att_row["device_cooldown_until"]
    hmac_secret = bytes(att_row["hmac_secret_enc"])
    rot_sec = int(att_row["qr_rotation_sec"])
    grace_min = int(att_row["grace_window_min"])
    opened_at: datetime = att_row["opened_at"]
    closed_at: datetime | None = att_row["closed_at"]

    # Stage 2: Cryptographic QR Slot HMAC & Per-Student Replay Nonce Check
    expected_hmac = compute_qr_hmac(hmac_secret, req.session_id, req.qr_slot)
    hmac_ok = hmac.compare_digest(expected_hmac, req.qr_hmac.lower())

    if req.is_offline_sync:
        window_end = (closed_at or now_dt) + timedelta(minutes=grace_min)
        captured_slot = int(req.client_captured_at.timestamp()) // rot_sec
        in_session_window = (
            opened_at - timedelta(seconds=rot_sec) <= req.client_captured_at <= window_end
        )
        slot_ok = abs(captured_slot - req.qr_slot) <= 2 and in_session_window
        if not (hmac_ok and slot_ok):
            await _record_telemetry_and_commit(
                session,
                campus_id=principal.campus_id,
                session_id=req.session_id,
                student_id=principal.user_id,
                device_pubkey_hash=device_pubkey_hash,
                qr_nonce=req.qr_nonce,
                ble_beacon_id=req.ble_beacon_id,
                ble_rssi=req.ble_rssi,
                wifi_bssid=req.wifi_bssid,
                client_captured_at=req.client_captured_at,
                verdict="REJECT_EXPIRED_QR",
            )
            await session.commit()
            raise AppProblemError(
                status=400,
                code="QR_EXPIRED_OR_INVALID",
                title="Offline QR Slot Invalid",
                detail="Offline captured QR slot/HMAC falls outside the valid session window.",
            )
    else:
        current_slot = int(now_epoch) // rot_sec
        slot_ok = abs(current_slot - req.qr_slot) <= 2  # 12s network jitter tolerance
        if not (hmac_ok and slot_ok):
            await _record_telemetry_and_commit(
                session,
                campus_id=principal.campus_id,
                session_id=req.session_id,
                student_id=principal.user_id,
                device_pubkey_hash=device_pubkey_hash,
                qr_nonce=req.qr_nonce,
                ble_beacon_id=req.ble_beacon_id,
                ble_rssi=req.ble_rssi,
                wifi_bssid=req.wifi_bssid,
                client_captured_at=req.client_captured_at,
                verdict="REJECT_EXPIRED_QR",
            )
            await session.commit()
            raise AppProblemError(
                status=400,
                code="QR_EXPIRED_OR_INVALID",
                title="QR Expired or Invalid",
                detail="Rotating 5-second QR token is expired or failed HMAC verification.",
            )

        # Critical Fix #1: Scope SET NX replay guard PER STUDENT so 300 students share classroom QR
        nonce_key = valkey.qr_nonce_key(
            str(req.session_id),
            req.qr_nonce,
            student_id=str(principal.user_id),
        )
        acquired = await valkey.acquire_qr_nonce(nonce_key, req.idempotency_key, ttl_ms=12_000)
        if not acquired:
            await _record_telemetry_and_commit(
                session,
                campus_id=principal.campus_id,
                session_id=req.session_id,
                student_id=principal.user_id,
                device_pubkey_hash=device_pubkey_hash,
                qr_nonce=req.qr_nonce,
                ble_beacon_id=req.ble_beacon_id,
                ble_rssi=req.ble_rssi,
                wifi_bssid=req.wifi_bssid,
                client_captured_at=req.client_captured_at,
                verdict="REJECT_REPLAY",
            )
            await session.commit()
            raise AppProblemError(
                status=409,
                code="QR_NONCE_REPLAYED",
                title="QR Nonce Replayed",
                detail="This QR nonce was already redeemed for your student account.",
            )

    # Stage 3: Hardware Cooldown, ECDSA Signature & Proximity Check
    if device_cooldown_until is not None and device_cooldown_until > now_dt:
        await _record_telemetry_and_commit(
            session,
            campus_id=principal.campus_id,
            session_id=req.session_id,
            student_id=principal.user_id,
            device_pubkey_hash=device_pubkey_hash,
            qr_nonce=req.qr_nonce,
            ble_beacon_id=req.ble_beacon_id,
            ble_rssi=req.ble_rssi,
            wifi_bssid=req.wifi_bssid,
            client_captured_at=req.client_captured_at,
            verdict="REJECT_COOLDOWN",
        )
        await session.commit()
        raise AppProblemError(
            status=403,
            code="DEVICE_COOLDOWN_ACTIVE",
            title="Device Swap Cooldown Active",
            detail="Primary device swap cooldown is active; request faculty manual override.",
            meta={"cooldown_until": device_cooldown_until.isoformat()},
        )

    if is_web_qr:
        ble_ok = False
        telemetry_ble_id: str | None = req.ble_beacon_id or "WEB_QR"
    else:
        assert req.device_pubkey_pem is not None and req.device_signature_b64 is not None
        canonical_sig_payload = (
            f"{req.session_id}:{req.qr_slot}:{req.qr_nonce}:{req.idempotency_key}".encode()
        )
        if not verify_ecdsa_device_signature(
            public_key_pem=req.device_pubkey_pem,
            expected_pubkey_hash=device_pubkey_hash,
            payload=canonical_sig_payload,
            signature_b64=req.device_signature_b64,
        ):
            raise AppProblemError(
                status=403,
                code="DEVICE_SIGNATURE_INVALID",
                title="Hardware Device Attestation Failed",
                detail="Device ECDSA signature did not match bound primary hardware key.",
            )

        ble_ok = req.ble_rssi is not None and req.ble_rssi >= -82
        wifi_ok = req.wifi_bssid is not None and len(req.wifi_bssid) >= 12
        geo_ok = False
        if not (ble_ok or wifi_ok) and req.latitude is not None and req.longitude is not None:
            nearby = await valkey.search_geo_radius(
                str(principal.campus_id), req.longitude, req.latitude, 250.0
            )
            geo_ok = len(nearby) > 0

        if not (ble_ok or wifi_ok or geo_ok):
            await _record_telemetry_and_commit(
                session,
                campus_id=principal.campus_id,
                session_id=req.session_id,
                student_id=principal.user_id,
                device_pubkey_hash=device_pubkey_hash,
                qr_nonce=req.qr_nonce,
                ble_beacon_id=req.ble_beacon_id,
                ble_rssi=req.ble_rssi,
                wifi_bssid=req.wifi_bssid,
                client_captured_at=req.client_captured_at,
                verdict="REJECT_PROXIMITY",
            )
            await session.commit()
            raise AppProblemError(
                status=403,
                code="PROXIMITY_FAILED",
                title="Classroom Proximity Check Failed",
                detail=(
                    "BLE RSSI (>= -82 dBm), Wi-Fi BSSID, or campus geofence verification failed."
                ),
            )
        telemetry_ble_id = req.ble_beacon_id

    # Stage 4: Single Atomic DB Transaction (records + scan_telemetry in 1 CTE round-trip)
    is_late = req.client_captured_at > (opened_at + timedelta(minutes=grace_min))
    mark_status = MarkStatus.LATE if is_late else MarkStatus.PRESENT
    if req.is_offline_sync:
        mark_source = MarkSource.OFFLINE_SYNC
    elif is_web_qr:
        mark_source = MarkSource.QR_WIFI
    elif ble_ok:
        mark_source = MarkSource.QR_BLE
    else:
        mark_source = MarkSource.QR_WIFI

    cte_row = (
        await session.execute(
            text(
                """
                WITH ins AS (
                    INSERT INTO attendance.records (
                        campus_id, session_id, student_id, status, source, idempotency_key
                    )
                    VALUES (
                        :cid, :sid, :uid, CAST(:status AS attendance.mark_status),
                        CAST(:source AS attendance.mark_source), :idem
                    )
                    ON CONFLICT DO NOTHING
                    RETURNING id, status::text AS status, source::text AS source, marked_at
                ),
                tel AS (
                    INSERT INTO attendance.scan_telemetry (
                        campus_id, session_id, student_id, device_pubkey_hash,
                        qr_nonce, ble_beacon_id, ble_rssi, wifi_bssid,
                        client_captured_at, verdict
                    )
                    VALUES (
                        :cid, :sid, :uid, :pk_hash,
                        :nonce, :ble_id, :ble_rssi, CAST(:wifi_bssid AS macaddr),
                        :captured_at, 'ACCEPTED'
                    )
                )
                SELECT true AS inserted, status, source, marked_at FROM ins
                UNION ALL
                SELECT false AS inserted, r.status::text, r.source::text, r.marked_at
                FROM attendance.records r
                WHERE r.session_id = :sid AND r.student_id = :uid
                  AND NOT EXISTS (SELECT 1 FROM ins)
                LIMIT 1
                """
            ),
            {
                "cid": principal.campus_id,
                "sid": req.session_id,
                "uid": principal.user_id,
                "status": mark_status.value,
                "source": mark_source.value,
                "idem": req.idempotency_key,
                "pk_hash": device_pubkey_hash,
                "nonce": req.qr_nonce,
                "ble_id": telemetry_ble_id,
                "ble_rssi": req.ble_rssi,
                "wifi_bssid": req.wifi_bssid,
                "captured_at": req.client_captured_at,
            },
        )
    ).first()

    if cte_row is not None:
        idempotent_replay = not bool(cte_row[0])
        mark_status = MarkStatus(str(cte_row[1]))
        mark_source = MarkSource(str(cte_row[2]))
        marked_at = cte_row[3]
    else:
        idempotent_replay = False
        marked_at = now_dt

    if is_web_qr and not idempotent_replay:
        session.add(
            AuditEvent(
                campus_id=principal.campus_id,
                actor_user_id=principal.user_id,
                action_code="ATTENDANCE_WEB_QR_CHECKIN",
                target_table="attendance.records",
                target_id=req.session_id,
                after_state={
                    "session_id": str(req.session_id),
                    "course_code": course_code,
                    "channel": req.channel,
                    "status": mark_status.value,
                    "source": mark_source.value,
                },
            )
        )

    await session.commit()

    # Stage 5: Post-Commit Real-Time Broadcast (strictly after COMMIT succeeds)
    if not idempotent_replay:
        await valkey.publish_attendance_event(
            str(req.session_id),
            json.dumps(
                {
                    "type": "CHECKIN_ACCEPTED",
                    "session_id": str(req.session_id),
                    "status": mark_status.value,
                    "source": mark_source.value,
                    "channel": req.channel,
                    "marked_at": marked_at.isoformat(),
                }
            ),
        )

    return AttendanceCheckInResponse(
        recorded=True,
        idempotent_replay=idempotent_replay,
        session_id=req.session_id,
        student_id=principal.user_id,
        status=mark_status,
        source=mark_source,
        channel=req.channel,
        course_code=course_code,
        course_title=course_title,
        marked_at=marked_at,
    )


async def manual_override_attendance(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    session_id: UUID,
    req: ManualOverrideRequest,
) -> ManualOverrideResponse:
    """2-tap dead-battery faculty override; bypasses device cooldown and appends audit log."""
    sess_row = (
        await session.execute(
            select(AttendanceSession).where(AttendanceSession.id == session_id)
        )
    ).scalar_one_or_none()
    if sess_row is None:
        raise AppProblemError(
            status=404,
            code="SESSION_NOT_FOUND",
            title="Attendance Session Not Found",
            detail="Target attendance session does not exist in campus tenant.",
        )

    idem_key = f"manual:{session_id}:{req.student_id}"
    rec_row = (
        await session.execute(
            text(
                """
                INSERT INTO attendance.records (
                    campus_id, session_id, student_id, status,
                    source, idempotency_key, override_reason
                )
                VALUES (
                    :cid, :sid, :stu, CAST(:status AS attendance.mark_status),
                    CAST('FACULTY_MANUAL' AS attendance.mark_source), :idem, :reason
                )
                ON CONFLICT (session_id, student_id)
                DO UPDATE SET
                    status = EXCLUDED.status,
                    source = EXCLUDED.source,
                    override_reason = EXCLUDED.override_reason,
                    marked_at = now()
                RETURNING id
                """
            ),
            {
                "cid": principal.campus_id,
                "sid": session_id,
                "stu": req.student_id,
                "status": req.status.value,
                "idem": idem_key,
                "reason": req.override_reason,
            },
        )
    ).first()
    assert rec_row is not None
    record_id = rec_row[0]

    session.add(
        AuditEvent(
            campus_id=principal.campus_id,
            actor_user_id=principal.user_id,
            action_code="ATTENDANCE_MANUAL_OVERRIDE",
            target_table="attendance.records",
            target_id=record_id,
            after_state={
                "session_id": str(session_id),
                "student_id": str(req.student_id),
                "status": req.status.value,
                "override_reason": req.override_reason,
            },
        )
    )
    await session.flush()

    return ManualOverrideResponse(
        record_id=record_id,
        session_id=session_id,
        student_id=req.student_id,
        status=req.status,
        source=MarkSource.FACULTY_MANUAL,
        override_reason=req.override_reason,
    )


async def get_safe_bunk_simulator(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
) -> AttendanceSimulatorResponse:
    """Query security_barrier view attendance.student_course_standing (never raw MV)."""
    campus = (
        await session.execute(select(Campus).where(Campus.id == principal.campus_id))
    ).scalar_one()

    rows = (
        await session.execute(
            text(
                """
                SELECT scs.course_id, c.course_code, c.title AS course_title,
                       scs.threshold_pct, scs.weighted_attended, scs.weighted_total,
                       scs.attendance_pct, scs.b_safe, scs.r_needed
                FROM attendance.student_course_standing scs
                JOIN academics.courses c ON c.id = scs.course_id
                WHERE scs.student_id = :uid
                ORDER BY c.course_code
                """
            ),
            {"uid": principal.user_id},
        )
    ).mappings().all()

    items: list[CourseStandingItem] = []
    total_att = Decimal("0.00")
    total_cls = Decimal("0.00")

    for r in rows:
        pct = Decimal(str(r["attendance_pct"]))
        thresh = Decimal(str(r["threshold_pct"]))
        if pct >= thresh:
            band: Any = "ELIGIBLE"
        elif pct >= campus.condonation_band_min:
            band = "CONDONATION_BAND"
        else:
            band = "DETAINED_RISK"
        total_att += Decimal(str(r["weighted_attended"]))
        total_cls += Decimal(str(r["weighted_total"]))
        items.append(
            CourseStandingItem(
                course_id=r["course_id"],
                course_code=str(r["course_code"]),
                course_title=str(r["course_title"]),
                threshold_pct=thresh,
                weighted_attended=Decimal(str(r["weighted_attended"])),
                weighted_total=Decimal(str(r["weighted_total"])),
                attendance_pct=pct,
                b_safe=int(r["b_safe"]),
                r_needed=int(r["r_needed"]),
                band_status=band,
            )
        )

    agg_pct = (
        ((total_att / total_cls) * Decimal("100.00")).quantize(Decimal("0.01"))
        if total_cls > 0
        else Decimal("100.00")
    )
    return AttendanceSimulatorResponse(
        student_id=principal.user_id,
        eval_mode=campus.attendance_eval_mode,
        condonation_band_min=campus.condonation_band_min,
        aggregate_pct=agg_pct,
        courses=items,
    )


async def submit_exemption_request(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    req: ExemptionRequestCreate,
) -> ExemptionRequestResponse:
    """Submit EVENT_OD (auto-verified via event_passes), MEDICAL_LEAVE (S3), or NISP_FOUNDER."""
    if req.window_end <= req.window_start:
        raise AppProblemError(
            status=400,
            code="INVALID_EXEMPTION_WINDOW",
            title="Invalid Exemption Window",
            detail="window_end must be strictly after window_start.",
        )

    status = "PENDING"
    if req.exemption_type == "EVENT_OD":
        if req.event_id is None:
            raise AppProblemError(
                status=400,
                code="EVENT_ID_REQUIRED",
                title="Event ID Required",
                detail="EVENT_OD exemption requires event_id.",
            )
        pass_row = (
            await session.execute(
                text(
                    """
                    SELECT id
                    FROM arena_events.event_passes
                    WHERE event_id = :eid
                      AND user_id = :uid
                      AND checked_in_at IS NOT NULL
                    LIMIT 1
                    """
                ),
                {"eid": req.event_id, "uid": principal.user_id},
            )
        ).first()
        if pass_row is None:
            raise AppProblemError(
                status=400,
                code="EVENT_CHECKIN_REQUIRED",
                title="Event Check-In Not Verified",
                detail="Student must have a checked-in event pass before claiming EVENT_OD.",
            )
        status = "APPROVED"
    elif req.exemption_type == "MEDICAL_LEAVE":
        if not req.s3_object_key:
            raise AppProblemError(
                status=400,
                code="S3_OBJECT_KEY_REQUIRED",
                title="Medical Certificate Required",
                detail="Upload medical certificate via /api/v1/storage/presign-upload first.",
            )
    elif req.exemption_type == "NISP_FOUNDER":
        campus = (
            await session.execute(select(Campus).where(Campus.id == principal.campus_id))
        ).scalar_one()
        if not campus.nisp_founder_relief:
            raise AppProblemError(
                status=403,
                code="NISP_RELIEF_DISABLED",
                title="NISP Founder Relief Disabled",
                detail="Campus ordinance does not enable NISP Founder relief.",
            )

    inserted = (
        await session.execute(
            text(
                """
                INSERT INTO attendance.exemption_requests (
                    campus_id, student_id, exemption_type, event_id,
                    affected_window, s3_object_key, status
                )
                VALUES (
                    :cid, :uid, :etype, :eid,
                    tstzrange(:wstart, :wend, '[)'), :s3key, :status
                )
                RETURNING id, created_at
                """
            ),
            {
                "cid": principal.campus_id,
                "uid": principal.user_id,
                "etype": req.exemption_type,
                "eid": req.event_id,
                "wstart": req.window_start,
                "wend": req.window_end,
                "s3key": req.s3_object_key,
                "status": status,
            },
        )
    ).first()
    assert inserted is not None
    exemption_id = inserted[0]
    if req.exemption_type == "MEDICAL_LEAVE" and req.s3_object_key and req.trigger_ocr_async:
        session.add(
            TemporalOutbox(
                campus_id=principal.campus_id,
                workflow_type="ExemptionOcrWorkflow",
                workflow_id=f"exemption-ocr-{exemption_id}",
                task_queue=settings.temporal_ai_task_queue,
                payload={
                    "exemption_id": str(exemption_id),
                    "campus_id": str(principal.campus_id),
                },
            )
        )
        await session.flush()

    return ExemptionRequestResponse(
        exemption_id=exemption_id,
        exemption_type=req.exemption_type,
        status=status,
        event_id=req.event_id,
        s3_object_key=req.s3_object_key,
        created_at=inserted[1],
    )


async def list_attendance_sessions(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
) -> AttendanceSessionListResponse:
    """List recent/active attendance sessions under RLS without exposing hmac_secret."""
    query = """
        SELECT s.id AS session_id, s.course_id, c.course_code, c.title AS course_title,
               s.batch_id, sb.batch_code, s.venue_id, v.code AS venue_code,
               s.faculty_id, s.qr_rotation_sec, s.grace_window_min,
               s.opened_at, s.closed_at, s.is_locked,
               (
                   SELECT count(*)::int FROM attendance.records r
                   WHERE r.session_id = s.id AND r.status IN ('PRESENT', 'LATE')
               ) AS accepted_count
        FROM attendance.sessions s
        JOIN academics.courses c ON c.id = s.course_id
        JOIN academics.student_batches sb ON sb.id = s.batch_id
        JOIN arena_events.venues v ON v.id = s.venue_id
        WHERE 1=1
    """
    params: dict[str, object] = {}
    if principal.role == RoleTier.FACULTY:
        query += " AND s.faculty_id = :uid"
        params["uid"] = principal.user_id
    elif principal.role in (RoleTier.STUDENT, RoleTier.CR_LEAD):
        query += """
            AND EXISTS (
                SELECT 1 FROM academics.batch_memberships bm
                WHERE bm.batch_id = s.batch_id AND bm.student_id = :uid
            )
        """
        params["uid"] = principal.user_id

    query += " ORDER BY s.opened_at DESC LIMIT 30"
    rows = (await session.execute(text(query), params)).mappings().all()

    return AttendanceSessionListResponse(
        server_now_epoch_ms=int(time.time() * 1000),
        sessions=[
            AttendanceSessionSummary(
                session_id=r["session_id"],
                course_id=r["course_id"],
                course_code=str(r["course_code"]),
                course_title=str(r["course_title"]),
                batch_id=r["batch_id"],
                batch_code=str(r["batch_code"]),
                venue_id=r["venue_id"],
                venue_code=str(r["venue_code"]),
                faculty_id=r["faculty_id"],
                qr_rotation_sec=int(r["qr_rotation_sec"]),
                grace_window_min=int(r["grace_window_min"]),
                opened_at=r["opened_at"],
                closed_at=r["closed_at"],
                is_locked=bool(r["is_locked"]),
                accepted_count=int(r["accepted_count"]),
            )
            for r in rows
        ],
    )


async def get_attendance_projector_payload(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    session_id: UUID,
    valkey: ValkeyClient,
) -> CreateAttendanceSessionResponse:
    """Return 5s QR secret & fresh WS ticket strictly to the owning faculty or HOD/Dean."""
    att_session = (
        await session.execute(
            select(AttendanceSession).where(AttendanceSession.id == session_id)
        )
    ).scalar_one_or_none()
    if att_session is None:
        raise AppProblemError(
            status=404,
            code="SESSION_NOT_FOUND",
            title="Attendance Session Not Found",
            detail="Attendance session does not exist in your campus tenant.",
        )
    if att_session.faculty_id != principal.user_id and principal.role != RoleTier.HOD_DEAN:
        raise AppProblemError(
            status=403,
            code="ABAC_SLOT_OWNER_REQUIRED",
            title="Slot Ownership Required",
            detail="Only the owning faculty member or HOD/Dean may project session QR tokens.",
        )

    now_epoch = time.time()
    now_slot = int(now_epoch) // int(att_session.qr_rotation_sec)
    hmac_secret = bytes(att_session.hmac_secret_enc)
    initial_hmac = compute_qr_hmac(hmac_secret, att_session.id, now_slot)

    ws_ticket = secrets.token_urlsafe(24)
    await valkey.store_ws_ticket(
        ws_ticket,
        json.dumps(
            {
                "user_id": str(principal.user_id),
                "campus_id": str(principal.campus_id),
                "role": principal.role.value,
                "session_id": str(att_session.id),
            }
        ),
        ttl_seconds=30,
    )

    return CreateAttendanceSessionResponse(
        session_id=att_session.id,
        course_id=att_session.course_id,
        batch_id=att_session.batch_id,
        venue_id=att_session.venue_id,
        qr_rotation_sec=int(att_session.qr_rotation_sec),
        grace_window_min=int(att_session.grace_window_min),
        opened_at=att_session.opened_at,
        hmac_secret_b64=base64.b64encode(hmac_secret).decode("ascii"),
        initial_qr_slot=now_slot,
        initial_qr_hmac=initial_hmac,
        ws_ticket=ws_ticket,
        ws_url=f"/ws/v1/attendance/{att_session.id}?ticket={ws_ticket}",
        server_now_epoch_ms=int(now_epoch * 1000),
    )
