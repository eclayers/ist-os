"""Idempotent E2E fixture seeder for Phase 3 Playwright acceptance gates."""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from ist_api.core.config import settings
from ist_api.core.db import build_async_engine, rls_transaction
from ist_api.db.seed import seed_dev_data

CAMPUS_ID = UUID("019b0000-0000-7000-8000-000000000001")  # PNE-DYPU
VENUE_ID = UUID("019b0000-0004-7000-8000-000000000001")  # AUDI-A
BATCH_ID = UUID("019b0000-0006-7000-8000-000000000001")  # ALL
COURSE_ID = UUID("019b0000-0007-7000-8000-000000000001")  # CS101


async def main_async() -> None:
    await seed_dev_data()

    run_tag = uuid4().hex[:8]
    faculty_id = uuid4()
    faculty_g6_id = uuid4()
    venue_g6_id = uuid4()
    student_id = uuid4()
    student_g1_id = uuid4()
    student_g2_id = uuid4()
    student_g3_id = uuid4()
    student_g5_id = uuid4()
    ops_id = uuid4()
    minor_id = uuid4()
    broadcast_id = uuid4()

    faculty_email = f"e2e.fac.{run_tag}@ist.edu.in"
    faculty_g6_email = f"e2e.fac6.{run_tag}@ist.edu.in"
    student_email = f"e2e.stu.{run_tag}@ist.edu.in"
    student_g1_email = f"e2e.stu1.{run_tag}@ist.edu.in"
    student_g2_email = f"e2e.stu2.{run_tag}@ist.edu.in"
    student_g3_email = f"e2e.stu3.{run_tag}@ist.edu.in"
    student_g5_email = f"e2e.stu5.{run_tag}@ist.edu.in"
    ops_email = f"e2e.ops.{run_tag}@ist.edu.in"
    minor_email = f"e2e.min.{run_tag}@ist.edu.in"

    priv = ec.generate_private_key(ec.SECP256R1())
    priv_pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    pub_pem = priv.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    pub_der = priv.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    pub_hash = hashlib.sha256(pub_der).hexdigest()

    app_engine = build_async_engine(settings.database_url)
    app_factory = async_sessionmaker(app_engine, expire_on_commit=False)

    try:
        async with rls_transaction(
            campus_id=CAMPUS_ID, session_factory=app_factory
        ) as s:
            await s.execute(
                text(
                    """
                    INSERT INTO identity.users (
                        id, campus_id, institutional_id, email, full_name, date_of_birth,
                        is_minor, has_lawful_guardian, behavioral_profiling_enabled, base_role
                    )
                    VALUES
                        (:fac_id, :cid, :fac_inst, :fac_email, 'E2E Faculty',
                         :adult_dob, false, false, true, 'FACULTY'),
                        (:fac6_id, :cid, :fac6_inst, :fac6_email, 'E2E Faculty G6',
                         :adult_dob, false, false, true, 'FACULTY'),
                        (:stu_id, :cid, :stu_inst, :stu_email, 'E2E Student',
                         :adult_dob, false, false, true, 'STUDENT'),
                        (:stu1_id, :cid, :stu1_inst, :stu1_email, 'E2E Student G1',
                         :adult_dob, false, false, true, 'STUDENT'),
                        (:stu2_id, :cid, :stu2_inst, :stu2_email, 'E2E Student G2',
                         :adult_dob, false, false, true, 'STUDENT'),
                        (:stu3_id, :cid, :stu3_inst, :stu3_email, 'E2E Student G3',
                         :adult_dob, false, false, true, 'STUDENT'),
                        (:stu5_id, :cid, :stu5_inst, :stu5_email, 'E2E Student G5',
                         :adult_dob, false, false, true, 'STUDENT'),
                        (:ops_id, :cid, :ops_inst, :ops_email, 'E2E Campus Ops',
                         :adult_dob, false, false, true, 'CAMPUS_OPS'),
                        (:min_id, :cid, :min_inst, :min_email, 'E2E Minor',
                         :minor_dob, true, true, false, 'STUDENT')
                    """
                ),
                {
                    "cid": CAMPUS_ID,
                    "fac_id": faculty_id,
                    "fac_inst": f"E2E-FAC-{run_tag}",
                    "fac_email": faculty_email,
                    "fac6_id": faculty_g6_id,
                    "fac6_inst": f"E2E-FAC6-{run_tag}",
                    "fac6_email": faculty_g6_email,
                    "stu_id": student_id,
                    "stu_inst": f"E2E-STU-{run_tag}",
                    "stu_email": student_email,
                    "stu1_id": student_g1_id,
                    "stu1_inst": f"E2E-STU1-{run_tag}",
                    "stu1_email": student_g1_email,
                    "stu2_id": student_g2_id,
                    "stu2_inst": f"E2E-STU2-{run_tag}",
                    "stu2_email": student_g2_email,
                    "stu3_id": student_g3_id,
                    "stu3_inst": f"E2E-STU3-{run_tag}",
                    "stu3_email": student_g3_email,
                    "stu5_id": student_g5_id,
                    "stu5_inst": f"E2E-STU5-{run_tag}",
                    "stu5_email": student_g5_email,
                    "ops_id": ops_id,
                    "ops_inst": f"E2E-OPS-{run_tag}",
                    "ops_email": ops_email,
                    "min_id": minor_id,
                    "min_inst": f"E2E-MIN-{run_tag}",
                    "min_email": minor_email,
                    "adult_dob": date(2002, 4, 15),
                    "minor_dob": date(2010, 6, 15),
                },
            )

            await s.execute(
                text(
                    """
                    INSERT INTO academics.batch_memberships (campus_id, batch_id, student_id)
                    VALUES
                        (:cid, :bid, :stu_id),
                        (:cid, :bid, :stu1_id),
                        (:cid, :bid, :stu2_id),
                        (:cid, :bid, :stu3_id),
                        (:cid, :bid, :stu5_id),
                        (:cid, :bid, :min_id)
                    ON CONFLICT DO NOTHING
                    """
                ),
                {
                    "cid": CAMPUS_ID,
                    "bid": BATCH_ID,
                    "stu_id": student_id,
                    "stu1_id": student_g1_id,
                    "stu2_id": student_g2_id,
                    "stu3_id": student_g3_id,
                    "stu5_id": student_g5_id,
                    "min_id": minor_id,
                },
            )

            await s.execute(
                text(
                    """
                    INSERT INTO identity.bound_devices (
                        campus_id, user_id, device_fingerprint, hardware_pubkey_hash,
                        platform, is_primary, cooldown_until
                    )
                    VALUES (
                        :cid, :stu_id, :fp, :pkh, 'ANDROID_STRONGBOX', true, NULL
                    )
                    """
                ),
                {
                    "cid": CAMPUS_ID,
                    "stu_id": student_id,
                    "fp": f"e2e-fp-{run_tag}",
                    "pkh": pub_hash,
                },
            )

            # Create 20 historical attendance sessions (16 PRESENT, 4 ABSENT => 80%, b_safe=1)
            now = datetime.now(UTC)
            for i in range(20):
                sess_id = uuid4()
                status = "PRESENT" if i < 16 else "ABSENT"
                await s.execute(
                    text(
                        """
                        INSERT INTO attendance.sessions (
                            id, campus_id, course_id, batch_id, faculty_id, venue_id,
                            hmac_secret_enc, qr_rotation_sec, grace_window_min,
                            session_weight, opened_at, closed_at, is_locked
                        )
                        VALUES (
                            :sid, :cid, :course_id, :batch_id, :fac_id, :venue_id,
                            :secret, 5, 10, 1.0, :opened, :closed, true
                        )
                        """
                    ),
                    {
                        "sid": sess_id,
                        "cid": CAMPUS_ID,
                        "course_id": COURSE_ID,
                        "batch_id": BATCH_ID,
                        "fac_id": faculty_id,
                        "venue_id": VENUE_ID,
                        "secret": b"0" * 32,
                        "opened": now - timedelta(days=i + 1, hours=2),
                        "closed": now - timedelta(days=i + 1, hours=1),
                    },
                )
                await s.execute(
                    text(
                        """
                        INSERT INTO attendance.records (
                            campus_id, session_id, student_id, status, source, idempotency_key
                        )
                        VALUES (
                            :cid, :sid, :stu_id, CAST(:status AS attendance.mark_status),
                            'QR_BLE', :idem
                        )
                        """
                    ),
                    {
                        "cid": CAMPUS_ID,
                        "sid": sess_id,
                        "stu_id": student_id,
                        "status": status,
                        "idem": f"seed-{run_tag}-{i}",
                    },
                )

            await s.execute(
                text(
                    """
                    INSERT INTO arena_events.venues (id, campus_id, code, name, capacity)
                    VALUES (:vid, :cid, :vcode, :vname, 120)
                    """
                ),
                {
                    "vid": venue_g6_id,
                    "cid": CAMPUS_ID,
                    "vcode": f"E2E-HALL-{run_tag}",
                    "vname": f"E2E Hall {run_tag}",
                },
            )

            await s.execute(
                text(
                    """
                    INSERT INTO ops_sla.broadcasts (id, campus_id, sender_id, title, body_md)
                    VALUES (:bid, :cid, :fac_id, :title, :body)
                    """
                ),
                {
                    "bid": broadcast_id,
                    "cid": CAMPUS_ID,
                    "fac_id": faculty_id,
                    "title": f"E2E Notice {run_tag}",
                    "body": "Confirm lab safety briefing attendance before Friday 17:00.",
                },
            )
    finally:
        await app_engine.dispose()

    # Refresh materialized view via migrator owner role under campus RLS context
    mig_engine = build_async_engine(settings.migrator_database_url)
    try:
        async with mig_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.campus_id', :cid, true)"),
                {"cid": str(CAMPUS_ID)},
            )
            await conn.execute(
                text(
                    "REFRESH MATERIALIZED VIEW CONCURRENTLY attendance.student_course_standing_mv"
                )
            )
    finally:
        await mig_engine.dispose()

    print(
        json.dumps(
            {
                "campus_id": str(CAMPUS_ID),
                "campus_code": "PNE-DYPU",
                "venue_id": str(venue_g6_id),
                "course_id": str(COURSE_ID),
                "batch_id": str(BATCH_ID),
                "broadcast_id": str(broadcast_id),
                "faculty": {"id": str(faculty_id), "email": faculty_email},
                "faculty_g6": {"id": str(faculty_g6_id), "email": faculty_g6_email},
                "student": {
                    "id": str(student_id),
                    "email": student_email,
                    "device_priv_pem": priv_pem,
                    "device_pub_pem": pub_pem,
                },
                "students_extra": {
                    "g1": student_g1_email,
                    "g2": student_g2_email,
                    "g3": student_g3_email,
                    "g5": student_g5_email,
                },
                "ops": {"id": str(ops_id), "email": ops_email},
                "minor": {"id": str(minor_id), "email": minor_email},
            }
        )
    )


if __name__ == "__main__":
    asyncio.run(main_async())
