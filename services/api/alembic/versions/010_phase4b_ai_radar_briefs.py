"""010 Phase 4B Ambient AI: ops_sla.radar_briefs + FORCE RLS + ist_analytics_ro grants.

Revision ID: 010
Revises: 009
Create Date: 2026-12-07
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "010"
down_revision: str | Sequence[str] | None = "009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    statements = [
        """
        CREATE TABLE IF NOT EXISTS ops_sla.radar_briefs (
            id                   uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id            uuid NOT NULL REFERENCES identity.campuses(id),
            brief_date           date NOT NULL,
            summary_points       jsonb NOT NULL DEFAULT '[]'::jsonb,
            detainment_alerts    jsonb NOT NULL DEFAULT '[]'::jsonb,
            sla_anomalies        jsonb NOT NULL DEFAULT '[]'::jsonb,
            venue_utilization    jsonb NOT NULL DEFAULT '[]'::jsonb,
            anon_pulse_themes    jsonb NOT NULL DEFAULT '[]'::jsonb,
            dpdp_minors_excluded integer NOT NULL DEFAULT 0 CHECK (dpdp_minors_excluded >= 0),
            exam_focus_suppressed boolean NOT NULL DEFAULT false,
            model_used           text NOT NULL,
            created_at           timestamptz NOT NULL DEFAULT now(),
            UNIQUE (campus_id, brief_date)
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS ix_ops_radar_briefs_campus_date
            ON ops_sla.radar_briefs (campus_id, brief_date DESC);
        """,
        "ALTER TABLE ops_sla.radar_briefs ENABLE ROW LEVEL SECURITY;",
        "ALTER TABLE ops_sla.radar_briefs FORCE ROW LEVEL SECURITY;",
        "DROP POLICY IF EXISTS p_tenant_select ON ops_sla.radar_briefs;",
        """
        CREATE POLICY p_tenant_select ON ops_sla.radar_briefs FOR SELECT
            USING (
                campus_id = identity.ctx_campus_id()
                OR (identity.ctx_is_cross_campus() AND identity.ctx_campus_id() IS NOT NULL)
            );
        """,
        "DROP POLICY IF EXISTS p_tenant_insert ON ops_sla.radar_briefs;",
        """
        CREATE POLICY p_tenant_insert ON ops_sla.radar_briefs FOR INSERT
            WITH CHECK (campus_id = identity.ctx_campus_id());
        """,
        "DROP POLICY IF EXISTS p_tenant_update ON ops_sla.radar_briefs;",
        """
        CREATE POLICY p_tenant_update ON ops_sla.radar_briefs FOR UPDATE
            USING (campus_id = identity.ctx_campus_id())
            WITH CHECK (campus_id = identity.ctx_campus_id());
        """,
        "DROP POLICY IF EXISTS p_tenant_delete ON ops_sla.radar_briefs;",
        """
        CREATE POLICY p_tenant_delete ON ops_sla.radar_briefs FOR DELETE
            USING (campus_id = identity.ctx_campus_id());
        """,
        # Runtime & analytics least-privilege grants
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ops_sla.radar_briefs TO ist_app_rw;",
        """
        GRANT USAGE ON SCHEMA
            identity, academics, attendance, ops_sla, arena_events, anon_vault
        TO ist_analytics_ro;
        """,
        """
        GRANT SELECT ON
            identity.campuses,
            identity.users,
            academics.courses,
            attendance.student_course_standing,
            ops_sla.tickets,
            ops_sla.radar_briefs,
            arena_events.venues,
            arena_events.venue_bookings,
            anon_vault.pulse_submissions
        TO ist_analytics_ro;
        """,
        # Explicitly keep raw materialized view revoked from runtime & analytics roles
        "REVOKE ALL ON attendance.student_course_standing_mv "
        "FROM PUBLIC, ist_app_rw, ist_analytics_ro;",
        # Explicitly keep ist_app_rw blocked from anon_vault air-gapped schema
        "REVOKE ALL ON SCHEMA anon_vault FROM ist_app_rw;",
        "REVOKE ALL ON ALL TABLES IN SCHEMA anon_vault FROM ist_app_rw;",
    ]
    for stmt in statements:
        op.execute(stmt)


def downgrade() -> None:
    statements = [
        "DROP POLICY IF EXISTS p_tenant_delete ON ops_sla.radar_briefs;",
        "DROP POLICY IF EXISTS p_tenant_update ON ops_sla.radar_briefs;",
        "DROP POLICY IF EXISTS p_tenant_insert ON ops_sla.radar_briefs;",
        "DROP POLICY IF EXISTS p_tenant_select ON ops_sla.radar_briefs;",
        "DROP TABLE IF EXISTS ops_sla.radar_briefs;",
    ]
    for stmt in statements:
        op.execute(stmt)
