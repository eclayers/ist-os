"""Phase 1 Machine-Verifiable Pre-Backend Acceptance Gate (7 Mandatory Tests).

Executes directly against live PostgreSQL 18.7 + PgBouncer 1.26 (:6432) + Valkey 9.2 (:6379)
with NullPool and SET LOCAL transaction-scoped RLS.
"""

from __future__ import annotations

import asyncio
import math
import random
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID, uuid4

import asyncpg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ist_api.core.config import settings
from ist_api.core.db import build_async_engine, rls_transaction
from ist_api.core.valkey import ValkeyClient


def _sqlstate(exc: BaseException) -> str | None:
    orig = getattr(exc, "orig", None)
    return getattr(orig, "sqlstate", None)


def _format_halfvec(seed_idx: int, cluster_offset: int = 0) -> str:
    """Create a deterministic dense 1536-dim unit vector for HNSW connectivity."""
    rng = random.Random(seed_idx + cluster_offset * 100_000)
    vals = [rng.gauss(0.0, 1.0) for _ in range(1536)]
    # Bias slightly along dimension 0 so cluster 0/3 stay close while remaining dense
    vals[0] += 2.0 if cluster_offset == 0 else -1.0
    norm = math.sqrt(sum(v * v for v in vals)) or 1.0
    return "[" + ",".join(f"{(v / norm):.4f}" for v in vals) + "]"


async def _ensure_campus(
    session_factory: async_sessionmaker[AsyncSession],
    campus_id: UUID,
    code: str,
    name: str,
) -> None:
    async with rls_transaction(campus_id=campus_id, session_factory=session_factory) as session:
        await session.execute(
            text(
                """
                INSERT INTO identity.campuses (id, code, name)
                VALUES (:id, :code, :name)
                ON CONFLICT (code) DO NOTHING
                """
            ),
            {"id": campus_id, "code": code, "name": name},
        )


@pytest.mark.asyncio
async def test_gate_1_extensions_roles_and_force_rls() -> None:
    """Gate 1: Verify extensions, zero pg_cron, least-privilege roles, and FORCE RLS."""
    engine = build_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            ext_rows = (
                await session.execute(
                    text("SELECT extname, extversion FROM pg_extension")
                )
            ).all()
            exts = {str(r[0]): str(r[1]) for r in ext_rows}

            assert "btree_gist" in exts
            assert "pg_trgm" in exts
            assert "pg_cron" not in exts
            assert "vector" in exts
            assert "timescaledb" in exts

            vec_parts = tuple(int(p) for p in exts["vector"].split("-")[0].split(".")[:3])
            ts_parts = tuple(int(p) for p in exts["timescaledb"].split("-")[0].split(".")[:3])
            assert vec_parts >= (0, 8, 7), f"pgvector {exts['vector']} < 0.8.7"
            assert ts_parts >= (2, 32, 2), f"timescaledb {exts['timescaledb']} < 2.32.2"

            role_rows = (
                await session.execute(
                    text(
                        """
                        SELECT rolname, rolsuper, rolbypassrls
                        FROM pg_roles
                        WHERE rolname IN (
                            'ist_migrator', 'ist_app_rw', 'ist_anon_writer', 'ist_analytics_ro'
                        )
                        """
                    )
                )
            ).all()
            roles = {str(r[0]): (bool(r[1]), bool(r[2])) for r in role_rows}
            assert set(roles.keys()) == {
                "ist_migrator",
                "ist_app_rw",
                "ist_anon_writer",
                "ist_analytics_ro",
            }
            for restricted in ("ist_app_rw", "ist_anon_writer", "ist_analytics_ro"):
                rolsuper, rolbypassrls = roles[restricted]
                assert rolsuper is False
                assert rolbypassrls is False

            # Every base table in schemas 01-07 (plus audit.events) MUST have FORCE RLS
            tbl_rows = (
                await session.execute(
                    text(
                        """
                        SELECT n.nspname, c.relname, c.relrowsecurity, c.relforcerowsecurity
                        FROM pg_class c
                        JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE n.nspname IN (
                            'identity', 'academics', 'attendance', 'arena_events',
                            'ops_sla', 'forge_pulse', 'live_rooms', 'audit'
                        )
                          AND c.relkind IN ('r', 'p')
                        ORDER BY 1, 2
                        """
                    )
                )
            ).all()
            assert len(tbl_rows) >= 29
            for schema_name, relname, rel_rls, force_rls in tbl_rows:
                assert rel_rls is True, f"{schema_name}.{relname} missing ENABLE RLS"
                assert force_rls is True, f"{schema_name}.{relname} missing FORCE RLS"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_gate_2_pgbouncer_cross_tenant_rls_and_mv_lockdown() -> None:
    """Gate 2: 50 concurrent pooled SET LOCAL transactions + MV direct-access denial."""
    assert ":6432" in settings.database_url
    engine = build_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    pune_id = uuid4()
    blr_id = uuid4()
    pune_code = f"PNE-{uuid4().hex[:6]}"
    blr_code = f"BLR-{uuid4().hex[:6]}"

    try:
        await _ensure_campus(factory, pune_id, pune_code, "Pune Gate Campus")
        await _ensure_campus(factory, blr_id, blr_code, "Bengaluru Gate Campus")

        pune_user = uuid4()
        blr_user = uuid4()

        async with rls_transaction(campus_id=pune_id, session_factory=factory) as s:
            await s.execute(
                text(
                    """
                    INSERT INTO identity.users (
                        id, campus_id, institutional_id, email, full_name, date_of_birth
                    )
                    VALUES (:uid, :cid, :inst, :email, 'Pune Student', :dob)
                    """
                ),
                {
                    "uid": pune_user,
                    "cid": pune_id,
                    "inst": f"PNE-{uuid4().hex[:8]}",
                    "email": f"pne-{uuid4().hex[:8]}@ist.edu.in",
                    "dob": date(2005, 1, 15),
                },
            )

        async with rls_transaction(campus_id=blr_id, session_factory=factory) as s:
            await s.execute(
                text(
                    """
                    INSERT INTO identity.users (
                        id, campus_id, institutional_id, email, full_name, date_of_birth
                    )
                    VALUES (:uid, :cid, :inst, :email, 'BLR Student', :dob)
                    """
                ),
                {
                    "uid": blr_user,
                    "cid": blr_id,
                    "inst": f"BLR-{uuid4().hex[:8]}",
                    "email": f"blr-{uuid4().hex[:8]}@ist.edu.in",
                    "dob": date(2005, 2, 15),
                },
            )

        async def _probe(idx: int) -> None:
            target_cid = pune_id if idx % 2 == 0 else blr_id
            forbidden_uid = blr_user if idx % 2 == 0 else pune_user
            expected_uid = pune_user if idx % 2 == 0 else blr_user
            async with rls_transaction(campus_id=target_cid, session_factory=factory) as s:
                rows = (
                    await s.execute(text("SELECT id, campus_id FROM identity.users"))
                ).all()
                ids = {r[0] for r in rows}
                cids = {r[1] for r in rows}
                assert expected_uid in ids
                assert forbidden_uid not in ids
                assert cids == {target_cid}

                # Also exercise the security_barrier view inside the pooled TX
                view_rows = (
                    await s.execute(
                        text("SELECT campus_id FROM attendance.student_course_standing")
                    )
                ).all()
                assert all(r[0] == target_cid for r in view_rows)

        await asyncio.gather(*(_probe(i) for i in range(50)))

        # Fix 5: Verify ist_app_rw CANNOT SELECT directly from the raw Materialized View
        with pytest.raises(ProgrammingError) as exc_info:
            async with rls_transaction(campus_id=pune_id, session_factory=factory) as s:
                await s.execute(
                    text("SELECT * FROM attendance.student_course_standing_mv LIMIT 1")
                )
        assert _sqlstate(exc_info.value) == "42501"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_gate_3_partial_gist_double_booking_concurrency() -> None:
    """Gate 3: 20 concurrent overlapping bookings -> 1 wins, 19 hit 23P01; RELEASED frees slot."""
    engine = build_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    campus_id = uuid4()
    user_id = uuid4()
    venue_id = uuid4()

    try:
        await _ensure_campus(factory, campus_id, f"G3-{uuid4().hex[:6]}", "Gate 3 Campus")
        async with rls_transaction(campus_id=campus_id, session_factory=factory) as s:
            await s.execute(
                text(
                    """
                    INSERT INTO identity.users (
                        id, campus_id, institutional_id, email, full_name, date_of_birth, base_role
                    )
                    VALUES (:uid, :cid, :inst, :email, 'Club Lead', :dob, 'CR_LEAD')
                    """
                ),
                {
                    "uid": user_id,
                    "cid": campus_id,
                    "inst": f"G3U-{uuid4().hex[:8]}",
                    "email": f"g3-{uuid4().hex[:8]}@ist.edu.in",
                    "dob": date(2004, 6, 1),
                },
            )
            await s.execute(
                text(
                    """
                    INSERT INTO arena_events.venues (id, campus_id, code, name, capacity)
                    VALUES (:vid, :cid, 'AUDI-A', 'Auditorium A', 500)
                    """
                ),
                {"vid": venue_id, "cid": campus_id},
            )

        slot_start = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
        slot_end = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)

        async def _try_book() -> UUID | str:
            booking_id = uuid4()
            try:
                async with rls_transaction(campus_id=campus_id, session_factory=factory) as s:
                    await s.execute(
                        text(
                            "SELECT id FROM arena_events.venues WHERE id = :vid FOR UPDATE"
                        ),
                        {"vid": venue_id},
                    )
                    await s.execute(
                        text(
                            """
                            INSERT INTO arena_events.venue_bookings (
                                id, campus_id, venue_id, booked_by, booking_slot, status
                            )
                            VALUES (
                                :bid, :cid, :vid, :uid,
                                tstzrange(:slot_start, :slot_end, '[)'), 'HELD'
                            )
                            """
                        ),
                        {
                            "bid": booking_id,
                            "cid": campus_id,
                            "vid": venue_id,
                            "uid": user_id,
                            "slot_start": slot_start,
                            "slot_end": slot_end,
                        },
                    )
                return booking_id
            except IntegrityError as exc:
                assert _sqlstate(exc) == "23P01"
                return "23P01"

        results = await asyncio.gather(*(_try_book() for _ in range(20)))
        winners = [r for r in results if isinstance(r, UUID)]
        conflicts = [r for r in results if r == "23P01"]
        assert len(winners) == 1
        assert len(conflicts) == 19

        winning_id = winners[0]
        async with rls_transaction(campus_id=campus_id, session_factory=factory) as s:
            await s.execute(
                text(
                    "UPDATE arena_events.venue_bookings SET status = 'RELEASED' WHERE id = :bid"
                ),
                {"bid": winning_id},
            )

        rebook_result = await _try_book()
        assert isinstance(rebook_result, UUID)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_gate_4_offline_attendance_idempotency_and_hypertable() -> None:
    """Gate 4: 5 concurrent duplicate offline upserts -> 1 record + scan_telemetry hypertable."""
    engine = build_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    campus_id = uuid4()
    faculty_id = uuid4()
    student_id = uuid4()
    venue_id = uuid4()
    cohort_id = uuid4()
    batch_id = uuid4()
    course_id = uuid4()
    slot_id = uuid4()
    session_id = uuid4()

    try:
        await _ensure_campus(factory, campus_id, f"G4-{uuid4().hex[:6]}", "Gate 4 Campus")
        async with rls_transaction(campus_id=campus_id, session_factory=factory) as s:
            await s.execute(
                text(
                    """
                    INSERT INTO identity.users (
                        id, campus_id, institutional_id, email, full_name, date_of_birth, base_role
                    )
                    VALUES
                        (:fid, :cid, :finst, :femail, 'Faculty G4', :fdob, 'FACULTY'),
                        (:sid, :cid, :sinst, :semail, 'Student G4', :sdob, 'STUDENT')
                    """
                ),
                {
                    "cid": campus_id,
                    "fid": faculty_id,
                    "finst": f"F4-{uuid4().hex[:8]}",
                    "femail": f"f4-{uuid4().hex[:8]}@ist.edu.in",
                    "fdob": date(1985, 4, 1),
                    "sid": student_id,
                    "sinst": f"S4-{uuid4().hex[:8]}",
                    "semail": f"s4-{uuid4().hex[:8]}@ist.edu.in",
                    "sdob": date(2005, 4, 1),
                },
            )
            await s.execute(
                text(
                    """
                    INSERT INTO arena_events.venues (id, campus_id, code, name, capacity)
                    VALUES (:vid, :cid, 'LAB-B1', 'Basement Lab 1', 80)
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
                    VALUES (:coh, :cid, 'BTech-CSE', 2026, 2, 'A')
                    """
                ),
                {"coh": cohort_id, "cid": campus_id},
            )
            await s.execute(
                text(
                    """
                    INSERT INTO academics.student_batches (id, campus_id, cohort_id, batch_code)
                    VALUES (:bid, :cid, :coh, 'A1')
                    """
                ),
                {"bid": batch_id, "cid": campus_id, "coh": cohort_id},
            )
            await s.execute(
                text(
                    """
                    INSERT INTO academics.courses (id, campus_id, course_code, title, credits)
                    VALUES (:coid, :cid, 'CS202', 'Distributed Systems', 4.0)
                    """
                ),
                {"coid": course_id, "cid": campus_id},
            )
            await s.execute(
                text(
                    """
                    INSERT INTO academics.timetable_slots (
                        id, campus_id, course_id, batch_id, faculty_id, venue_id,
                        slot_type, day_of_week, start_time, end_time
                    )
                    VALUES (:slid, :cid, :coid, :bid, :fid, :vid, 'LAB', 2, :st, :et)
                    """
                ),
                {
                    "slid": slot_id,
                    "cid": campus_id,
                    "coid": course_id,
                    "bid": batch_id,
                    "fid": faculty_id,
                    "vid": venue_id,
                    "st": time(14, 0),
                    "et": time(16, 0),
                },
            )
            await s.execute(
                text(
                    """
                    INSERT INTO attendance.sessions (
                        id, campus_id, timetable_slot_id, course_id, batch_id,
                        faculty_id, venue_id, hmac_secret_enc
                    )
                    VALUES (:ses, :cid, :slid, :coid, :bid, :fid, :vid, :sec)
                    """
                ),
                {
                    "ses": session_id,
                    "cid": campus_id,
                    "slid": slot_id,
                    "coid": course_id,
                    "bid": batch_id,
                    "fid": faculty_id,
                    "vid": venue_id,
                    "sec": b"dev-hmac-secret-32-bytes-minimum",
                },
            )

        idem_key = f"offline:{session_id}:{student_id}:{uuid4().hex}"
        captured_at = datetime.now(UTC) - timedelta(seconds=30)

        async def _replay_checkin(attempt: int) -> None:
            async with rls_transaction(campus_id=campus_id, session_factory=factory) as s:
                await s.execute(
                    text(
                        """
                        INSERT INTO attendance.records (
                            campus_id, session_id, student_id, status, source, idempotency_key
                        )
                        VALUES (:cid, :ses, :stu, 'PRESENT', 'OFFLINE_SYNC', :idem)
                        ON CONFLICT DO NOTHING
                        """
                    ),
                    {"cid": campus_id, "ses": session_id, "stu": student_id, "idem": idem_key},
                )
                await s.execute(
                    text(
                        """
                        INSERT INTO attendance.scan_telemetry (
                            campus_id, session_id, student_id, device_pubkey_hash,
                            qr_nonce, ble_rssi, client_captured_at, verdict
                        )
                        VALUES (
                            :cid, :ses, :stu, 'pubkey_sha256_demo',
                            :nonce, -68, :cap, 'ACCEPTED'
                        )
                        """
                    ),
                    {
                        "cid": campus_id,
                        "ses": session_id,
                        "stu": student_id,
                        "nonce": f"nonce-{attempt}",
                        "cap": captured_at,
                    },
                )

        await asyncio.gather(*(_replay_checkin(i) for i in range(5)))

        async with rls_transaction(campus_id=campus_id, session_factory=factory) as s:
            rec_count = (
                await s.execute(
                    text(
                        "SELECT count(*) FROM attendance.records WHERE idempotency_key = :idem"
                    ),
                    {"idem": idem_key},
                )
            ).scalar_one()
            assert rec_count == 1

            tel_count = (
                await s.execute(
                    text(
                        "SELECT count(*) FROM attendance.scan_telemetry WHERE session_id = :ses"
                    ),
                    {"ses": session_id},
                )
            ).scalar_one()
            assert tel_count == 5

            ht_count = (
                await s.execute(
                    text(
                        """
                        SELECT count(*)
                        FROM timescaledb_information.hypertables
                        WHERE hypertable_schema = 'attendance'
                          AND hypertable_name = 'scan_telemetry'
                        """
                    )
                )
            ).scalar_one()
            assert ht_count == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_gate_5_dpdp_minor_constraint_audit_immutability_and_airgap() -> None:
    """Gate 5: DPDP minor CHECK, immutable audit.events, and air-gapped anon_vault."""
    app_engine = build_async_engine(settings.database_url)
    anon_engine = build_async_engine(settings.anon_database_url)
    app_factory = async_sessionmaker(app_engine, expire_on_commit=False)
    anon_factory = async_sessionmaker(anon_engine, expire_on_commit=False)

    campus_id = uuid4()
    try:
        await _ensure_campus(app_factory, campus_id, f"G5-{uuid4().hex[:6]}", "Gate 5 Campus")

        # 1. Minor with behavioral_profiling_enabled = true MUST fail DB CHECK (23514)
        with pytest.raises(IntegrityError) as minor_exc:
            async with rls_transaction(campus_id=campus_id, session_factory=app_factory) as s:
                await s.execute(
                    text(
                        """
                        INSERT INTO identity.users (
                            campus_id, institutional_id, email, full_name, date_of_birth,
                            is_minor, behavioral_profiling_enabled
                        )
                        VALUES (
                            :cid, 'MIN-FAIL', :email, 'Minor Violation', :dob, true, true
                        )
                        """
                    ),
                    {
                        "cid": campus_id,
                        "email": f"minor-fail-{uuid4().hex[:8]}@ist.edu.in",
                        "dob": date(2010, 1, 1),
                    },
                )
        assert _sqlstate(minor_exc.value) == "23514"

        # 2. audit.events: INSERT succeeds for ist_app_rw, DELETE/UPDATE blocked
        audit_id = uuid4()
        async with rls_transaction(campus_id=campus_id, session_factory=app_factory) as s:
            await s.execute(
                text(
                    """
                    INSERT INTO audit.events (
                        id, campus_id, action_code, target_table, target_id
                    )
                    VALUES (:id, :cid, 'GATE5_TEST', 'identity.users', :tid)
                    """
                ),
                {"id": audit_id, "cid": campus_id, "tid": uuid4()},
            )

        with pytest.raises(ProgrammingError) as del_exc:
            async with rls_transaction(campus_id=campus_id, session_factory=app_factory) as s:
                await s.execute(
                    text("DELETE FROM audit.events WHERE id = :id"), {"id": audit_id}
                )
        assert _sqlstate(del_exc.value) == "42501"

        # Also verify the BEFORE UPDATE OR DELETE trigger blocks table owner (ist_migrator)
        migrator_conn = await asyncpg.connect(
            settings.migrator_database_url.replace("postgresql+asyncpg://", "postgresql://")
        )
        try:
            async with migrator_conn.transaction():
                await migrator_conn.execute(
                    "SELECT set_config('app.campus_id', $1, true)", str(campus_id)
                )
                with pytest.raises(asyncpg.RaiseError, match="strictly append-only"):
                    await migrator_conn.execute(
                        "DELETE FROM audit.events WHERE id = $1", audit_id
                    )
        finally:
            await migrator_conn.close()

        # 3. ist_anon_writer CANNOT read identity.users (42501 permission denied)
        with pytest.raises(ProgrammingError) as anon_read_exc:
            async with anon_factory() as s, s.begin():
                await s.execute(text("SELECT * FROM identity.users LIMIT 1"))
        assert _sqlstate(anon_read_exc.value) == "42501"

        # 4. ist_anon_writer CAN write to anon_vault, and anon_vault has ZERO FKs
        async with anon_factory() as s, s.begin():
            await s.execute(
                text(
                    """
                    INSERT INTO anon_vault.spent_blind_tokens (token_sha256, cycle_slug)
                    VALUES (:tok, '2026-W49')
                    """
                ),
                {"tok": f"sha256_{uuid4().hex}"},
            )
            await s.execute(
                text(
                    """
                    INSERT INTO anon_vault.pulse_submissions (
                        campus_code, category, body_text, published_bucket
                    )
                    VALUES ('PNE-DYPU', 'INFRA', 'Lab AC maintenance needed', now())
                    """
                )
            )

        async with rls_transaction(campus_id=campus_id, session_factory=app_factory) as s:
            fk_count = (
                await s.execute(
                    text(
                        """
                        SELECT count(*)
                        FROM pg_constraint c
                        JOIN pg_namespace n ON n.oid = c.connamespace
                        WHERE n.nspname = 'anon_vault' AND c.contype = 'f'
                        """
                    )
                )
            ).scalar_one()
            assert fk_count == 0
    finally:
        await app_engine.dispose()
        await anon_engine.dispose()


@pytest.mark.asyncio
async def test_gate_6_iterative_hnsw_vector_recall() -> None:
    """Gate 6: Seed 10,000 embeddings (50 in campus #4), verify iterative HNSW Index Scan."""
    engine = build_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    campuses = [uuid4() for _ in range(4)]
    try:
        for i, cid in enumerate(campuses, start=1):
            await _ensure_campus(factory, cid, f"G6C{i}-{uuid4().hex[:5]}", f"Gate 6 Campus {i}")

        # Verify content_tsv is STORED ('s'), not VIRTUAL ('v')
        async with rls_transaction(campus_id=campuses[3], session_factory=factory) as s:
            attgen = (
                await s.execute(
                    text(
                        """
                        SELECT a.attgenerated::text
                        FROM pg_attribute a
                        JOIN pg_class c ON c.oid = a.attrelid
                        JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE n.nspname = 'forge_pulse'
                          AND c.relname = 'ai_embeddings'
                          AND a.attname = 'content_tsv'
                        """
                    )
                )
            ).scalar_one()
            assert attgen == "s"

        # Bulk-seed 10,000 rows: 9,950 in campuses 0..2, 50 in campus 3 (target)
        batch_plan: list[tuple[UUID, int, int]] = [
            (campuses[0], 3350, 0),
            (campuses[1], 3300, 1),
            (campuses[2], 3300, 2),
            (campuses[3], 50, 0),
        ]

        insert_sql = text(
            """
            INSERT INTO forge_pulse.ai_embeddings (
                campus_id, source_type, source_id, section_title, content_text, embedding
            )
            VALUES (
                :cid, 'ORDINANCE', :sid, :title, :body, CAST(:vec AS halfvec)
            )
            """
        )
        source_stub = uuid4()
        for cid, total_rows, cluster_offset in batch_plan:
            chunk_size = 500
            for start in range(0, total_rows, chunk_size):
                end = min(start + chunk_size, total_rows)
                payload = [
                    {
                        "cid": cid,
                        "sid": source_stub,
                        "title": f"Ordinance Section {j}",
                        "body": f"Attendance ordinance rule {j} requires minimum 75 percent.",
                        "vec": _format_halfvec(j + 100_000 * cluster_offset, cluster_offset),
                    }
                    for j in range(start, end)
                ]
                async with rls_transaction(campus_id=cid, session_factory=factory) as s:
                    await s.execute(insert_sql, payload)

        migrator_conn = await asyncpg.connect(
            settings.migrator_database_url.replace("postgresql+asyncpg://", "postgresql://")
        )
        try:
            await migrator_conn.execute("ANALYZE forge_pulse.ai_embeddings")
        finally:
            await migrator_conn.close()

        query_vec = _format_halfvec(1, 0)
        async with rls_transaction(campus_id=campuses[3], session_factory=factory) as s:
            await s.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))

            plan_rows = (
                await s.execute(
                    text(
                        """
                        EXPLAIN (ANALYZE, FORMAT TEXT)
                        SELECT id, campus_id
                        FROM forge_pulse.ai_embeddings
                        ORDER BY embedding <=> CAST(:qvec AS halfvec)
                        LIMIT 10
                        """
                    ),
                    {"qvec": query_vec},
                )
            ).all()
            plan_text = "\n".join(str(r[0]) for r in plan_rows)
            assert "ix_ai_embeddings_hnsw" in plan_text or "Index Scan" in plan_text, plan_text

            matches = (
                await s.execute(
                    text(
                        """
                        SELECT id, campus_id
                        FROM forge_pulse.ai_embeddings
                        ORDER BY embedding <=> CAST(:qvec AS halfvec)
                        LIMIT 10
                        """
                    ),
                    {"qvec": query_vec},
                )
            ).all()
            assert len(matches) == 10
            assert all(row[1] == campuses[3] for row in matches)

            # Verify STORED FTS index query works cleanly
            fts_count = (
                await s.execute(
                    text(
                        """
                        SELECT count(*)
                        FROM forge_pulse.ai_embeddings
                        WHERE content_tsv @@ plainto_tsquery('english', 'attendance ordinance')
                        """
                    )
                )
            ).scalar_one()
            assert fts_count == 50
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_gate_7_valkey_native_atomic_commands() -> None:
    """Gate 7: Verify Valkey 9.2 native SET NX PX, DELIFEQ, and HEXPIRE per-field TTL."""
    valkey = ValkeyClient.from_url(settings.valkey_url)
    nonce_key = f"qr:nonce:test:{uuid4().hex}"
    user_id = f"gate7-{uuid4().hex}"
    try:
        # 1. SET NX PX 12000 + DELIFEQ wrong/match
        acquired = await valkey.acquire_qr_nonce(nonce_key, "val", ttl_ms=12_000)
        assert acquired is True
        assert await valkey.acquire_qr_nonce(nonce_key, "val", ttl_ms=12_000) is False

        assert await valkey.del_if_eq(nonce_key, "wrong") == 0
        assert await valkey.raw.get(nonce_key) == "val"

        assert await valkey.del_if_eq(nonce_key, "val") == 1
        assert await valkey.raw.get(nonce_key) is None

        # 2. HEXPIRE expires single device field without deleting sibling devices
        refresh_key = valkey.refresh_hash_key(user_id)
        await valkey.raw.hset(
            refresh_key,
            mapping={"dev_expiring": "hash_a", "dev_sibling": "hash_b"},
        )
        res = await valkey.hexpire(refresh_key, 1, ["dev_expiring"])
        assert res == [1]

        await asyncio.sleep(1.3)
        assert await valkey.raw.hget(refresh_key, "dev_expiring") is None
        assert await valkey.raw.hget(refresh_key, "dev_sibling") == "hash_b"
    finally:
        await valkey.raw.delete(nonce_key, valkey.refresh_hash_key(user_id))
        await valkey.close()
