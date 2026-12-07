"""009 Phase 4A Ecosystem tables, cross-campus Pulse/Repo RLS, and snapshot constraints.

Revision ID: 009
Revises: 008
Create Date: 2026-12-07
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "009"
down_revision: str | Sequence[str] | None = "008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    statements = [
        # 1. Verify / enforce UNIQUE (room_id) on live_rooms.yjs_snapshots (never fail 42P10)
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint c
                JOIN pg_class t ON t.oid = c.conrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(c.conkey)
                WHERE n.nspname = 'live_rooms'
                  AND t.relname = 'yjs_snapshots'
                  AND c.contype = 'u'
                  AND array_length(c.conkey, 1) = 1
                  AND a.attname = 'room_id'
            ) THEN
                ALTER TABLE live_rooms.yjs_snapshots
                    ADD CONSTRAINT uq_live_rooms_yjs_snapshots_room_id UNIQUE (room_id);
            END IF;
        END
        $$;
        """,
        # 2. Expand forge_pulse.repositories and forge_pulse.pulse_posts for Phase 4A
        """
        ALTER TABLE forge_pulse.repositories
            ADD COLUMN IF NOT EXISTS github_pat_enc text,
            ADD COLUMN IF NOT EXISTS default_branch text NOT NULL DEFAULT 'main',
            ADD COLUMN IF NOT EXISTS template_slug text,
            ADD COLUMN IF NOT EXISTS latest_commit_sha text;
        """,
        """
        ALTER TABLE forge_pulse.pulse_posts
            ADD COLUMN IF NOT EXISTS is_cross_campus boolean NOT NULL DEFAULT false,
            ADD COLUMN IF NOT EXISTS author_display_name text NOT NULL DEFAULT '',
            ADD COLUMN IF NOT EXISTS author_campus_code text NOT NULL DEFAULT '';
        """,
        """
        CREATE INDEX IF NOT EXISTS ix_pulse_posts_cross_campus_created
            ON forge_pulse.pulse_posts (is_cross_campus, created_at DESC);
        """,
        # 3. New Phase 4A tables with uuidv7() PKs
        """
        CREATE TABLE IF NOT EXISTS forge_pulse.guild_memberships (
            id        uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id uuid NOT NULL REFERENCES identity.campuses(id),
            guild_id  uuid NOT NULL REFERENCES forge_pulse.guilds(id) ON DELETE CASCADE,
            user_id   uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
            role      text NOT NULL DEFAULT 'MEMBER' CHECK (role IN ('MEMBER', 'LEAD')),
            joined_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (guild_id, user_id)
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS ix_guild_memberships_campus_user
            ON forge_pulse.guild_memberships (campus_id, user_id);
        """,
        """
        CREATE TABLE IF NOT EXISTS forge_pulse.forge_pr_rubrics (
            id               uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id        uuid NOT NULL REFERENCES identity.campuses(id),
            repository_id    uuid NOT NULL
                REFERENCES forge_pulse.repositories(id) ON DELETE CASCADE,
            pr_number        integer NOT NULL,
            reviewer_user_id uuid NOT NULL REFERENCES identity.users(id),
            student_user_id  uuid REFERENCES identity.users(id),
            rubric_score_pct numeric(5,2) NOT NULL
                CHECK (rubric_score_pct >= 0 AND rubric_score_pct <= 100),
            criteria_json    jsonb NOT NULL DEFAULT '{}'::jsonb,
            feedback_md      text NOT NULL DEFAULT '',
            pow_artifact_id  uuid REFERENCES forge_pulse.pow_artifacts(id),
            created_at       timestamptz NOT NULL DEFAULT now()
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS ix_forge_pr_rubrics_campus_repo
            ON forge_pulse.forge_pr_rubrics (campus_id, repository_id, pr_number);
        """,
        """
        CREATE TABLE IF NOT EXISTS live_rooms.karaoke_queue (
            id           uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id    uuid NOT NULL REFERENCES identity.campuses(id),
            room_id      uuid NOT NULL REFERENCES live_rooms.rooms(id) ON DELETE CASCADE,
            user_id      uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
            display_name text NOT NULL DEFAULT '',
            track_id     text NOT NULL,
            track_title  text NOT NULL,
            artist       text NOT NULL DEFAULT '',
            duration_ms  integer NOT NULL DEFAULT 180000 CHECK (duration_ms > 0),
            status       text NOT NULL DEFAULT 'QUEUED' CHECK (
                status IN ('QUEUED', 'ON_STAGE', 'DONE', 'SKIPPED')
            ),
            created_at   timestamptz NOT NULL DEFAULT now()
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS ix_karaoke_queue_room_status
            ON live_rooms.karaoke_queue (room_id, status, created_at ASC);
        """,
        # 4. ENABLE + FORCE RLS on new Phase 4A tables
        "ALTER TABLE forge_pulse.guild_memberships ENABLE ROW LEVEL SECURITY;",
        "ALTER TABLE forge_pulse.guild_memberships FORCE ROW LEVEL SECURITY;",
        """
        CREATE POLICY p_guild_memberships_select ON forge_pulse.guild_memberships FOR SELECT
            USING (identity.ctx_campus_id() IS NOT NULL);
        """,
        """
        CREATE POLICY p_guild_memberships_insert ON forge_pulse.guild_memberships FOR INSERT
            WITH CHECK (campus_id = identity.ctx_campus_id());
        """,
        """
        CREATE POLICY p_guild_memberships_update ON forge_pulse.guild_memberships FOR UPDATE
            USING (campus_id = identity.ctx_campus_id())
            WITH CHECK (campus_id = identity.ctx_campus_id());
        """,
        """
        CREATE POLICY p_guild_memberships_delete ON forge_pulse.guild_memberships FOR DELETE
            USING (campus_id = identity.ctx_campus_id());
        """,
        "ALTER TABLE forge_pulse.forge_pr_rubrics ENABLE ROW LEVEL SECURITY;",
        "ALTER TABLE forge_pulse.forge_pr_rubrics FORCE ROW LEVEL SECURITY;",
        """
        CREATE POLICY p_tenant_select ON forge_pulse.forge_pr_rubrics FOR SELECT
            USING (
                campus_id = identity.ctx_campus_id()
                OR (identity.ctx_is_cross_campus() AND identity.ctx_campus_id() IS NOT NULL)
            );
        """,
        """
        CREATE POLICY p_tenant_insert ON forge_pulse.forge_pr_rubrics FOR INSERT
            WITH CHECK (campus_id = identity.ctx_campus_id());
        """,
        """
        CREATE POLICY p_tenant_update ON forge_pulse.forge_pr_rubrics FOR UPDATE
            USING (campus_id = identity.ctx_campus_id())
            WITH CHECK (campus_id = identity.ctx_campus_id());
        """,
        """
        CREATE POLICY p_tenant_delete ON forge_pulse.forge_pr_rubrics FOR DELETE
            USING (campus_id = identity.ctx_campus_id());
        """,
        "ALTER TABLE live_rooms.karaoke_queue ENABLE ROW LEVEL SECURITY;",
        "ALTER TABLE live_rooms.karaoke_queue FORCE ROW LEVEL SECURITY;",
        """
        CREATE POLICY p_karaoke_queue_select ON live_rooms.karaoke_queue FOR SELECT
            USING (
                campus_id = identity.ctx_campus_id()
                OR (
                    identity.ctx_campus_id() IS NOT NULL
                    AND EXISTS (
                        SELECT 1 FROM live_rooms.rooms r
                        WHERE r.id = room_id AND r.is_cross_campus = true
                    )
                )
            );
        """,
        """
        CREATE POLICY p_karaoke_queue_insert ON live_rooms.karaoke_queue FOR INSERT
            WITH CHECK (campus_id = identity.ctx_campus_id());
        """,
        """
        CREATE POLICY p_karaoke_queue_update ON live_rooms.karaoke_queue FOR UPDATE
            USING (
                campus_id = identity.ctx_campus_id()
                OR (
                    identity.ctx_campus_id() IS NOT NULL
                    AND EXISTS (
                        SELECT 1 FROM live_rooms.rooms r
                        WHERE r.id = room_id AND r.is_cross_campus = true
                    )
                )
            )
            WITH CHECK (
                campus_id = identity.ctx_campus_id()
                OR (
                    identity.ctx_campus_id() IS NOT NULL
                    AND EXISTS (
                        SELECT 1 FROM live_rooms.rooms r
                        WHERE r.id = room_id AND r.is_cross_campus = true
                    )
                )
            );
        """,
        """
        CREATE POLICY p_karaoke_queue_delete ON live_rooms.karaoke_queue FOR DELETE
            USING (campus_id = identity.ctx_campus_id());
        """,
        # 5. Update SELECT policies for Cross-Campus Pulse, Repos & Matchmaking Embeddings
        "DROP POLICY IF EXISTS p_tenant_select ON forge_pulse.pulse_posts;",
        """
        CREATE POLICY p_tenant_select ON forge_pulse.pulse_posts FOR SELECT
            USING (
                campus_id = identity.ctx_campus_id()
                OR (is_cross_campus = true AND identity.ctx_campus_id() IS NOT NULL)
                OR (identity.ctx_is_cross_campus() AND identity.ctx_campus_id() IS NOT NULL)
            );
        """,
        "DROP POLICY IF EXISTS p_tenant_select ON forge_pulse.repositories;",
        """
        CREATE POLICY p_tenant_select ON forge_pulse.repositories FOR SELECT
            USING (
                campus_id = identity.ctx_campus_id()
                OR (
                    visibility IN ('CROSS_CAMPUS', 'PUBLIC_MIRROR')
                    AND identity.ctx_campus_id() IS NOT NULL
                )
                OR (identity.ctx_is_cross_campus() AND identity.ctx_campus_id() IS NOT NULL)
            );
        """,
        # 6. Grants for least-privilege runtime roles
        """
        GRANT SELECT, INSERT, UPDATE, DELETE
            ON ALL TABLES IN SCHEMA forge_pulse, live_rooms TO ist_app_rw;
        """,
        "GRANT SELECT ON ALL TABLES IN SCHEMA forge_pulse, live_rooms TO ist_analytics_ro;",
    ]
    for stmt in statements:
        op.execute(stmt)


def downgrade() -> None:
    statements = [
        "DROP POLICY IF EXISTS p_tenant_select ON forge_pulse.repositories;",
        """
        CREATE POLICY p_tenant_select ON forge_pulse.repositories FOR SELECT
            USING (
                campus_id = identity.ctx_campus_id()
                OR (identity.ctx_is_cross_campus() AND identity.ctx_campus_id() IS NOT NULL)
            );
        """,
        "DROP POLICY IF EXISTS p_tenant_select ON forge_pulse.pulse_posts;",
        """
        CREATE POLICY p_tenant_select ON forge_pulse.pulse_posts FOR SELECT
            USING (
                campus_id = identity.ctx_campus_id()
                OR (identity.ctx_is_cross_campus() AND identity.ctx_campus_id() IS NOT NULL)
            );
        """,
        "DROP TABLE IF EXISTS live_rooms.karaoke_queue;",
        "DROP TABLE IF EXISTS forge_pulse.forge_pr_rubrics;",
        "DROP TABLE IF EXISTS forge_pulse.guild_memberships;",
        "DROP INDEX IF EXISTS forge_pulse.ix_pulse_posts_cross_campus_created;",
        """
        ALTER TABLE forge_pulse.pulse_posts
            DROP COLUMN IF EXISTS author_campus_code,
            DROP COLUMN IF EXISTS author_display_name,
            DROP COLUMN IF EXISTS is_cross_campus;
        """,
        """
        ALTER TABLE forge_pulse.repositories
            DROP COLUMN IF EXISTS latest_commit_sha,
            DROP COLUMN IF EXISTS template_slug,
            DROP COLUMN IF EXISTS default_branch,
            DROP COLUMN IF EXISTS github_pat_enc;
        """,
    ]
    for stmt in statements:
        op.execute(stmt)
