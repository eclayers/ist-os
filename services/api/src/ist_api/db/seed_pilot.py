"""Idempotent pilot demo seed overlay and optional E2E cleanup script.

Separate from `ist_api.db.seed` so Phase 1-4B automated gates remain deterministic.
Usage:
  uv run --package ist-api python -m ist_api.db.seed_pilot [--purge-e2e]
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text

from ist_api.core.config import settings
from ist_api.core.db import AsyncSessionFactory, build_async_engine, rls_transaction
from ist_api.db.seed import CAMPUSES, seed_dev_data
from ist_api.domains.pulse.embeddings import text_to_halfvec_literal

PILOT_EXTRA_STUDENTS: tuple[tuple[int, str, str, str], ...] = (
    (0x04, "STU-02", "aarush.sharma", "Aarush Sharma"),
    (0x05, "STU-03", "diya.kulkarni", "Diya Kulkarni"),
    (0x06, "STU-04", "kabir.mehta", "Kabir Mehta"),
    (0x07, "STU-05", "tara.nair", "Tara Nair"),
)

PILOT_GUILDS: tuple[tuple[UUID, str, str, str, str], ...] = (
    (
        UUID("019b0000-0071-7000-8000-000000000001"),
        "ist-systems-guild",
        "IST Systems Guild",
        "Distributed systems, Firecracker microVMs, Postgres internals, and Rust kernels.",
        "ist-systems",
    ),
    (
        UUID("019b0000-0072-7000-8000-000000000001"),
        "applied-ai-ml-collective",
        "Applied AI & ML Collective",
        "Hybrid pgvector RAG, multimodal OCR verification, and inference benchmarking.",
        "ist-applied-ai",
    ),
    (
        UUID("019b0000-0073-7000-8000-000000000001"),
        "campus-builders-guild",
        "Campus Builders Guild",
        "Full-stack product sprints, Spatial UX, and NISP founder hardware/software demos.",
        "ist-builders",
    ),
)

PILOT_VENUES: tuple[tuple[int, str, str, int], ...] = (
    (0x10, "LAB-AI1", "AI & Robotics Studio 1", 60),
    (0x11, "CR-302", "Academic Studio 302", 80),
    (0x12, "SEMINAR-B", "Innovation Seminar Hall B", 150),
)

PILOT_COURSES: tuple[tuple[int, str, str, Decimal, int, int], ...] = (
    # (offset, code, title, credits, attended_count, total_sessions)
    # AI204: 11/15 = 73.33% (borderline CONDONATION_BAND amber; +1 attend crosses 75.00%)
    # SE202: 11/17 = 64.71% (DETAINED_RISK red; +1 attend crosses 65% condonation)
    # MA201: 14/18 = 77.78% (ELIGIBLE green; +1 skip drops below 75% to 73.68%)
    (0x20, "AI204", "Applied Machine Learning", Decimal("4.0"), 11, 15),
    (0x21, "SE202", "Distributed Systems & Cloud", Decimal("4.0"), 11, 17),
    (0x22, "MA201", "Linear Algebra & Optimization", Decimal("3.0"), 14, 18),
)


async def purge_e2e_artifacts() -> None:
    """Remove leftover Playwright/E2E and audit fixtures in FK-safe order."""
    pune_cid = UUID("019b0000-0000-7000-8000-000000000001")
    async with rls_transaction(
        campus_id=pune_cid,
        cross_campus=True,
        session_factory=AsyncSessionFactory,
    ) as session:
        all_campus_ids = list(
            (await session.execute(text("SELECT id FROM identity.campuses"))).scalars().all()
        )

    campus_synth_users: dict[UUID, list[UUID]] = {}
    all_synth_users: list[UUID] = []

    for campus_id in all_campus_ids:
        async with rls_transaction(
            campus_id=campus_id,
            session_factory=AsyncSessionFactory,
        ) as session:
            u_rows = (
                await session.execute(
                    text(
                        """
                        SELECT id FROM identity.users
                        WHERE campus_id = :cid
                          AND (
                            email ILIKE 'e2e.%'
                            OR email ILIKE 'audit.%'
                            OR email ILIKE 'p4a.%'
                            OR email ILIKE 'p4b.%'
                            OR full_name ILIKE '%(Audit)%'
                          )
                        """
                    ),
                    {"cid": campus_id},
                )
            ).scalars().all()
            uids = list(u_rows)
            campus_synth_users[campus_id] = uids
            all_synth_users.extend(uids)

    async with rls_transaction(
        campus_id=pune_cid,
        session_factory=AsyncSessionFactory,
    ) as session:
        guild_rows = (
            await session.execute(
                text(
                    """
                    SELECT id FROM forge_pulse.guilds
                    WHERE slug LIKE 'systems-guild-%'
                       OR slug LIKE 'e2e-%'
                       OR slug LIKE 'p4a-%'
                       OR (name = 'IST Systems Guild' AND slug <> 'ist-systems-guild')
                       OR created_by = ANY(:uids)
                    """
                ),
                {"uids": all_synth_users},
            )
        ).scalars().all()
        e2e_guild_ids = list(guild_rows)

    for campus_id in all_campus_ids:
        uids = campus_synth_users.get(campus_id, [])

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

            repo_rows = (
                await session.execute(
                    text(
                        """
                        SELECT id FROM forge_pulse.repositories
                        WHERE owner_user_id = ANY(:uids)
                           OR repo_full_name ILIKE '%e2e-%'
                           OR repo_full_name ILIKE '%p4a-%'
                           OR repo_full_name ILIKE '%audit-%'
                        """
                    ),
                    {"uids": uids},
                )
            ).scalars().all()
            repo_ids = list(repo_rows)

            event_rows = (
                await session.execute(
                    text(
                        """
                        SELECT DISTINCT e.id FROM arena_events.events e
                        LEFT JOIN arena_events.venue_bookings vb ON vb.event_id = e.id
                        WHERE e.title IN ('Overlapping Workshop', 'Phase 3 Primary Event')
                           OR e.title LIKE 'E2E %'
                           OR e.title ILIKE '%(Audit Preview)%'
                           OR e.organizer_id = ANY(:uids)
                           OR vb.venue_id = ANY(:vids)
                        """
                    ),
                    {"uids": uids, "vids": venue_ids},
                )
            ).scalars().all()
            event_ids = list(event_rows)

            session_rows = (
                await session.execute(
                    text(
                        """
                        SELECT id FROM attendance.sessions
                        WHERE faculty_id = ANY(:uids)
                           OR venue_id = ANY(:vids)
                        """
                    ),
                    {"uids": uids, "vids": venue_ids},
                )
            ).scalars().all()
            session_ids = list(session_rows)

            room_rows = (
                await session.execute(
                    text(
                        """
                        SELECT id FROM live_rooms.rooms
                        WHERE host_user_id = ANY(:uids)
                           OR guild_id = ANY(:gids)
                        """
                    ),
                    {"uids": uids, "gids": e2e_guild_ids},
                )
            ).scalars().all()
            room_ids = list(room_rows)

            # Forge & Pulse cleanup
            await session.execute(
                text(
                    """
                    DELETE FROM forge_pulse.forge_pr_rubrics
                    WHERE repository_id = ANY(:rids)
                       OR reviewer_user_id = ANY(:uids)
                       OR student_user_id = ANY(:uids)
                    """
                ),
                {"rids": repo_ids, "uids": uids},
            )
            await session.execute(
                text(
                    """
                    DELETE FROM forge_pulse.pulse_posts
                    WHERE title LIKE 'E2E LFG Rust+WebRTC%'
                       OR title LIKE 'Cross-Campus Rust Judge%'
                       OR title LIKE 'Hostel Acoustic Jam%'
                       OR author_id = ANY(:uids)
                       OR linked_repo_id = ANY(:rids)
                       OR guild_id = ANY(:gids)
                    """
                ),
                {"uids": uids, "rids": repo_ids, "gids": e2e_guild_ids},
            )
            await session.execute(
                text("DELETE FROM forge_pulse.pow_artifacts WHERE user_id = ANY(:uids)"),
                {"uids": uids},
            )
            await session.execute(
                text("DELETE FROM forge_pulse.repositories WHERE id = ANY(:rids)"),
                {"rids": repo_ids},
            )
            await session.execute(
                text(
                    """
                    DELETE FROM live_rooms.karaoke_queue
                    WHERE user_id = ANY(:uids) OR room_id = ANY(:rmids)
                    """
                ),
                {"uids": uids, "rmids": room_ids},
            )
            await session.execute(
                text("DELETE FROM live_rooms.yjs_snapshots WHERE room_id = ANY(:rmids)"),
                {"rmids": room_ids},
            )
            await session.execute(
                text("DELETE FROM live_rooms.rooms WHERE id = ANY(:rmids)"),
                {"rmids": room_ids},
            )
            await session.execute(
                text(
                    """
                    DELETE FROM forge_pulse.guild_memberships
                    WHERE user_id = ANY(:uids) OR guild_id = ANY(:gids)
                    """
                ),
                {"uids": uids, "gids": e2e_guild_ids},
            )

            # Arena & Attendance cleanup
            await session.execute(
                text(
                    """
                    DELETE FROM attendance.exemption_requests
                    WHERE event_id = ANY(:eids)
                       OR student_id = ANY(:uids)
                       OR reviewed_by = ANY(:uids)
                    """
                ),
                {"eids": event_ids, "uids": uids},
            )
            await session.execute(
                text(
                    """
                    DELETE FROM arena_events.event_passes
                    WHERE event_id = ANY(:eids) OR user_id = ANY(:uids)
                    """
                ),
                {"eids": event_ids, "uids": uids},
            )
            await session.execute(
                text(
                    """
                    DELETE FROM arena_events.approval_nodes
                    WHERE event_id = ANY(:eids)
                       OR assigned_to = ANY(:uids)
                       OR decided_by = ANY(:uids)
                    """
                ),
                {"eids": event_ids, "uids": uids},
            )
            await session.execute(
                text(
                    """
                    DELETE FROM arena_events.venue_bookings
                    WHERE event_id = ANY(:eids)
                       OR booked_by = ANY(:uids)
                       OR venue_id = ANY(:vids)
                    """
                ),
                {"eids": event_ids, "uids": uids, "vids": venue_ids},
            )
            await session.execute(
                text("DELETE FROM arena_events.events WHERE id = ANY(:eids)"),
                {"eids": event_ids},
            )
            await session.execute(
                text(
                    """
                    DELETE FROM attendance.scan_telemetry
                    WHERE session_id = ANY(:sids) OR student_id = ANY(:uids)
                    """
                ),
                {"sids": session_ids, "uids": uids},
            )
            await session.execute(
                text(
                    """
                    DELETE FROM attendance.records
                    WHERE session_id = ANY(:sids) OR student_id = ANY(:uids)
                    """
                ),
                {"sids": session_ids, "uids": uids},
            )
            await session.execute(
                text("DELETE FROM attendance.sessions WHERE id = ANY(:sids)"),
                {"sids": session_ids},
            )
            await session.execute(
                text(
                    """
                    DELETE FROM academics.timetable_slots
                    WHERE faculty_id = ANY(:uids) OR venue_id = ANY(:vids)
                    """
                ),
                {"uids": uids, "vids": venue_ids},
            )

            # Ops SLA cleanup
            await session.execute(
                text(
                    """
                    DELETE FROM ops_sla.broadcast_responses
                    WHERE user_id = ANY(:uids)
                       OR broadcast_id IN (
                           SELECT id FROM ops_sla.broadcasts
                           WHERE title LIKE 'E2E Notice %' OR sender_id = ANY(:uids)
                       )
                    """
                ),
                {"uids": uids},
            )
            await session.execute(
                text(
                    """
                    DELETE FROM ops_sla.broadcasts
                    WHERE title LIKE 'E2E Notice %' OR sender_id = ANY(:uids)
                    """
                ),
                {"uids": uids},
            )
            await session.execute(
                text(
                    """
                    DELETE FROM ops_sla.tickets
                    WHERE title ILIKE '%Projector HDMI fault AUDI-A%'
                       OR title LIKE 'E2E %'
                       OR reporter_id = ANY(:uids)
                       OR assigned_to = ANY(:uids)
                       OR venue_id = ANY(:vids)
                    """
                ),
                {"uids": uids, "vids": venue_ids},
            )
            await session.execute(
                text("DELETE FROM arena_events.venues WHERE id = ANY(:vids)"),
                {"vids": venue_ids},
            )

            # Identity & cohort memberships
            await session.execute(
                text(
                    """
                    DELETE FROM identity.jit_role_grants
                    WHERE user_id = ANY(:uids) OR granted_by = ANY(:uids)
                    """
                ),
                {"uids": uids},
            )
            await session.execute(
                text("DELETE FROM identity.bound_devices WHERE user_id = ANY(:uids)"),
                {"uids": uids},
            )
            await session.execute(
                text("DELETE FROM identity.passkeys WHERE user_id = ANY(:uids)"),
                {"uids": uids},
            )
            await session.execute(
                text("DELETE FROM identity.parental_consents WHERE student_user_id = ANY(:uids)"),
                {"uids": uids},
            )
            await session.execute(
                text("DELETE FROM academics.batch_memberships WHERE student_id = ANY(:uids)"),
                {"uids": uids},
            )

    if e2e_guild_ids:
        async with rls_transaction(
            campus_id=pune_cid,
            session_factory=AsyncSessionFactory,
        ) as session:
            await session.execute(
                text("DELETE FROM forge_pulse.guilds WHERE id = ANY(:gids)"),
                {"gids": e2e_guild_ids},
            )

    for campus_id in all_campus_ids:
        uids = campus_synth_users.get(campus_id, [])
        if not uids:
            continue
        async with rls_transaction(
            campus_id=campus_id,
            session_factory=AsyncSessionFactory,
        ) as session:
            await session.execute(
                text("DELETE FROM identity.users WHERE id = ANY(:uids)"),
                {"uids": uids},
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

            # Additional realistic pilot cohort students (~6 students per campus)
            for u_off, inst_suffix, email_prefix, full_name in PILOT_EXTRA_STUDENTS:
                extra_uid = UUID(f"019b0000-{u_off:04x}-7000-8000-{idx:012d}")
                await session.execute(
                    text(
                        """
                        INSERT INTO identity.users (
                            id, campus_id, institutional_id, email, full_name, date_of_birth,
                            is_minor, has_lawful_guardian, behavioral_profiling_enabled, base_role
                        )
                        VALUES (
                            :uid, :cid, :inst, :email, :full_name,
                            :dob, false, false, true, 'STUDENT'
                        )
                        ON CONFLICT (email) DO NOTHING
                        """
                    ),
                    {
                        "uid": extra_uid,
                        "cid": campus_id,
                        "inst": f"{code}-{inst_suffix}",
                        "email": f"{email_prefix}.{code_lower}@ist.edu.in",
                        "full_name": f"{full_name} ({code})",
                        "dob": date(2005, 4 + (u_off % 6), 10 + u_off),
                    },
                )

            # Enroll canonical + pilot STUDENT / CR_LEAD accounts into cohort ALL batch
            student_rows = (
                await session.execute(
                    text(
                        """
                        SELECT id, institutional_id
                        FROM identity.users
                        WHERE campus_id = :cid
                          AND base_role IN ('STUDENT', 'CR_LEAD')
                          AND email NOT LIKE 'e2e%'
                        ORDER BY institutional_id ASC
                        """
                    ),
                    {"cid": campus_id},
                )
            ).all()
            enrolled_students: list[tuple[UUID, str]] = [
                (r[0], str(r[1])) for r in student_rows
            ]
            if not enrolled_students:
                enrolled_students = [
                    (student_id, f"{code}-STU-01"),
                    (minor_id, f"{code}-MIN-01"),
                ]
            for stu_uid, _ in enrolled_students:
                await session.execute(
                    text(
                        """
                        INSERT INTO academics.batch_memberships (campus_id, batch_id, student_id)
                        VALUES (:cid, :bid, :stu_id)
                        ON CONFLICT DO NOTHING
                        """
                    ),
                    {"cid": campus_id, "bid": batch_id, "stu_id": stu_uid},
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
            # CS101: 14/16 = 87.50% (ELIGIBLE green; b_safe=2)
            courses_for_attendance: list[tuple[UUID, str, int, int, UUID]] = [
                (cs101_id, "CS101", 14, 16, audi_id)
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

            # Reset prior pilot attendance records so multi-session band counts stay idempotent
            await session.execute(
                text(
                    """
                    DELETE FROM attendance.records
                    WHERE campus_id = :cid
                      AND idempotency_key LIKE :pilot_prefix
                    """
                ),
                {"cid": campus_id, "pilot_prefix": f"pilot-{code_lower}-%"},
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
                    for stu_uid, stu_inst in enrolled_students:
                        inst_slug = stu_inst.lower().replace(" ", "-")
                        await session.execute(
                            text(
                                """
                                INSERT INTO attendance.records (
                                    campus_id, session_id, student_id, status, source,
                                    idempotency_key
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
                                "stu_id": stu_uid,
                                "status": status,
                                "idem": (
                                    f"pilot-{code_lower}-{inst_slug}-"
                                    f"{c_code.lower()}-{s_num:02d}"
                                ),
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

            # 3 open SLA tickets with future sla_due_at (+25m, +1h40m, +4h)
            pilot_tickets = (
                (
                    UUID(f"019b0000-0061-7000-8000-{idx:012d}"),
                    "LAB_HARDWARE",
                    "P1_CRITICAL",
                    f"[{code}] AUDI-A Projector HDMI Matrix Signal Drop",
                    "Primary ceiling projector HDMI-2 drops intermittently during CS101.",
                    audi_id,
                    now + timedelta(minutes=25),
                ),
                (
                    UUID(f"019b0000-0062-7000-8000-{idx:012d}"),
                    "NETWORK",
                    "P2_HIGH",
                    f"[{code}] LAB-AI1 Wi-Fi 6E AP Roaming Latency Spike",
                    "Packet jitter on 6 GHz band near bays 4-8 during live sandbox CI runs.",
                    venue_ids[1],
                    now + timedelta(hours=1, minutes=40),
                ),
                (
                    UUID(f"019b0000-0063-7000-8000-{idx:012d}"),
                    "ACADEMIC",
                    "P3_STANDARD",
                    f"[{code}] Seminar Hall B Acoustic Mic Battery Dock Calibration",
                    "Wireless lapel receiver dock needs calibration before tomorrow seminar.",
                    venue_ids[3],
                    now + timedelta(hours=4),
                ),
            )
            for t_id, t_cat, t_sev, t_title, t_desc, t_vid, t_due in pilot_tickets:
                await session.execute(
                    text(
                        """
                        INSERT INTO ops_sla.tickets (
                            id, campus_id, reporter_id, venue_id, category, severity,
                            title, description, status, escalation_level, sla_due_at, resolved_at
                        )
                        VALUES (
                            :tid, :cid, :uid, :vid, :cat, :sev,
                            :title, :descr, 'OPEN', 0, :due, NULL
                        )
                        ON CONFLICT (id) DO UPDATE SET
                            sla_due_at = EXCLUDED.sla_due_at,
                            status = 'OPEN',
                            resolved_at = NULL
                        """
                    ),
                    {
                        "tid": t_id,
                        "cid": campus_id,
                        "uid": student_id,
                        "vid": t_vid,
                        "cat": t_cat,
                        "sev": t_sev,
                        "title": t_title,
                        "descr": t_desc,
                        "due": t_due,
                    },
                )

            # Predictive Radar 3-Point Executive Brief reflecting seeded at-risk courses & tickets
            brief_id = UUID(f"019b0000-0069-7000-8000-{idx:012d}")
            summary_points = [
                (
                    f"[{code}] Attendance watch: SE202 cohort is 64.71% (DETAINED_RISK, 11/17) "
                    "and AI204 is 73.33% (CONDONATION_BAND, 11/15); faculty outreach suggested."
                ),
                (
                    f"[{code}] Ops SLA watchdog: 3 open tickets active (P1 AUDI-A HDMI due in 25m, "
                    "P2 LAB-AI1 Wi-Fi 6E due in 1h40m, P3 Seminar Hall B mic dock due in 4h)."
                ),
                (
                    f"[{code}] Venue utilization: AUDI-A booked tomorrow 10:00-12:00 IST "
                    "for colloquium (awaiting parallel DAG sign-off); LAB-AI1/CR-302 open."
                ),
            ]
            await session.execute(
                text(
                    """
                    INSERT INTO ops_sla.radar_briefs (
                        id, campus_id, brief_date, summary_points, detainment_alerts,
                        sla_anomalies, venue_utilization, anon_pulse_themes,
                        dpdp_minors_excluded, exam_focus_suppressed, model_used
                    )
                    VALUES (
                        :bid, :cid, :bdate, CAST(:pts AS jsonb),
                        CAST(:det AS jsonb), CAST(:sla AS jsonb), CAST(:ven AS jsonb),
                        '[]'::jsonb, 1, false, 'gemini-3.5-flash'
                    )
                    ON CONFLICT (campus_id, brief_date) DO UPDATE SET
                        summary_points = EXCLUDED.summary_points,
                        detainment_alerts = EXCLUDED.detainment_alerts,
                        sla_anomalies = EXCLUDED.sla_anomalies,
                        venue_utilization = EXCLUDED.venue_utilization,
                        dpdp_minors_excluded = EXCLUDED.dpdp_minors_excluded,
                        model_used = EXCLUDED.model_used
                    """
                ),
                {
                    "bid": brief_id,
                    "cid": campus_id,
                    "bdate": now.date(),
                    "pts": json.dumps(summary_points),
                    "det": json.dumps([
                        {"course_code": "SE202", "band": "DETAINED_RISK", "pct": 64.71},
                        {"course_code": "AI204", "band": "CONDONATION_BAND", "pct": 73.33},
                    ]),
                    "sla": json.dumps([
                        {"severity": "P1_CRITICAL", "open": 1},
                        {"severity": "P2_HIGH", "open": 1},
                        {"severity": "P3_STANDARD", "open": 1},
                    ]),
                    "ven": json.dumps([
                        {"venue": "AUDI-A", "status": "HELD_TOMORROW_10_12"},
                        {"venue": "LAB-AI1", "status": "AVAILABLE"},
                    ]),
                },
            )

            # 1 upcoming Arena event (tomorrow 10:00-12:00 IST in AUDI-A) awaiting parallel approval
            ist_tz = timezone(timedelta(hours=5, minutes=30))
            tomorrow_ist = (now.astimezone(ist_tz) + timedelta(days=1)).date()
            ev_start = datetime.combine(tomorrow_ist, time(10, 0), tzinfo=ist_tz).astimezone(UTC)
            ev_end = datetime.combine(tomorrow_ist, time(12, 0), tzinfo=ist_tz).astimezone(UTC)
            pilot_event_id = UUID(f"019b0000-0081-7000-8000-{idx:012d}")
            fac_node_id = UUID(f"019b0000-0082-7000-8000-{idx:012d}")
            ops_node_id = UUID(f"019b0000-0083-7000-8000-{idx:012d}")

            await session.execute(
                text("DELETE FROM arena_events.approval_nodes WHERE event_id = :eid"),
                {"eid": pilot_event_id},
            )
            await session.execute(
                text("DELETE FROM arena_events.venue_bookings WHERE event_id = :eid"),
                {"eid": pilot_event_id},
            )
            await session.execute(
                text("DELETE FROM arena_events.events WHERE id = :eid"),
                {"eid": pilot_event_id},
            )
            await session.execute(
                text(
                    """
                    INSERT INTO arena_events.events (
                        id, campus_id, organizer_id, title, scope, is_od_eligible,
                        budget_inr, event_window, status
                    )
                    VALUES (
                        :eid, :cid, :org_id, :title, 'ACADEMIC_SEMINAR', true, 4500,
                        tstzrange(:est, :een, '[)'), 'IN_APPROVAL'
                    )
                    """
                ),
                {
                    "eid": pilot_event_id,
                    "cid": campus_id,
                    "org_id": student_id,
                    "title": f"[{code}] Systems Architecture & Firecracker Colloquium",
                    "est": ev_start,
                    "een": ev_end,
                },
            )
            await session.execute(
                text(
                    """
                    INSERT INTO arena_events.venue_bookings (
                        campus_id, venue_id, event_id, booked_by, booking_slot, status
                    )
                    VALUES (
                        :cid, :vid, :eid, :uid, tstzrange(:est, :een, '[)'), 'HELD'
                    )
                    """
                ),
                {
                    "cid": campus_id,
                    "vid": audi_id,
                    "eid": pilot_event_id,
                    "uid": student_id,
                    "est": ev_start,
                    "een": ev_end,
                },
            )
            await session.execute(
                text(
                    """
                    INSERT INTO arena_events.approval_nodes (
                        id, campus_id, event_id, stage_name, depends_on_node_ids,
                        approver_role, decision
                    )
                    VALUES
                        (
                            :nid1, :cid, :eid, 'Faculty Advisor',
                            ARRAY[]::uuid[], 'FACULTY', 'PENDING'
                        ),
                        (
                            :nid2, :cid, :eid, 'Campus Ops',
                            ARRAY[]::uuid[], 'CAMPUS_OPS', 'PENDING'
                        )
                    """
                ),
                {"nid1": fac_node_id, "nid2": ops_node_id, "cid": campus_id, "eid": pilot_event_id},
            )

    # Seed 3 distinct cross-campus Guilds + realistic Pulse posts across Pune/BLR/HYD
    pune_campus_id = UUID("019b0000-0000-7000-8000-000000000001")
    async with rls_transaction(
        campus_id=pune_campus_id,
        session_factory=AsyncSessionFactory,
    ) as session:
        pune_fac_id = UUID("019b0000-0001-7000-8000-000000000001")
        for g_id, g_slug, g_name, g_desc, g_org in PILOT_GUILDS:
            await session.execute(
                text(
                    """
                    INSERT INTO forge_pulse.guilds (
                        id, slug, name, description, forge_org_slug, created_by
                    )
                    VALUES (:gid, :slug, :name, :descr, :org, :uid)
                    ON CONFLICT (slug) DO UPDATE SET
                        name = EXCLUDED.name,
                        description = EXCLUDED.description,
                        forge_org_slug = EXCLUDED.forge_org_slug
                    """
                ),
                {
                    "gid": g_id,
                    "slug": g_slug,
                    "name": g_name,
                    "descr": g_desc,
                    "org": g_org,
                    "uid": pune_fac_id,
                },
            )

    pilot_posts = (
        (
            UUID("019b0000-0000-7000-8000-000000000001"),
            "PNE-DYPU",
            UUID("019b0000-0002-7000-8000-000000000001"),
            "Ananya Builder (PNE-DYPU)",
            UUID("019b0000-0091-7000-8000-000000000001"),
            PILOT_GUILDS[0][0],
            "SHIPPED",
            "Zero-Copy PgBouncer RLS Benchmarked at 1.8ms P99",
            (
                "Published our CS101 transaction-pooling benchmark using SET LOCAL "
                "app.campus_id across 3 tenant hubs."
            ),
            ["PostgreSQL 18.7", "FastAPI", "SQLAlchemy"],
            True,
        ),
        (
            UUID("019b0000-0000-7000-8000-000000000002"),
            "BLR-HQ",
            UUID("019b0000-0002-7000-8000-000000000002"),
            "Ananya Builder (BLR-HQ)",
            UUID("019b0000-0092-7000-8000-000000000002"),
            PILOT_GUILDS[1][0],
            "LOOKING_FOR_BUILDERS",
            "Hybrid pgvector + BM25 Ordinance Copilot Benchmark",
            "Looking for Bengaluru & Pune teammates to tune halfvec(1536) HNSW recall for AI204.",
            ["pgvector", "Python", "React 19"],
            True,
        ),
        (
            UUID("019b0000-0000-7000-8000-000000000003"),
            "HYD-01",
            UUID("019b0000-0002-7000-8000-000000000003"),
            "Ananya Builder (HYD-01)",
            UUID("019b0000-0093-7000-8000-000000000003"),
            PILOT_GUILDS[2][0],
            "TEARDOWN_TIL",
            "TIL: Yjs CRDT + Hocuspocus Dual-Replica Failover Notes",
            "Documented reconnect invariants and clock-skew estimation across live study rooms.",
            ["Yjs", "WebSockets", "TypeScript"],
            True,
        ),
        (
            UUID("019b0000-0000-7000-8000-000000000001"),
            "PNE-DYPU",
            UUID("019b0000-0001-7000-8000-000000000001"),
            "Prof. Aarav (PNE-DYPU)",
            UUID("019b0000-0094-7000-8000-000000000001"),
            PILOT_GUILDS[2][0],
            "CAMPUS_CULTURE",
            "Friday Demo Night & NISP Founder Pitch Showcase",
            "Open hardware/software lightning demos in AUDI-A right after afternoon labs.",
            ["Demo Day", "NISP"],
            False,
        ),
    )
    for (
        p_cid,
        p_ccode,
        p_author_id,
        p_author_name,
        p_post_id,
        p_guild_id,
        p_type,
        p_title,
        p_body,
        p_roles,
        p_acad_safe,
    ) in pilot_posts:
        async with rls_transaction(
            campus_id=p_cid,
            session_factory=AsyncSessionFactory,
        ) as session:
            await session.execute(
                text(
                    """
                    INSERT INTO forge_pulse.guild_memberships (campus_id, guild_id, user_id, role)
                    VALUES (:cid, :gid, :uid, 'MEMBER')
                    ON CONFLICT (guild_id, user_id) DO NOTHING
                    """
                ),
                {"cid": p_cid, "gid": p_guild_id, "uid": p_author_id},
            )
            await session.execute(
                text(
                    """
                    INSERT INTO forge_pulse.pulse_posts (
                        id, campus_id, author_id, guild_id, post_type, title, body_md,
                        lfb_roles_needed, is_academic_safe, is_cross_campus,
                        author_display_name, author_campus_code
                    )
                    VALUES (
                        :pid, :cid, :aid, :gid, :ptype, :title, :body,
                        :roles, :acad, true, :aname, :acode
                    )
                    ON CONFLICT (id) DO NOTHING
                    """
                ),
                {
                    "pid": p_post_id,
                    "cid": p_cid,
                    "aid": p_author_id,
                    "gid": p_guild_id,
                    "ptype": p_type,
                    "title": p_title,
                    "body": p_body,
                    "roles": p_roles,
                    "acad": p_acad_safe,
                    "aname": p_author_name,
                    "acode": p_ccode,
                },
            )
            await session.execute(
                text(
                    """
                    INSERT INTO forge_pulse.ai_embeddings (
                        id, campus_id, source_type, source_id,
                        section_title, content_text, embedding, metadata
                    )
                    VALUES (
                        :pid, :cid, 'PULSE_POST', :pid,
                        :title, :body, CAST(:vec AS halfvec), CAST(:meta AS jsonb)
                    )
                    ON CONFLICT (id) DO NOTHING
                    """
                ),
                {
                    "pid": p_post_id,
                    "cid": p_cid,
                    "title": p_title,
                    "body": p_body,
                    "vec": text_to_halfvec_literal(f"{p_title} {p_body}"),
                    "meta": json.dumps({"campus_code": p_ccode, "post_type": p_type}),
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
