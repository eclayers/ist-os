"""Idempotent development seed script executed via ist_app_rw + PgBouncer + SET LOCAL RLS."""

from __future__ import annotations

import asyncio
from datetime import date, time
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text

from ist_api.core.db import AsyncSessionFactory, rls_transaction
from ist_api.domains.pulse.embeddings import text_to_halfvec_literal

CAMPUSES: tuple[dict[str, object], ...] = (
    {
        "id": UUID("019b0000-0000-7000-8000-000000000001"),
        "code": "PNE-DYPU",
        "name": "IST Pune — DYPU Hub",
        "partner_univ": "Dr. D. Y. Patil Vidyapeeth",
        "attendance_min_pct": Decimal("75.00"),
        "nisp_founder_relief": True,
    },
    {
        "id": UUID("019b0000-0000-7000-8000-000000000002"),
        "code": "BLR-HQ",
        "name": "IST Bengaluru — HQ",
        "partner_univ": "IST Autonomous",
        "attendance_min_pct": Decimal("75.00"),
        "nisp_founder_relief": True,
    },
    {
        "id": UUID("019b0000-0000-7000-8000-000000000003"),
        "code": "HYD-01",
        "name": "IST Hyderabad — Campus 01",
        "partner_univ": "IST Partner Hub Hyderabad",
        "attendance_min_pct": Decimal("80.00"),
        "nisp_founder_relief": False,
    },
)


async def seed_dev_data() -> None:
    """Seed canonical campuses, sample users (including DPDP minor), academics, and venues."""
    for idx, campus in enumerate(CAMPUSES, start=1):
        campus_id = campus["id"]
        assert isinstance(campus_id, UUID)
        code = str(campus["code"])

        async with rls_transaction(
            campus_id=campus_id,
            session_factory=AsyncSessionFactory,
        ) as session:
            await session.execute(
                text(
                    """
                    INSERT INTO identity.campuses (
                        id, code, name, partner_univ, attendance_min_pct, nisp_founder_relief
                    )
                    VALUES (:id, :code, :name, :partner_univ, :att_min, :nisp)
                    ON CONFLICT (code) DO NOTHING
                    """
                ),
                {
                    "id": campus_id,
                    "code": code,
                    "name": campus["name"],
                    "partner_univ": campus["partner_univ"],
                    "att_min": campus["attendance_min_pct"],
                    "nisp": campus["nisp_founder_relief"],
                },
            )

            faculty_id = UUID(f"019b0000-0001-7000-8000-{idx:012d}")
            adult_student_id = UUID(f"019b0000-0002-7000-8000-{idx:012d}")
            minor_student_id = UUID(f"019b0000-0003-7000-8000-{idx:012d}")

            await session.execute(
                text(
                    """
                    INSERT INTO identity.users (
                        id, campus_id, institutional_id, email, full_name, date_of_birth,
                        is_minor, has_lawful_guardian, behavioral_profiling_enabled, base_role
                    )
                    VALUES
                        (
                            :fac_id, :cid, :fac_inst, :fac_email, :fac_name,
                            :fac_dob, false, false, true, 'FACULTY'
                        ),
                        (
                            :stu_id, :cid, :stu_inst, :stu_email, :stu_name,
                            :stu_dob, false, false, true, 'STUDENT'
                        ),
                        (
                            :min_id, :cid, :min_inst, :min_email, :min_name,
                            :min_dob, true, true, false, 'STUDENT'
                        )
                    ON CONFLICT (email) DO NOTHING
                    """
                ),
                {
                    "cid": campus_id,
                    "fac_id": faculty_id,
                    "fac_inst": f"{code}-FAC-01",
                    "fac_email": f"faculty.{code.lower()}@ist.edu.in",
                    "fac_name": f"Prof. Aarav ({code})",
                    "fac_dob": date(1988, 5, 14),
                    "stu_id": adult_student_id,
                    "stu_inst": f"{code}-STU-01",
                    "stu_email": f"student.{code.lower()}@ist.edu.in",
                    "stu_name": f"Ananya Builder ({code})",
                    "stu_dob": date(2005, 8, 20),
                    "min_id": minor_student_id,
                    "min_inst": f"{code}-MIN-01",
                    "min_email": f"fresher.{code.lower()}@ist.edu.in",
                    "min_name": f"Rohan Fresher ({code})",
                    "min_dob": date(2010, 3, 10),
                },
            )

            venue_id = UUID(f"019b0000-0004-7000-8000-{idx:012d}")
            await session.execute(
                text(
                    """
                    INSERT INTO arena_events.venues (id, campus_id, code, name, capacity)
                    VALUES (:id, :cid, 'AUDI-A', 'Main Auditorium A', 400)
                    ON CONFLICT (campus_id, code) DO NOTHING
                    """
                ),
                {"id": venue_id, "cid": campus_id},
            )

            cohort_id = UUID(f"019b0000-0005-7000-8000-{idx:012d}")
            await session.execute(
                text(
                    """
                    INSERT INTO academics.cohorts (
                        id, campus_id, program_name, intake_year, semester, section_code
                    )
                    VALUES (:id, :cid, 'BTech-CSE', 2026, 1, 'SEC-A')
                    ON CONFLICT (campus_id, program_name, intake_year, section_code) DO NOTHING
                    """
                ),
                {"id": cohort_id, "cid": campus_id},
            )

            batch_id = UUID(f"019b0000-0006-7000-8000-{idx:012d}")
            await session.execute(
                text(
                    """
                    INSERT INTO academics.student_batches (id, campus_id, cohort_id, batch_code)
                    VALUES (:id, :cid, :cohort_id, 'ALL')
                    ON CONFLICT (cohort_id, batch_code) DO NOTHING
                    """
                ),
                {"id": batch_id, "cid": campus_id, "cohort_id": cohort_id},
            )

            course_id = UUID(f"019b0000-0007-7000-8000-{idx:012d}")
            await session.execute(
                text(
                    """
                    INSERT INTO academics.courses (id, campus_id, course_code, title, credits)
                    VALUES (:id, :cid, 'CS101', 'Systems & Algorithms', 4.0)
                    ON CONFLICT (campus_id, course_code) DO NOTHING
                    """
                ),
                {"id": course_id, "cid": campus_id},
            )

            slot_id = UUID(f"019b0000-0008-7000-8000-{idx:012d}")
            await session.execute(
                text(
                    """
                    INSERT INTO academics.timetable_slots (
                        id, campus_id, course_id, batch_id, faculty_id, venue_id,
                        slot_type, day_of_week, start_time, end_time
                    )
                    VALUES (
                        :id, :cid, :course_id, :batch_id, :fac_id, :venue_id,
                        'LECTURE', 1, :start_t, :end_t
                    )
                    ON CONFLICT (id) DO NOTHING
                    """
                ),
                {
                    "id": slot_id,
                    "cid": campus_id,
                    "course_id": course_id,
                    "batch_id": batch_id,
                    "fac_id": faculty_id,
                    "venue_id": venue_id,
                    "start_t": time(9, 0),
                    "end_t": time(10, 0),
                },
            )

            ordinances = [
                (
                    UUID(f"019b0000-0009-7000-8000-{idx:012d}"),
                    "[Ordinance §4.2] Minimum Attendance & Condonation",
                    (
                        f"Per [Ordinance §4.2], students at {code} must maintain a minimum "
                        f"attendance of {campus['attendance_min_pct']}% per course to remain "
                        "ELIGIBLE for end-semester examinations. Attendance between 65.00% and "
                        "74.99% falls in the CONDONATION_BAND subject to Dean approval."
                    ),
                    "Ordinance §4.2",
                ),
                (
                    UUID(f"019b0000-000a-7000-8000-{idx:012d}"),
                    "[Ordinance §5.1] NISP Founder Relief & Event OD",
                    (
                        "Per [Ordinance §5.1], verified student founders under NISP and "
                        "participants with checked-in Arena Event passes may claim On-Duty (OD) "
                        "or NISP_FOUNDER attendance exemption within campus ordinance limits."
                    ),
                    "Ordinance §5.1",
                ),
                (
                    UUID(f"019b0000-000b-7000-8000-{idx:012d}"),
                    "[Ordinance §6.3] Medical Leave OCR & Data Retention",
                    (
                        "Per [Ordinance §6.3], medical leave certificates undergo automated "
                        "structured OCR and tamper scoring while remaining PENDING for human "
                        "Dean/Coordinator adjudication. Supporting documents purge after 180 days."
                    ),
                    "Ordinance §6.3",
                ),
            ]
            for emb_id, sec_title, content_text, ord_ref in ordinances:
                await session.execute(
                    text(
                        """
                        INSERT INTO forge_pulse.ai_embeddings (
                            id, campus_id, source_type, source_id,
                            section_title, content_text, embedding, metadata
                        )
                        VALUES (
                            :id, :cid, 'ORDINANCE', :sid,
                            :sec_title, :content_text, CAST(:vec AS halfvec), CAST(:meta AS jsonb)
                        )
                        ON CONFLICT (id) DO NOTHING
                        """
                    ),
                    {
                        "id": emb_id,
                        "cid": campus_id,
                        "sid": emb_id,
                        "sec_title": sec_title,
                        "content_text": content_text,
                        "vec": text_to_halfvec_literal(f"{sec_title} {content_text}"),
                        "meta": f'{{"ordinance_ref": "{ord_ref}", "campus_code": "{code}"}}',
                    },
                )


def main() -> None:
    """CLI entrypoint for `python -m ist_api.db.seed`."""
    asyncio.run(seed_dev_data())


if __name__ == "__main__":
    main()
