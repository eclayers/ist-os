"""006 Forge/Pulse (halfvec HNSW + STORED FTS) and Live Rooms schemas.

Revision ID: 006_forge_pulse_pgvector_and_rooms
Revises: 005_arena_venues_dags_and_ops_sla
Create Date: 2026-12-07
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "006"
down_revision: str | Sequence[str] | None = "005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    statements = [
        """
        CREATE TABLE forge_pulse.repositories (
            id                uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id         uuid NOT NULL REFERENCES identity.campuses(id),
            forgejo_repo_id   bigint UNIQUE NOT NULL,
            owner_user_id     uuid REFERENCES identity.users(id),
            course_id         uuid REFERENCES academics.courses(id),
            repo_full_name    text UNIQUE NOT NULL,
            visibility        text NOT NULL CHECK (
                visibility IN ('PRIVATE', 'CAMPUS', 'CROSS_CAMPUS', 'PUBLIC_MIRROR')
            ),
            github_mirror_url text,
            latest_ci_status  text CHECK (latest_ci_status IN ('PENDING', 'PASSED', 'FAILED')),
            ci_score_pct      numeric(5,2),
            updated_at        timestamptz NOT NULL DEFAULT now()
        );
        """,
        """
        CREATE INDEX ix_forge_repositories_campus_owner
            ON forge_pulse.repositories (campus_id, owner_user_id);
        """,
        """
        CREATE TABLE forge_pulse.pow_artifacts (
            id                uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id         uuid NOT NULL REFERENCES identity.campuses(id),
            user_id           uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
            artifact_type     text NOT NULL CHECK (
                artifact_type IN (
                    'FORGE_COMMIT_BATCH',
                    'CI_ASSIGNMENT_PASS',
                    'HACKATHON_AWARD',
                    'CERTIFICATION',
                    'SHIPPED_PROJECT'
                )
            ),
            source_ref_id     text NOT NULL,
            title             text NOT NULL,
            skills_extracted  text[] NOT NULL DEFAULT '{}',
            recruiter_visible boolean NOT NULL DEFAULT true,
            verified_at       timestamptz NOT NULL DEFAULT now()
        );
        """,
        """
        CREATE INDEX ix_forge_pow_artifacts_campus_user
            ON forge_pulse.pow_artifacts (campus_id, user_id);
        """,
        """
        CREATE TABLE forge_pulse.guilds (
            id             uuid PRIMARY KEY DEFAULT uuidv7(),
            slug           text UNIQUE NOT NULL,
            name           text NOT NULL,
            description    text NOT NULL,
            forge_org_slug text,
            created_by     uuid NOT NULL REFERENCES identity.users(id),
            created_at     timestamptz NOT NULL DEFAULT now()
        );
        """,
        """
        CREATE TABLE forge_pulse.pulse_posts (
            id               uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id        uuid NOT NULL REFERENCES identity.campuses(id),
            author_id        uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
            guild_id         uuid REFERENCES forge_pulse.guilds(id),
            post_type        text NOT NULL CHECK (
                post_type IN ('SHIPPED', 'TEARDOWN_TIL', 'LOOKING_FOR_BUILDERS', 'CAMPUS_CULTURE')
            ),
            title            text NOT NULL,
            body_md          text NOT NULL,
            linked_repo_id   uuid REFERENCES forge_pulse.repositories(id),
            lfb_roles_needed text[] NOT NULL DEFAULT '{}',
            is_academic_safe boolean NOT NULL DEFAULT false,
            created_at       timestamptz NOT NULL DEFAULT now()
        );
        """,
        """
        CREATE INDEX ix_pulse_posts_campus_created
            ON forge_pulse.pulse_posts (campus_id, created_at DESC);
        """,
        """
        CREATE TABLE forge_pulse.ai_embeddings (
            id            uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id     uuid REFERENCES identity.campuses(id),
            source_type   text NOT NULL CHECK (
                source_type IN ('ORDINANCE', 'SYLLABUS', 'POW_PROFILE', 'GUILD', 'PULSE_POST')
            ),
            source_id     uuid NOT NULL,
            section_title text NOT NULL DEFAULT '',
            content_text  text NOT NULL,
            content_tsv   tsvector GENERATED ALWAYS AS (
                to_tsvector('english', coalesce(section_title, '') || ' ' || content_text)
            ) STORED,
            embedding     halfvec(1536) NOT NULL,
            metadata      jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at    timestamptz NOT NULL DEFAULT now()
        );
        """,
        "CREATE INDEX ix_ai_embeddings_campus ON forge_pulse.ai_embeddings (campus_id);",
        "CREATE INDEX ix_ai_embeddings_tsv ON forge_pulse.ai_embeddings USING gin (content_tsv);",
        """
        CREATE INDEX ix_ai_embeddings_hnsw
            ON forge_pulse.ai_embeddings
            USING hnsw (embedding halfvec_cosine_ops)
            WITH (m = 16, ef_construction = 64);
        """,
        """
        CREATE TABLE live_rooms.rooms (
            id                uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id         uuid NOT NULL REFERENCES identity.campuses(id),
            host_user_id      uuid NOT NULL REFERENCES identity.users(id),
            guild_id          uuid REFERENCES forge_pulse.guilds(id),
            slug              text UNIQUE NOT NULL,
            title             text NOT NULL,
            active_mode       text NOT NULL DEFAULT 'BUILD' CHECK (
                active_mode IN ('BUILD', 'KARAOKE_JAM', 'GAMING', 'STUDY_LIBRARY')
            ),
            is_cross_campus   boolean NOT NULL DEFAULT false,
            livekit_room_name text UNIQUE NOT NULL,
            is_active         boolean NOT NULL DEFAULT true,
            created_at        timestamptz NOT NULL DEFAULT now()
        );
        """,
        "CREATE INDEX ix_live_rooms_campus_active ON live_rooms.rooms (campus_id, is_active);",
        """
        CREATE TABLE live_rooms.yjs_snapshots (
            id           uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id    uuid NOT NULL REFERENCES identity.campuses(id),
            room_id      uuid UNIQUE NOT NULL REFERENCES live_rooms.rooms(id) ON DELETE CASCADE,
            state_vector bytea NOT NULL,
            updated_at   timestamptz NOT NULL DEFAULT now()
        );
        """,
        """
        CREATE INDEX ix_live_rooms_yjs_campus_room
            ON live_rooms.yjs_snapshots (campus_id, room_id);
        """,
    ]
    for stmt in statements:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in (
        "DROP TABLE IF EXISTS live_rooms.yjs_snapshots;",
        "DROP TABLE IF EXISTS live_rooms.rooms;",
        "DROP TABLE IF EXISTS forge_pulse.ai_embeddings;",
        "DROP TABLE IF EXISTS forge_pulse.pulse_posts;",
        "DROP TABLE IF EXISTS forge_pulse.guilds;",
        "DROP TABLE IF EXISTS forge_pulse.pow_artifacts;",
        "DROP TABLE IF EXISTS forge_pulse.repositories;",
    ):
        op.execute(stmt)
