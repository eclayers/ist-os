"""001 Extensions assertion, role verification, 9 logical schemas, and RLS context helpers.

Revision ID: 001_extensions_roles_and_rls_helpers
Revises:
Create Date: 2026-12-07
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        DECLARE
            v_vec_ver text;
            v_ts_ver  text;
            v_vec_parts int[];
            v_ts_parts  int[];
            v_role_count int;
            v_bypass_count int;
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'btree_gist') THEN
                RAISE EXCEPTION 'Required extension btree_gist is missing.';
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm') THEN
                RAISE EXCEPTION 'Required extension pg_trgm is missing.';
            END IF;
            IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_cron') THEN
                RAISE EXCEPTION 'pg_cron is prohibited; use TimescaleDB native add_job().';
            END IF;

            SELECT extversion INTO v_vec_ver FROM pg_extension WHERE extname = 'vector';
            IF v_vec_ver IS NULL THEN
                RAISE EXCEPTION 'Required extension vector (pgvector) is missing.';
            END IF;
            v_vec_parts := string_to_array(split_part(v_vec_ver, '-', 1), '.')::int[];
            IF (v_vec_parts[1], v_vec_parts[2], COALESCE(v_vec_parts[3], 0)) < (0, 8, 7) THEN
                RAISE EXCEPTION 'pgvector version % is below required 0.8.7.', v_vec_ver;
            END IF;

            SELECT extversion INTO v_ts_ver FROM pg_extension WHERE extname = 'timescaledb';
            IF v_ts_ver IS NULL THEN
                RAISE EXCEPTION 'Required extension timescaledb is missing.';
            END IF;
            v_ts_parts := string_to_array(split_part(v_ts_ver, '-', 1), '.')::int[];
            IF (v_ts_parts[1], v_ts_parts[2], COALESCE(v_ts_parts[3], 0)) < (2, 32, 2) THEN
                RAISE EXCEPTION 'timescaledb version % is below required 2.32.2.', v_ts_ver;
            END IF;

            SELECT count(*) INTO v_role_count
            FROM pg_roles
            WHERE rolname IN ('ist_migrator', 'ist_app_rw', 'ist_anon_writer', 'ist_analytics_ro');
            IF v_role_count <> 4 THEN
                RAISE EXCEPTION
                    'All 4 IST OS roles must exist before migrations (found %).',
                    v_role_count;
            END IF;

            SELECT count(*) INTO v_bypass_count
            FROM pg_roles
            WHERE rolname IN ('ist_app_rw', 'ist_anon_writer', 'ist_analytics_ro')
              AND (rolsuper = true OR rolbypassrls = true);
            IF v_bypass_count > 0 THEN
                RAISE EXCEPTION
                    'Runtime/analytics roles must have rolsuper=false and rolbypassrls=false.';
            END IF;
        END
        $$;
        """
    )

    for schema in (
        "identity",
        "academics",
        "attendance",
        "arena_events",
        "ops_sla",
        "forge_pulse",
        "live_rooms",
        "audit",
        "anon_vault",
    ):
        op.execute(f"CREATE SCHEMA IF NOT EXISTS {schema};")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION identity.ctx_campus_id() RETURNS uuid
        LANGUAGE sql STABLE AS $$
            SELECT NULLIF(current_setting('app.campus_id', true), '')::uuid;
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION identity.ctx_user_id() RETURNS uuid
        LANGUAGE sql STABLE AS $$
            SELECT NULLIF(current_setting('app.user_id', true), '')::uuid;
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION identity.ctx_is_cross_campus() RETURNS boolean
        LANGUAGE sql STABLE AS $$
            SELECT COALESCE(NULLIF(current_setting('app.cross_campus', true), '')::boolean, false);
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS identity.ctx_is_cross_campus();")
    op.execute("DROP FUNCTION IF EXISTS identity.ctx_user_id();")
    op.execute("DROP FUNCTION IF EXISTS identity.ctx_campus_id();")
    for schema in (
        "anon_vault",
        "audit",
        "live_rooms",
        "forge_pulse",
        "ops_sla",
        "arena_events",
        "attendance",
        "academics",
        "identity",
    ):
        op.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
