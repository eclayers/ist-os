"""Idempotent E2E fixture seeder for Phase 4A Playwright acceptance gates."""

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

PUNE_CAMPUS_ID = UUID("019b0000-0000-7000-8000-000000000001")  # PNE-DYPU
BLR_CAMPUS_ID = UUID("019b0000-0000-7000-8000-000000000002")  # BLR-HQ


async def main_async() -> None:
    await seed_dev_data()

    run_tag = uuid4().hex[:8]
    pune_g3_id, pune_g6_id, pune_g7_id, pune_g8_id, pune_g8b_id = (
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
    )
    blr_g3_id, blr_g6_id, blr_g7_id = uuid4(), uuid4(), uuid4()
    minor_unconsented_id = uuid4()
    minor_consented_id = uuid4()
    ops_id = uuid4()

    pune_g3_email = f"p4a.pne3.{run_tag}@ist.edu.in"
    pune_g6_email = f"p4a.pne6.{run_tag}@ist.edu.in"
    pune_g7_email = f"p4a.pne7.{run_tag}@ist.edu.in"
    pune_g8_email = f"p4a.pne8.{run_tag}@ist.edu.in"
    pune_g8b_email = f"p4a.pne8b.{run_tag}@ist.edu.in"
    blr_g3_email = f"p4a.blr3.{run_tag}@ist.edu.in"
    blr_g6_email = f"p4a.blr6.{run_tag}@ist.edu.in"
    blr_g7_email = f"p4a.blr7.{run_tag}@ist.edu.in"
    minor_unconsented_email = f"p4a.minu.{run_tag}@ist.edu.in"
    minor_consented_email = f"p4a.minc.{run_tag}@ist.edu.in"
    ops_email = f"p4a.ops.{run_tag}@ist.edu.in"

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
                        (:p3_id, :cid, :p3_inst, :p3_email, 'Ananya Pune G3',
                         :adult_dob, false, false, true, 'STUDENT'),
                        (:p6_id, :cid, :p6_inst, :p6_email, 'Ananya Pune G6',
                         :adult_dob, false, false, true, 'STUDENT'),
                        (:p7_id, :cid, :p7_inst, :p7_email, 'Ananya Pune G7',
                         :adult_dob, false, false, true, 'STUDENT'),
                        (:p8_id, :cid, :p8_inst, :p8_email, 'Ananya Pune G8',
                         :adult_dob, false, false, true, 'STUDENT'),
                        (:p8b_id, :cid, :p8b_inst, :p8b_email, 'Ananya Pune G8B',
                         :adult_dob, false, false, true, 'STUDENT'),
                        (:minu_id, :cid, :minu_inst, :minu_email, 'Unconsented Minor',
                         :minor_dob, true, true, false, 'STUDENT'),
                        (:minc_id, :cid, :minc_inst, :minc_email, 'Consented Minor',
                         :minor_dob, true, true, false, 'STUDENT'),
                        (:ops_id, :cid, :ops_inst, :ops_email, 'P4A Ops Admin',
                         :adult_dob, false, false, true, 'CAMPUS_OPS')
                    """
                ),
                {
                    "cid": PUNE_CAMPUS_ID,
                    "p3_id": pune_g3_id,
                    "p3_inst": f"P4A-P3-{run_tag}",
                    "p3_email": pune_g3_email,
                    "p6_id": pune_g6_id,
                    "p6_inst": f"P4A-P6-{run_tag}",
                    "p6_email": pune_g6_email,
                    "p7_id": pune_g7_id,
                    "p7_inst": f"P4A-P7-{run_tag}",
                    "p7_email": pune_g7_email,
                    "p8_id": pune_g8_id,
                    "p8_inst": f"P4A-P8-{run_tag}",
                    "p8_email": pune_g8_email,
                    "p8b_id": pune_g8b_id,
                    "p8b_inst": f"P4A-P8B-{run_tag}",
                    "p8b_email": pune_g8b_email,
                    "minu_id": minor_unconsented_id,
                    "minu_inst": f"P4A-MINU-{run_tag}",
                    "minu_email": minor_unconsented_email,
                    "minc_id": minor_consented_id,
                    "minc_inst": f"P4A-MINC-{run_tag}",
                    "minc_email": minor_consented_email,
                    "ops_id": ops_id,
                    "ops_inst": f"P4A-OPS-{run_tag}",
                    "ops_email": ops_email,
                    "adult_dob": date(2003, 5, 10),
                    "minor_dob": date(2010, 6, 15),
                },
            )

            await s.execute(
                text(
                    """
                    INSERT INTO identity.parental_consents (
                        campus_id, student_user_id, guardian_full_name,
                        guardian_contact_hash, consent_scope, verification_method,
                        verification_token_hash
                    )
                    VALUES (
                        :cid, :minc_id, 'Guardian Verified',
                        'hash_contact', 'ALL_NON_ACADEMIC', 'DIGILOCKER_TOKEN',
                        'hash_token'
                    )
                    """
                ),
                {"cid": PUNE_CAMPUS_ID, "minc_id": minor_consented_id},
            )

        async with rls_transaction(
            campus_id=BLR_CAMPUS_ID, session_factory=app_factory
        ) as s:
            await s.execute(
                text(
                    """
                    INSERT INTO identity.users (
                        id, campus_id, institutional_id, email, full_name, date_of_birth,
                        is_minor, has_lawful_guardian, behavioral_profiling_enabled, base_role
                    )
                    VALUES
                        (:b3_id, :cid, :b3_inst, :b3_email, 'Karthik BLR G3',
                         :adult_dob, false, false, true, 'STUDENT'),
                        (:b6_id, :cid, :b6_inst, :b6_email, 'Karthik BLR G6',
                         :adult_dob, false, false, true, 'STUDENT'),
                        (:b7_id, :cid, :b7_inst, :b7_email, 'Karthik BLR G7',
                         :adult_dob, false, false, true, 'STUDENT')
                    """
                ),
                {
                    "cid": BLR_CAMPUS_ID,
                    "b3_id": blr_g3_id,
                    "b3_inst": f"P4A-B3-{run_tag}",
                    "b3_email": blr_g3_email,
                    "b6_id": blr_g6_id,
                    "b6_inst": f"P4A-B6-{run_tag}",
                    "b6_email": blr_g6_email,
                    "b7_id": blr_g7_id,
                    "b7_inst": f"P4A-B7-{run_tag}",
                    "b7_email": blr_g7_email,
                    "adult_dob": date(2003, 8, 22),
                },
            )
    finally:
        await app_engine.dispose()

    print(
        json.dumps(
            {
                "run_tag": run_tag,
                "pune_g3": {"id": str(pune_g3_id), "email": pune_g3_email},
                "pune_g6": {"id": str(pune_g6_id), "email": pune_g6_email},
                "pune_g7": {"id": str(pune_g7_id), "email": pune_g7_email},
                "pune_g8": {"id": str(pune_g8_id), "email": pune_g8_email},
                "pune_g8b": {"id": str(pune_g8b_id), "email": pune_g8b_email},
                "blr_g3": {"id": str(blr_g3_id), "email": blr_g3_email},
                "blr_g6": {"id": str(blr_g6_id), "email": blr_g6_email},
                "blr_g7": {"id": str(blr_g7_id), "email": blr_g7_email},
                "minor_unconsented": {
                    "id": str(minor_unconsented_id),
                    "email": minor_unconsented_email,
                },
                "minor_consented": {
                    "id": str(minor_consented_id),
                    "email": minor_consented_email,
                },
            }
        )
    )


if __name__ == "__main__":
    asyncio.run(main_async())
