"""007 Immutable audit ledger hypertable + trigger and zero-FK air-gapped anon_vault.

Revision ID: 007_audit_immutability_and_anon_vault
Revises: 006_forge_pulse_pgvector_and_rooms
Create Date: 2026-12-07
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "007"
down_revision: str | Sequence[str] | None = "006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    statements = [
        """
        CREATE TABLE audit.events (
            id            uuid NOT NULL DEFAULT uuidv7(),
            campus_id     uuid NOT NULL,
            actor_user_id uuid,
            action_code   text NOT NULL,
            target_table  text NOT NULL,
            target_id     uuid NOT NULL,
            before_state  jsonb,
            after_state   jsonb,
            ip_hash       text,
            occurred_at   timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (id, occurred_at)
        );
        """,
        """
        SELECT create_hypertable(
            'audit.events',
            by_range('occurred_at', INTERVAL '30 days'),
            if_not_exists => TRUE
        );
        """,
        """
        CREATE INDEX ix_audit_events_campus_occurred
            ON audit.events (campus_id, occurred_at DESC);
        """,
        """
        CREATE OR REPLACE FUNCTION audit.block_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION
                'audit.events is strictly append-only; UPDATE and DELETE are prohibited.';
        END;
        $$;
        """,
        """
        CREATE TRIGGER trg_audit_immutable
            BEFORE UPDATE OR DELETE ON audit.events
            FOR EACH ROW EXECUTE FUNCTION audit.block_mutation();
        """,
        """
        CREATE TABLE anon_vault.spent_blind_tokens (
            token_sha256 text PRIMARY KEY,
            cycle_slug   text NOT NULL,
            spent_day    date NOT NULL DEFAULT CURRENT_DATE
        );
        """,
        """
        CREATE TABLE anon_vault.pulse_submissions (
            id               uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_code      text NOT NULL,
            category         text NOT NULL CHECK (
                category IN ('ACADEMICS', 'INFRA', 'HOSTEL_MESS', 'CULTURE', 'SAFETY')
            ),
            body_text        text NOT NULL,
            upvote_count     integer NOT NULL DEFAULT 0,
            published_bucket timestamptz NOT NULL
        );
        """,
        """
        CREATE INDEX ix_anon_pulse_submissions_campus_bucket
            ON anon_vault.pulse_submissions (campus_code, published_bucket DESC);
        """,
    ]
    for stmt in statements:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in (
        "DROP TABLE IF EXISTS anon_vault.pulse_submissions;",
        "DROP TABLE IF EXISTS anon_vault.spent_blind_tokens;",
        "DROP TRIGGER IF EXISTS trg_audit_immutable ON audit.events;",
        "DROP FUNCTION IF EXISTS audit.block_mutation();",
        "DROP TABLE IF EXISTS audit.events;",
    ):
        op.execute(stmt)
