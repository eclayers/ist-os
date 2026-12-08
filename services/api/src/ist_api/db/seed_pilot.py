"""Idempotent pilot demo seed overlay and optional E2E cleanup script.

Separate from `ist_api.db.seed` so Phase 1-4B automated gates remain deterministic.
Usage:
  uv run --package ist-api python -m ist_api.db.seed_pilot [--purge-e2e]
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text

from ist_api.core.config import settings
from ist_api.core.db import AsyncSessionFactory, build_async_engine, rls_transaction
from ist_api.db.seed import CAMPUSES, seed_dev_data

PILOT_VENUES: tuple[tuple[int, str, str, int], ...] = (
    (0x10, "LAB-AI1", "AI & Robotics Studio 1", 60),
    (0x11, "CR-302", "Academic Studio 302", 80),
    (0x12, "SEMINAR-B", "Innovation Seminar Hall B", 150),
)

PILOT_COURSES: tuple[tuple[int, str, str, Decimal, int, int], ...] = (
    # (offset, code, title, credits, attended_out_of_10, total_sessions)
    (0x20, "AI204", "Applied Machine Learning", Decimal("4.0"), 8, 10),
    (0x21, "SE202", "Distributed Systems & Cloud", Decimal("4.0"), 7, 10),
    (0x22, "MA201", "Linear Algebra & Optimization", Decimal("3.0"), 6, 10),
)


async def purge_e2e_artifacts() -> None:
    """Remove leftover Playwright/E2E fixtures in FK-safe order without touching seed.py data."""
    for campus in CAMPUSES:
        campus_id = campus["id"]
        assert isinstance(campus_id, UUID)

        async with rls_transaction(
            campus_id=campus_id,
            session_factory=AsyncSessionFactory,
        ) as session:
            venue_rows = (
                await session.execute(
                    text("SELECT id FROM arena_events.venues WHERE code LIKE 'E2E-HALL-%'")
                )
            ).scalars().all()
            venue_ids = list(venue_rows)

            if venue_ids:
                event_rows = (
                    await session.execute(
                        text(
                            """
                            SELECT DISTINCT e.id FROM arena_events.events e
                            LEFT JOIN arena_events.venue_bookings vb ON vb.event_id = e.id
                            WHERE e.title IN ('Overlapping Workshop', 'Phase 3 Primary Event')
                               OR e.title LIKE 'E2E %'
                               OR vb.venue_id = ANY(:vids)
                            """
                        ),
                        {"vids": venue_ids},
                    )
                ).scalars().all()
            else:
                event_rows = (
                    await session.execute(
                        text(
                            """
                            SELECT id FROM arena_events.events
                            WHERE title IN ('Overlapping Workshop', 'Phase 3 Primary Event')
                               OR title LIKE 'E2E %'
                            """
                        )
                    )
                ).scalars().all()
            event_ids = list(event_rows)

            if event_ids:
                await session.execute(
                    text(
                        "DELETE FROM attendance.exemption_requests WHERE event_id = ANY(:eids)"
                    ),
                    {"eids": event_ids},
                )
                await session.execute(
                    text("DELETE FROM arena_events.event_passes WHERE event_id = ANY(:eids)"),
                    {"eids": event_ids},
                )
                await session.execute(
                    text(
                        "DELETE FROM arena_events.approval_nodes WHERE event_id = ANY(:eids)"
                    ),
                    {"eids": event_ids},
                )
                await session.execute(
                    text(
                        "DELETE FROM arena_events.venue_bookings WHERE event_id = ANY(:eids)"
                    ),
                    {"eids": event_ids},
                )
                await session.execute(
                    text("DELETE FROM arena_events.events WHERE id = ANY(:eids)"),
                    {"eids": event_ids},
                )

            if venue_ids:
                await session.execute(
                    text(
                        "DELETE FROM arena_events.venue_bookings WHERE venue_id = ANY(:vids)"
                    ),
                    {"vids": venue_ids},
                )
                await session.execute(
                    text(
                        """
                        DELETE FROM attendance.records
                        WHERE session_id IN (
                            SELECT id FROM attendance.sessions WHERE venue_id = ANY(:vids)
                        )
                        """
                    ),
                    {"vids": venue_ids},
                )
                await session.execute(
                    text("DELETE FROM attendance.sessions WHERE venue_id = ANY(:vids)"),
                    {"vids": venue_ids},
                )
                await session.execute(
                    text("DELETE FROM academics.timetable_slots WHERE venue_id = ANY(:vids)"),
                    {"vids": venue_ids},
                )
                await session.execute(
                    text("DELETE FROM ops_sla.tickets WHERE venue_id = ANY(:vids)"),
                    {"vids": venue_ids},
                )
                await session.execute(
                    text("DELETE FROM arena_events.venues WHERE id = ANY(:vids)"),
                    {"vids": venue_ids},
                )

            await session.execute(
                text(
                    """
                    DELETE FROM ops_sla.broadcasts
                    WHERE title LIKE 'E2E Notice %'
                    """
                )
            )
            await session.execute(
                text(
                    """
                    DELETE FROM ops_sla.tickets
                    WHERE title LIKE 'Projector HDMI fault AUDI-A %'
                    """
                )
            )


async def seed_pilot_overlay(*, purge_e2e: bool = False) -> None:
    """Seed pilot accounts, 7-day timetable, course attendance, venues, and broadcasts."""
    await seed_dev_data()
    if purge_e2e:
        await purge_e2e_artifacts()

    now = datetime.now(UTC)
    for idx, campus in enumerate(CAMPUSES, start=1):
        campus_id = campus["id"]
        assert isinstance(campus_id, UUID)
        code = str(campus["code"])
        code_lower = code.lower()

        faculty_id = UUID(f"019b0000-0001-7000-8000-{idx:012d}")
        student_id = UUID(f"019b0000-0002-7000-8000-{idx:012d}")
        minor_id = UUID(f"019b0000-0003-7000-8000-{idx:012d}")
        audi_id = UUID(f"019b0000-0004-7000-8000-{idx:012d}")
        batch_id = UUID(f"019b0000-0006-7000-8000-{idx:012d}")
        cs101_id = UUID(f"019b0000-0007-7000-8000-{idx:012d}")

        ops_id = UUID(f"019b0000-0010-7000-8000-{idx:012d}")
        dean_id = UUID(f"019b0000-0011-7000-8000-{idx:012d}")

        async with rls_transaction(
            campus_id=campus_id,
            session_factory=AsyncSessionFactory,
        ) as session:
            # Pilot CAMPUS_OPS & HOD_DEAN demo accounts
            await session.execute(
                text(
                    """
                    INSERT INTO identity.users (
                        id, campus_id, institutional_id, email, full_name, date_of_birth,
                        is_minor, has_lawful_guardian, behavioral_profiling_enabled, base_role
                    )
                    VALUES
                        (
                            :ops_id, :cid, :ops_inst, :ops_email, :ops_name,
                            :adult_dob, false, false, true, 'CAMPUS_OPS'
                        ),
                        (
                            :dean_id, :cid, :dean_inst, :dean_email, :dean_name,
                            :dean_dob, false, false, true, 'HOD_DEAN'
                        )
                    ON CONFLICT (email) DO NOTHING
                    """
                ),
                {
                    "cid": campus_id,
                    "ops_id": ops_id,
                    "ops_inst": f"{code}-OPS-01",
                    "ops_email": f"ops.{code_lower}@ist.edu.in",
                    "ops_name": f"Meera Ops ({code})",
                    "adult_dob": date(1992, 7, 18),
                    "dean_id": dean_id,
                    "dean_inst": f"{code}-DEAN-01",
                    "dean_email": f"dean.{code_lower}@ist.edu.in",
                    "dean_name": f"Dr. Kavita Dean ({code})",
                    "dean_dob": date(1979, 11, 4),
                },
            )

            # Enroll seeded students into cohort ALL batch for 7-day timetable visibility
            await session.execute(
                text(
                    """
                    INSERT INTO academics.batch_memberships (campus_id, batch_id, student_id)
                    VALUES
                        (:cid, :bid, :stu_id),
                        (:cid, :bid, :min_id)
                    ON CONFLICT DO NOTHING
                    """
                ),
                {"cid": campus_id, "bid": batch_id, "stu_id": student_id, "min_id": minor_id},
            )

            # Additional classrooms/venues
            venue_ids: list[UUID] = [audi_id]
            for v_off, v_code, v_name, v_cap in PILOT_VENUES:
                vid = UUID(f"019b0000-{v_off:04x}-7000-8000-{idx:012d}")
                venue_ids.append(vid)
                await session.execute(
                    text(
                        """
                        INSERT INTO arena_events.venues (id, campus_id, code, name, capacity)
                        VALUES (:id, :cid, :vcode, :vname, :cap)
                        ON CONFLICT (campus_id, code) DO NOTHING
                        """
                    ),
                    {"id": vid, "cid": campus_id, "vcode": v_code, "vname": v_name, "cap": v_cap},
                )

            # Additional courses + historical sessions/records for Safe-Bunk Simulator
            courses_for_attendance: list[tuple[UUID, str, int, int, UUID]] = [
                (cs101_id, "CS101", 9, 10, audi_id)
            ]
            for c_off, c_code, c_title, c_credits, att_cnt, tot_cnt in PILOT_COURSES:
                cid = UUID(f"019b0000-{c_off:04x}-7000-8000-{idx:012d}")
                courses_for_attendance.append((cid, c_code, att_cnt, tot_cnt, venue_ids[1]))
                await session.execute(
                    text(
                        """
                        INSERT INTO academics.courses (id, campus_id, course_code, title, credits)
                        VALUES (:id, :cid, :ccode, :ctitle, :credits)
                        ON CONFLICT (campus_id, course_code) DO NOTHING
                        """
                    ),
                    {
                        "id": cid,
                        "cid": campus_id,
                        "ccode": c_code,
                        "ctitle": c_title,
                        "credits": c_credits,
                    },
                )

            # 7-day recurring timetable slots (ISO weekday 1..7)
            day_schedule: tuple[tuple[int, int, str, time, time], ...] = (
                (1, 1, "LAB", time(11, 0), time(13, 0)),
                (2, 2, "LECTURE", time(10, 0), time(11, 30)),
                (3, 3, "TUTORIAL", time(14, 0), time(15, 30)),
                (4, 1, "LECTURE", time(9, 30), time(11, 0)),
                (5, 2, "LAB", time(15, 0), time(17, 0)),
                (6, 3, "MENTORSHIP", time(10, 30), time(12, 0)),
                (7, 0, "MENTORSHIP", time(11, 0), time(12, 30)),
            )
            for dow, course_idx, slot_type, st_t, en_t in day_schedule:
                slot_id = UUID(f"019b0000-{0x30 + dow:04x}-7000-8000-{idx:012d}")
                c_id, _, _, _, v_id = courses_for_attendance[course_idx]
                await session.execute(
                    text(
                        """
                        INSERT INTO academics.timetable_slots (
                            id, campus_id, course_id, batch_id, faculty_id, venue_id,
                            slot_type, day_of_week, start_time, end_time
                        )
                        VALUES (
                            :id, :cid, :course_id, :batch_id, :fac_id, :venue_id,
                            :slot_type, :dow, :start_t, :end_t
                        )
                        ON CONFLICT (id) DO NOTHING
                        """
                    ),
                    {
                        "id": slot_id,
                        "cid": campus_id,
                        "course_id": c_id,
                        "batch_id": batch_id,
                        "fac_id": faculty_id,
                        "venue_id": v_id,
                        "slot_type": slot_type,
                        "dow": dow,
                        "start_t": st_t,
                        "end_t": en_t,
                    },
                )

            # Per-subject attendance sessions & records for Safe-Bunk Simulator
            for c_pos, (c_id, c_code, att_cnt, tot_cnt, v_id) in enumerate(
                courses_for_attendance, start=1
            ):
                for s_num in range(tot_cnt):
                    sess_id = UUID(
                        f"019b0000-{0x400 + c_pos * 0x20 + s_num:04x}-7000-8000-{idx:012d}"
                    )
                    status = "PRESENT" if s_num < att_cnt else "ABSENT"
                    opened = now - timedelta(days=s_num + 1, hours=c_pos)
                    closed = opened + timedelta(hours=1)
                    await session.execute(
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
                            ON CONFLICT (id) DO NOTHING
                            """
                        ),
                        {
                            "sid": sess_id,
                            "cid": campus_id,
                            "course_id": c_id,
                            "batch_id": batch_id,
                            "fac_id": faculty_id,
                            "venue_id": v_id,
                            "secret": b"pilot-dev-hmac-secret-32-bytes!!",
                            "opened": opened,
                            "closed": closed,
                        },
                    )
                    await session.execute(
                        text(
                            """
                            INSERT INTO attendance.records (
                                campus_id, session_id, student_id, status, source, idempotency_key
                            )
                            VALUES (
                                :cid, :sid, :stu_id, CAST(:status AS attendance.mark_status),
                                'QR_BLE', :idem
                            )
                            ON CONFLICT DO NOTHING
                            """
                        ),
                        {
                            "cid": campus_id,
                            "sid": sess_id,
                            "stu_id": student_id,
                            "status": status,
                            "idem": f"pilot-{code_lower}-{c_code.lower()}-{s_num:02d}",
                        },
                    )

            # Realistic pilot broadcasts
            broadcasts = (
                (
                    UUID(f"019b0000-0051-7000-8000-{idx:012d}"),
                    faculty_id,
                    f"[{code}] End-Semester Project Demo Day — Venue Allocation",
                    (
                        "Teams must lock Forge repositories and check in at AUDI-A or LAB-AI1 "
                        "via 5s rotating QR + BLE proximity before 16:30 IST."
                    ),
                ),
                (
                    UUID(f"019b0000-0052-7000-8000-{idx:012d}"),
                    ops_id,
                    f"[{code}] Campus Wi-Fi & RustFS Storage Maintenance Window",
                    (
                        "Scheduled core switch check Sunday 01:00–02:30 IST. Offline companion "
                        "check-ins and medical certificate uploads sync automatically."
                    ),
                ),
                (
                    UUID(f"019b0000-0053-7000-8000-{idx:012d}"),
                    dean_id,
                    f"[{code}] Ordinance §4.2 & §5.1 Condonation & NISP Relief Reminder",
                    (
                        "Students in the 65.00%–74.99% band may review their Safe-Bunk Simulator "
                        "standing and upload supporting Medical OCR or NISP Founder evidence."
                    ),
                ),
            )
            for b_id, sender_id, title, body_md in broadcasts:
                await session.execute(
                    text(
                        """
                        INSERT INTO ops_sla.broadcasts (
                            id, campus_id, sender_id, title, body_md, expires_at
                        )
                        VALUES (:bid, :cid, :sid, :title, :body, :exp)
                        ON CONFLICT (id) DO NOTHING
                        """
                    ),
                    {
                        "bid": b_id,
                        "cid": campus_id,
                        "sid": sender_id,
                        "title": title,
                        "body": body_md,
                        "exp": now + timedelta(days=14),
                    },
                )

    # Refresh materialized view via migrator owner role with cross-campus RLS context
    # so all 3 campuses populate in attendance.student_course_standing_mv immediately.
    mig_engine = build_async_engine(settings.migrator_database_url)
    try:
        async with mig_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.campus_id', :cid, true)"),
                {"cid": str(CAMPUSES[0]["id"])},
            )
            await conn.execute(
                text("SELECT set_config('app.cross_campus', 'true', true)")
            )
            await conn.execute(
                text("REFRESH MATERIALIZED VIEW attendance.student_course_standing_mv")
            )
    finally:
        await mig_engine.dispose()


def main() -> None:
    """CLI entrypoint for `python -m ist_api.db.seed_pilot`."""
    parser = argparse.ArgumentParser(description="Seed IST OS Stage 2 pilot overlay data.")
    parser.add_argument(
        "--purge-e2e",
        action="store_true",
        help="Remove leftover E2E test records (E2E Notice *, E2E-HALL-*, Overlapping Workshop).",
    )
    args = parser.parse_args()
    asyncio.run(seed_pilot_overlay(purge_e2e=bool(args.purge_e2e)))


if __name__ == "__main__":
    main()
