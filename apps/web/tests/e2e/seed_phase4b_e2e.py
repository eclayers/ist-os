"""Idempotent E2E fixture seeder for Phase 4B Playwright acceptance gate (Gate 6)."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from ist_api.core.config import settings
from ist_api.core.db import build_async_engine, rls_transaction
from ist_api.db.seed import seed_dev_data
from ist_api.domains.pulse.embeddings import text_to_halfvec_literal

PUNE_CAMPUS_ID = UUID("019b0000-0000-7000-8000-000000000001")


async def main_async() -> None:
    await seed_dev_data()

    run_tag = uuid4().hex[:8]
    student_id = UUID(f"019b0000-4b01-7000-8000-{int(run_tag[:6], 16):012d}")
    dean_id = UUID(f"019b0000-4b02-7000-8000-{int(run_tag[:6], 16):012d}")
    student_email = f"p4b.stu.{run_tag}@ist.edu.in"
    dean_email = f"p4b.dean.{run_tag}@ist.edu.in"

    app_engine = build_async_engine(settings.database_url)
    app_factory = async_sessionmaker(app_engine, expire_on_commit=False)

    try:
        async with rls_transaction(
            campus_id=PUNE_CAMPUS_ID, session_factory=app_factory
        ) as s:
            await s.execute(
                text(
                    """
                    INSERT INTO identity.users (
                        id, campus_id, institutional_id, email, full_name, date_of_birth,
                        is_minor, has_lawful_guardian, behavioral_profiling_enabled, base_role
                    )
                    VALUES
                        (
                            :stu_id, :cid, :stu_inst, :stu_email, 'Ananya P4B E2E',
                            :dob, false, false, true, 'STUDENT'
                        ),
                        (
                            :dean_id, :cid, :dean_inst, :dean_email, 'Dean P4B E2E',
                            :dean_dob, false, false, true, 'HOD_DEAN'
                        )
                    """
                ),
                {
                    "cid": PUNE_CAMPUS_ID,
                    "stu_id": student_id,
                    "stu_inst": f"P4B-STU-{run_tag}",
                    "stu_email": student_email,
                    "dob": date(2004, 6, 15),
                    "dean_id": dean_id,
                    "dean_inst": f"P4B-DEAN-{run_tag}",
                    "dean_email": dean_email,
                    "dean_dob": date(1982, 4, 10),
                },
            )

            ord_text = (
                "Per [Ordinance §4.2], minimum attendance is 75.00% per course "
                "with a 65.00% condonation band."
            )
            emb_id = UUID("019b0000-0009-7000-8000-000000000001")
            await s.execute(
                text(
                    """
                    INSERT INTO forge_pulse.ai_embeddings (
                        id, campus_id, source_type, source_id,
                        section_title, content_text, embedding, metadata
                    )
                    VALUES (
                        :id, :cid, 'ORDINANCE', :sid,
                        '[Ordinance §4.2] Minimum Attendance & Condonation',
                        :body, CAST(:vec AS halfvec),
                        '{"ordinance_ref": "Ordinance §4.2"}'::jsonb
                    )
                    ON CONFLICT (id) DO NOTHING
                    """
                ),
                {
                    "id": emb_id,
                    "cid": PUNE_CAMPUS_ID,
                    "sid": emb_id,
                    "body": ord_text,
                    "vec": text_to_halfvec_literal(ord_text),
                },
            )
    finally:
        await app_engine.dispose()

    print(
        json.dumps(
            {
                "run_tag": run_tag,
                "student": {"id": str(student_id), "email": student_email},
                "dean": {"id": str(dean_id), "email": dean_email},
            }
        )
    )


if __name__ == "__main__":
    asyncio.run(main_async())
