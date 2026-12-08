"""Tests for browser/PWA WEB_QR attendance check-in fallback."""

from __future__ import annotations

import json
import threading
from datetime import UTC, date, datetime
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from ist_api.core.config import settings
from ist_api.core.db import build_async_engine, rls_transaction
from ist_api.core.security import issue_access_token
from ist_api.domains.identity.models import RoleTier
from ist_api.main import create_app


@pytest.mark.asyncio
async def test_web_qr_checkin_enforces_enrollment_hmac_replay_and_ws() -> None:
    """Verify WEB_QR checks enrollment, HMAC, replay, and WS broadcast."""
    engine = build_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    app = create_app()

    campus_id = uuid4()
    faculty_id = uuid4()
    enrolled_student_id = uuid4()
    outsider_student_id = uuid4()
    venue_id = uuid4()
    cohort_id = uuid4()
    batch_id = uuid4()
    course_id = uuid4()

    try:
        async with rls_transaction(campus_id=campus_id, session_factory=factory) as s:
            await s.execute(
                text(
                    """
                    INSERT INTO identity.campuses (id, code, name, partner_univ)
                    VALUES (:cid, :code, 'WebQR Campus', 'IST Autonomous')
                    """
                ),
                {"cid": campus_id, "code": f"WQR-{uuid4().hex[:4]}".upper()},
            )
            await s.execute(
                text(
                    """
                    INSERT INTO identity.users (
                        id, campus_id, institutional_id, email, full_name, date_of_birth, base_role
                    )
                    VALUES
                        (:fid, :cid, :finst, :fmail, 'Dr. WebQR', :dob, 'FACULTY'),
                        (:eid, :cid, :einst, :email, 'Enrolled Student', :dob, 'STUDENT'),
                        (:oid, :cid, :oinst, :omail, 'Outsider Student', :dob, 'STUDENT')
                    """
                ),
                {
                    "cid": campus_id,
                    "dob": date(2003, 5, 10),
                    "fid": faculty_id,
                    "finst": f"FAC-{uuid4().hex[:6]}",
                    "fmail": f"fac-{uuid4().hex[:6]}@ist.edu.in",
                    "eid": enrolled_student_id,
                    "einst": f"STU-{uuid4().hex[:6]}",
                    "email": f"stu-{uuid4().hex[:6]}@ist.edu.in",
                    "oid": outsider_student_id,
                    "oinst": f"OUT-{uuid4().hex[:6]}",
                    "omail": f"out-{uuid4().hex[:6]}@ist.edu.in",
                },
            )
            await s.execute(
                text(
                    """
                    INSERT INTO arena_events.venues (id, campus_id, code, name, capacity)
                    VALUES (:vid, :cid, 'LAB-WQR', 'WebQR Lab', 60)
                    """
                ),
                {"vid": venue_id, "cid": campus_id},
            )
            await s.execute(
                text(
                    """
                    INSERT INTO academics.cohorts (
                        id, campus_id, program_name, intake_year, semester, section_code
                    )
                    VALUES (:coh, :cid, 'BTech-CSE', 2026, 1, 'A')
                    """
                ),
                {"coh": cohort_id, "cid": campus_id},
            )
            await s.execute(
                text(
                    """
                    INSERT INTO academics.student_batches (id, campus_id, cohort_id, batch_code)
                    VALUES (:bid, :cid, :coh, 'ALL')
                    """
                ),
                {"bid": batch_id, "cid": campus_id, "coh": cohort_id},
            )
            await s.execute(
                text(
                    """
                    INSERT INTO academics.batch_memberships (campus_id, batch_id, student_id)
                    VALUES (:cid, :bid, :eid)
                    """
                ),
                {"cid": campus_id, "bid": batch_id, "eid": enrolled_student_id},
            )
            await s.execute(
                text(
                    """
                    INSERT INTO academics.courses (id, campus_id, course_code, title, credits)
                    VALUES (:coid, :cid, 'CS404', 'Web QR Systems', 4.0)
                    """
                ),
                {"coid": course_id, "cid": campus_id},
            )

        fac_jwt, _ = issue_access_token(
            user_id=faculty_id, campus_id=campus_id, role=RoleTier.FACULTY, is_minor=False
        )
        enr_jwt, _ = issue_access_token(
            user_id=enrolled_student_id, campus_id=campus_id, role=RoleTier.STUDENT, is_minor=False
        )
        out_jwt, _ = issue_access_token(
            user_id=outsider_student_id, campus_id=campus_id, role=RoleTier.STUDENT, is_minor=False
        )

        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://localhost",
            ) as client,
        ):
            sess_res = await client.post(
                "/api/v1/attendance/sessions",
                headers={"Authorization": f"Bearer {fac_jwt}"},
                json={
                    "course_id": str(course_id),
                    "batch_id": str(batch_id),
                    "venue_id": str(venue_id),
                },
            )
            assert sess_res.status_code == 200, sess_res.text
            sdata = sess_res.json()

            ws_received: list[dict[str, object]] = []
            ws_ready = threading.Event()

            def _ws_listener() -> None:
                ws_app = create_app()
                with (
                    TestClient(ws_app) as tc,
                    tc.websocket_connect(
                        f"/ws/v1/attendance/{sdata['session_id']}?ticket={sdata['ws_ticket']}"
                    ) as ws,
                ):
                    ws_ready.set()
                    for _ in range(5):
                        msg = json.loads(ws.receive_text())
                        if msg.get("type") == "CHECKIN_ACCEPTED":
                            ws_received.append(msg)
                            break

            ws_thread = threading.Thread(target=_ws_listener, daemon=True)
            ws_thread.start()
            assert ws_ready.wait(timeout=5.0)

            # 1. Unenrolled student blocked (403 NOT_ENROLLED_IN_BATCH)
            out_res = await client.post(
                "/api/v1/attendance/checkin",
                headers={"Authorization": f"Bearer {out_jwt}"},
                json={
                    "session_id": sdata["session_id"],
                    "qr_slot": sdata["initial_qr_slot"],
                    "qr_nonce": "webqr-out-1",
                    "qr_hmac": sdata["initial_qr_hmac"],
                    "idempotency_key": f"webqr-out-{uuid4().hex}",
                    "channel": "WEB_QR",
                    "client_captured_at": datetime.now(UTC).isoformat(),
                },
            )
            assert out_res.status_code == 403
            assert out_res.json()["code"] == "NOT_ENROLLED_IN_BATCH"

            # 2. Enrolled student checks in cleanly via WEB_QR
            idem = f"webqr-{uuid4().hex}"
            ok_res = await client.post(
                "/api/v1/attendance/checkin",
                headers={"Authorization": f"Bearer {enr_jwt}"},
                json={
                    "session_id": sdata["session_id"],
                    "qr_slot": sdata["initial_qr_slot"],
                    "qr_nonce": "webqr-ok-1",
                    "qr_hmac": sdata["initial_qr_hmac"],
                    "idempotency_key": idem,
                    "channel": "WEB_QR",
                    "client_captured_at": datetime.now(UTC).isoformat(),
                },
            )
            assert ok_res.status_code == 200, ok_res.text
            body = ok_res.json()
            assert body["recorded"] is True
            assert body["idempotent_replay"] is False
            assert body["channel"] == "WEB_QR"
            assert body["course_code"] == "CS404"

            ws_thread.join(timeout=5.0)
            assert len(ws_received) == 1
            assert ws_received[0]["channel"] == "WEB_QR"

            # 3. Same nonce replay rejected with 409 QR_NONCE_REPLAYED
            replay_res = await client.post(
                "/api/v1/attendance/checkin",
                headers={"Authorization": f"Bearer {enr_jwt}"},
                json={
                    "session_id": sdata["session_id"],
                    "qr_slot": sdata["initial_qr_slot"],
                    "qr_nonce": "webqr-ok-1",
                    "qr_hmac": sdata["initial_qr_hmac"],
                    "idempotency_key": f"webqr-replay-{uuid4().hex}",
                    "channel": "WEB_QR",
                    "client_captured_at": datetime.now(UTC).isoformat(),
                },
            )
            assert replay_res.status_code == 409
            assert replay_res.json()["code"] == "QR_NONCE_REPLAYED"
    finally:
        await engine.dispose()
