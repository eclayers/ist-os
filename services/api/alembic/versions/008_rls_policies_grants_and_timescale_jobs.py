"""008 FORCE RLS tiers, least-privilege role grants, MV security barrier, and TimescaleDB jobs.

Revision ID: 008_rls_policies_grants_and_timescale_jobs
Revises: 007_audit_immutability_and_anon_vault
Create Date: 2026-12-07
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "008"
down_revision: str | Sequence[str] | None = "007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Standard campus-scoped tenant tables: ENABLE + FORCE ROW LEVEL SECURITY
    op.execute(
        """
        DO $$
        DECLARE
            tbl text;
            campus_tables text[] := ARRAY[
                'identity.users',
                'identity.parental_consents',
                'identity.passkeys',
                'identity.bound_devices',
                'identity.jit_role_grants',
                'academics.cohorts',
                'academics.student_batches',
                'academics.batch_memberships',
                'academics.courses',
                'academics.timetable_slots',
                'attendance.sessions',
                'attendance.records',
                'attendance.scan_telemetry',
                'attendance.exemption_requests',
                'arena_events.venues',
                'arena_events.events',
                'arena_events.venue_bookings',
                'arena_events.approval_nodes',
                'arena_events.event_passes',
                'ops_sla.broadcasts',
                'ops_sla.broadcast_responses',
                'ops_sla.tickets',
                'ops_sla.temporal_outbox',
                'forge_pulse.repositories',
                'forge_pulse.pow_artifacts',
                'forge_pulse.pulse_posts',
                'live_rooms.yjs_snapshots'
            ];
        BEGIN
            FOREACH tbl IN ARRAY campus_tables LOOP
                EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
                EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
                EXECUTE format('DROP POLICY IF EXISTS p_tenant_select ON %s', tbl);
                EXECUTE format(
                    'CREATE POLICY p_tenant_select ON %s FOR SELECT '
                    'USING (campus_id = identity.ctx_campus_id() '
                    '   OR (identity.ctx_is_cross_campus() '
                    '       AND identity.ctx_campus_id() IS NOT NULL))',
                    tbl
                );
                EXECUTE format('DROP POLICY IF EXISTS p_tenant_insert ON %s', tbl);
                EXECUTE format(
                    'CREATE POLICY p_tenant_insert ON %s FOR INSERT '
                    'WITH CHECK (campus_id = identity.ctx_campus_id())',
                    tbl
                );
                EXECUTE format('DROP POLICY IF EXISTS p_tenant_update ON %s', tbl);
                EXECUTE format(
                    'CREATE POLICY p_tenant_update ON %s FOR UPDATE '
                    'USING (campus_id = identity.ctx_campus_id()) '
                    'WITH CHECK (campus_id = identity.ctx_campus_id())',
                    tbl
                );
                EXECUTE format('DROP POLICY IF EXISTS p_tenant_delete ON %s', tbl);
                EXECUTE format(
                    'CREATE POLICY p_tenant_delete ON %s FOR DELETE '
                    'USING (campus_id = identity.ctx_campus_id())',
                    tbl
                );
            END LOOP;
        END
        $$;
        """
    )

    # 2. Tiered RLS policies & 3. Grants & 4. TimescaleDB native jobs
    statements = [
        "ALTER TABLE forge_pulse.ai_embeddings ENABLE ROW LEVEL SECURITY;",
        "ALTER TABLE forge_pulse.ai_embeddings FORCE ROW LEVEL SECURITY;",
        """
        CREATE POLICY p_embeddings_select ON forge_pulse.ai_embeddings FOR SELECT
            USING (
                (campus_id IS NULL AND identity.ctx_campus_id() IS NOT NULL)
                OR campus_id = identity.ctx_campus_id()
                OR (identity.ctx_is_cross_campus() AND identity.ctx_campus_id() IS NOT NULL)
            );
        """,
        """
        CREATE POLICY p_embeddings_insert ON forge_pulse.ai_embeddings FOR INSERT
            WITH CHECK (campus_id = identity.ctx_campus_id());
        """,
        """
        CREATE POLICY p_embeddings_update ON forge_pulse.ai_embeddings FOR UPDATE
            USING (campus_id = identity.ctx_campus_id())
            WITH CHECK (campus_id = identity.ctx_campus_id());
        """,
        """
        CREATE POLICY p_embeddings_delete ON forge_pulse.ai_embeddings FOR DELETE
            USING (campus_id = identity.ctx_campus_id());
        """,
        "ALTER TABLE identity.campuses ENABLE ROW LEVEL SECURITY;",
        "ALTER TABLE identity.campuses FORCE ROW LEVEL SECURITY;",
        """
        CREATE POLICY p_campuses_select ON identity.campuses FOR SELECT
            USING (
                id = identity.ctx_campus_id()
                OR (identity.ctx_is_cross_campus() AND identity.ctx_campus_id() IS NOT NULL)
            );
        """,
        """
        CREATE POLICY p_campuses_write ON identity.campuses FOR ALL
            USING (id = identity.ctx_campus_id())
            WITH CHECK (id = identity.ctx_campus_id());
        """,
        "ALTER TABLE forge_pulse.guilds ENABLE ROW LEVEL SECURITY;",
        "ALTER TABLE forge_pulse.guilds FORCE ROW LEVEL SECURITY;",
        """
        CREATE POLICY p_guilds_select ON forge_pulse.guilds FOR SELECT
            USING (identity.ctx_campus_id() IS NOT NULL);
        """,
        """
        CREATE POLICY p_guilds_insert ON forge_pulse.guilds FOR INSERT
            WITH CHECK (
                identity.ctx_campus_id() IS NOT NULL
                AND (identity.ctx_user_id() IS NULL OR created_by = identity.ctx_user_id())
            );
        """,
        """
        CREATE POLICY p_guilds_update ON forge_pulse.guilds FOR UPDATE
            USING (
                identity.ctx_campus_id() IS NOT NULL
                AND (identity.ctx_user_id() IS NULL OR created_by = identity.ctx_user_id())
            )
            WITH CHECK (
                identity.ctx_campus_id() IS NOT NULL
                AND (identity.ctx_user_id() IS NULL OR created_by = identity.ctx_user_id())
            );
        """,
        """
        CREATE POLICY p_guilds_delete ON forge_pulse.guilds FOR DELETE
            USING (
                identity.ctx_campus_id() IS NOT NULL
                AND (identity.ctx_user_id() IS NULL OR created_by = identity.ctx_user_id())
            );
        """,
        "ALTER TABLE live_rooms.rooms ENABLE ROW LEVEL SECURITY;",
        "ALTER TABLE live_rooms.rooms FORCE ROW LEVEL SECURITY;",
        """
        CREATE POLICY p_rooms_select ON live_rooms.rooms FOR SELECT
            USING (
                campus_id = identity.ctx_campus_id()
                OR ((is_cross_campus = true OR identity.ctx_is_cross_campus())
                    AND identity.ctx_campus_id() IS NOT NULL)
            );
        """,
        """
        CREATE POLICY p_rooms_insert ON live_rooms.rooms FOR INSERT
            WITH CHECK (campus_id = identity.ctx_campus_id());
        """,
        """
        CREATE POLICY p_rooms_update ON live_rooms.rooms FOR UPDATE
            USING (
                campus_id = identity.ctx_campus_id()
                AND (identity.ctx_user_id() IS NULL OR host_user_id = identity.ctx_user_id())
            )
            WITH CHECK (campus_id = identity.ctx_campus_id());
        """,
        """
        CREATE POLICY p_rooms_delete ON live_rooms.rooms FOR DELETE
            USING (
                campus_id = identity.ctx_campus_id()
                AND (identity.ctx_user_id() IS NULL OR host_user_id = identity.ctx_user_id())
            );
        """,
        "ALTER TABLE audit.events ENABLE ROW LEVEL SECURITY;",
        "ALTER TABLE audit.events FORCE ROW LEVEL SECURITY;",
        """
        CREATE POLICY p_audit_select ON audit.events FOR SELECT
            USING (
                campus_id = identity.ctx_campus_id()
                OR (identity.ctx_is_cross_campus() AND identity.ctx_campus_id() IS NOT NULL)
            );
        """,
        """
        CREATE POLICY p_audit_insert ON audit.events FOR INSERT
            WITH CHECK (campus_id = identity.ctx_campus_id());
        """,
        """
        CREATE POLICY p_audit_update_trigger_guard ON audit.events FOR UPDATE
            USING (campus_id = identity.ctx_campus_id());
        """,
        """
        CREATE POLICY p_audit_delete_trigger_guard ON audit.events FOR DELETE
            USING (campus_id = identity.ctx_campus_id());
        """,
        """
        REVOKE ALL ON SCHEMA
            identity, academics, attendance, arena_events, ops_sla,
            forge_pulse, live_rooms, audit, anon_vault
        FROM PUBLIC;
        """,
        """
        GRANT USAGE ON SCHEMA
            identity, academics, attendance, arena_events, ops_sla,
            forge_pulse, live_rooms, audit
        TO ist_app_rw;
        """,
        """
        GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA
            identity, academics, attendance, arena_events, ops_sla, forge_pulse, live_rooms
        TO ist_app_rw;
        """,
        """
        REVOKE ALL ON attendance.student_course_standing_mv
            FROM PUBLIC, ist_app_rw, ist_anon_writer;
        """,
        "GRANT SELECT ON attendance.student_course_standing TO ist_app_rw;",
        "REVOKE ALL ON audit.events FROM ist_app_rw;",
        "GRANT SELECT, INSERT ON audit.events TO ist_app_rw;",
        "GRANT EXECUTE ON FUNCTION identity.ctx_campus_id() TO ist_app_rw, ist_analytics_ro;",
        "GRANT EXECUTE ON FUNCTION identity.ctx_user_id() TO ist_app_rw, ist_analytics_ro;",
        "GRANT EXECUTE ON FUNCTION identity.ctx_is_cross_campus() TO ist_app_rw, ist_analytics_ro;",
        """
        REVOKE ALL ON SCHEMA
            identity, academics, attendance, arena_events, ops_sla,
            forge_pulse, live_rooms, audit
        FROM ist_anon_writer;
        """,
        "GRANT USAGE ON SCHEMA anon_vault TO ist_anon_writer;",
        "GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA anon_vault TO ist_anon_writer;",
        """
        GRANT USAGE ON SCHEMA
            identity, academics, attendance, arena_events, ops_sla,
            forge_pulse, live_rooms, audit, anon_vault
        TO ist_analytics_ro;
        """,
        """
        GRANT SELECT ON ALL TABLES IN SCHEMA
            identity, academics, attendance, arena_events, ops_sla,
            forge_pulse, live_rooms, audit
        TO ist_analytics_ro;
        """,
        "REVOKE ALL ON attendance.student_course_standing_mv FROM ist_analytics_ro;",
        "GRANT SELECT ON attendance.student_course_standing TO ist_analytics_ro;",
        "GRANT SELECT ON anon_vault.pulse_submissions TO ist_analytics_ro;",
        """
        CREATE OR REPLACE PROCEDURE identity.job_rollover_minors(job_id integer, config jsonb)
        LANGUAGE plpgsql AS $$
        BEGIN
            UPDATE identity.users
            SET is_minor = false
            WHERE is_minor = true
              AND date_of_birth <= (CURRENT_DATE - INTERVAL '18 years');
        END;
        $$;
        """,
        """
        CREATE OR REPLACE PROCEDURE attendance.job_refresh_safe_bunk_mv(
            job_id integer, config jsonb
        )
        LANGUAGE plpgsql AS $$
        BEGIN
            REFRESH MATERIALIZED VIEW CONCURRENTLY attendance.student_course_standing_mv;
        END;
        $$;
        """,
        """
        CREATE OR REPLACE PROCEDURE attendance.job_purge_expired_medical_keys(
            job_id integer, config jsonb
        )
        LANGUAGE plpgsql AS $$
        BEGIN
            UPDATE attendance.exemption_requests er
            SET s3_object_key = NULL
            FROM identity.campuses c
            WHERE er.campus_id = c.id
              AND er.exemption_type = 'MEDICAL_LEAVE'
              AND er.s3_object_key IS NOT NULL
              AND er.created_at < now() - make_interval(days => c.medical_doc_retention_days);
        END;
        $$;
        """,
        """
        SELECT add_job(
            'identity.job_rollover_minors',
            INTERVAL '1 day',
            initial_start => now() + INTERVAL '1 hour'
        );
        """,
        """
        SELECT add_job(
            'attendance.job_refresh_safe_bunk_mv',
            INTERVAL '15 minutes',
            initial_start => now() + INTERVAL '15 minutes'
        );
        """,
        """
        SELECT add_job(
            'attendance.job_purge_expired_medical_keys',
            INTERVAL '1 day',
            initial_start => now() + INTERVAL '2 hours'
        );
        """,
    ]
    for stmt in statements:
        op.execute(stmt)


def downgrade() -> None:
    op.execute(
        """
        DO $$
        DECLARE
            r record;
        BEGIN
            FOR r IN
                SELECT job_id
                FROM timescaledb_information.jobs
                WHERE (proc_schema = 'identity' AND proc_name = 'job_rollover_minors')
                   OR (proc_schema = 'attendance' AND proc_name IN (
                       'job_refresh_safe_bunk_mv',
                       'job_purge_expired_medical_keys'
                   ))
            LOOP
                PERFORM delete_job(r.job_id);
            END LOOP;
        END
        $$;
        """
    )

    for stmt in (
        "DROP PROCEDURE IF EXISTS attendance.job_purge_expired_medical_keys(integer, jsonb);",
        "DROP PROCEDURE IF EXISTS attendance.job_refresh_safe_bunk_mv(integer, jsonb);",
        "DROP PROCEDURE IF EXISTS identity.job_rollover_minors(integer, jsonb);",
        "DROP POLICY IF EXISTS p_audit_delete_trigger_guard ON audit.events;",
        "DROP POLICY IF EXISTS p_audit_update_trigger_guard ON audit.events;",
        "DROP POLICY IF EXISTS p_audit_insert ON audit.events;",
        "DROP POLICY IF EXISTS p_audit_select ON audit.events;",
        "ALTER TABLE audit.events NO FORCE ROW LEVEL SECURITY;",
        "ALTER TABLE audit.events DISABLE ROW LEVEL SECURITY;",
        "DROP POLICY IF EXISTS p_rooms_delete ON live_rooms.rooms;",
        "DROP POLICY IF EXISTS p_rooms_update ON live_rooms.rooms;",
        "DROP POLICY IF EXISTS p_rooms_insert ON live_rooms.rooms;",
        "DROP POLICY IF EXISTS p_rooms_select ON live_rooms.rooms;",
        "ALTER TABLE live_rooms.rooms NO FORCE ROW LEVEL SECURITY;",
        "ALTER TABLE live_rooms.rooms DISABLE ROW LEVEL SECURITY;",
        "DROP POLICY IF EXISTS p_guilds_delete ON forge_pulse.guilds;",
        "DROP POLICY IF EXISTS p_guilds_update ON forge_pulse.guilds;",
        "DROP POLICY IF EXISTS p_guilds_insert ON forge_pulse.guilds;",
        "DROP POLICY IF EXISTS p_guilds_select ON forge_pulse.guilds;",
        "ALTER TABLE forge_pulse.guilds NO FORCE ROW LEVEL SECURITY;",
        "ALTER TABLE forge_pulse.guilds DISABLE ROW LEVEL SECURITY;",
        "DROP POLICY IF EXISTS p_campuses_write ON identity.campuses;",
        "DROP POLICY IF EXISTS p_campuses_select ON identity.campuses;",
        "ALTER TABLE identity.campuses NO FORCE ROW LEVEL SECURITY;",
        "ALTER TABLE identity.campuses DISABLE ROW LEVEL SECURITY;",
        "DROP POLICY IF EXISTS p_embeddings_delete ON forge_pulse.ai_embeddings;",
        "DROP POLICY IF EXISTS p_embeddings_update ON forge_pulse.ai_embeddings;",
        "DROP POLICY IF EXISTS p_embeddings_insert ON forge_pulse.ai_embeddings;",
        "DROP POLICY IF EXISTS p_embeddings_select ON forge_pulse.ai_embeddings;",
        "ALTER TABLE forge_pulse.ai_embeddings NO FORCE ROW LEVEL SECURITY;",
        "ALTER TABLE forge_pulse.ai_embeddings DISABLE ROW LEVEL SECURITY;",
    ):
        op.execute(stmt)

    op.execute(
        """
        DO $$
        DECLARE
            tbl text;
            campus_tables text[] := ARRAY[
                'identity.users',
                'identity.parental_consents',
                'identity.passkeys',
                'identity.bound_devices',
                'identity.jit_role_grants',
                'academics.cohorts',
                'academics.student_batches',
                'academics.batch_memberships',
                'academics.courses',
                'academics.timetable_slots',
                'attendance.sessions',
                'attendance.records',
                'attendance.scan_telemetry',
                'attendance.exemption_requests',
                'arena_events.venues',
                'arena_events.events',
                'arena_events.venue_bookings',
                'arena_events.approval_nodes',
                'arena_events.event_passes',
                'ops_sla.broadcasts',
                'ops_sla.broadcast_responses',
                'ops_sla.tickets',
                'ops_sla.temporal_outbox',
                'forge_pulse.repositories',
                'forge_pulse.pow_artifacts',
                'forge_pulse.pulse_posts',
                'live_rooms.yjs_snapshots'
            ];
        BEGIN
            FOREACH tbl IN ARRAY campus_tables LOOP
                EXECUTE format('DROP POLICY IF EXISTS p_tenant_delete ON %s', tbl);
                EXECUTE format('DROP POLICY IF EXISTS p_tenant_update ON %s', tbl);
                EXECUTE format('DROP POLICY IF EXISTS p_tenant_insert ON %s', tbl);
                EXECUTE format('DROP POLICY IF EXISTS p_tenant_select ON %s', tbl);
                EXECUTE format('ALTER TABLE %s NO FORCE ROW LEVEL SECURITY', tbl);
                EXECUTE format('ALTER TABLE %s DISABLE ROW LEVEL SECURITY', tbl);
            END LOOP;
        END
        $$;
        """
    )
