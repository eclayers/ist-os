"""002 Identity schema: campuses, DPDP minor/guardian consent, passkeys, bound devices, JIT grants.

Revision ID: 002_identity_dpdp_and_jit_auth
Revises: 001_extensions_roles_and_rls_helpers
Create Date: 2026-12-07
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "002"
down_revision: str | Sequence[str] | None = "001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    statements = [
        """
        CREATE TYPE identity.role_tier AS ENUM (
            'STUDENT',
            'CR_LEAD',
            'FACULTY',
            'INDUSTRY_MENTOR',
            'CAMPUS_OPS',
            'HOD_DEAN',
            'EXEC_MANAGEMENT',
            'EXTERNAL_SCOPED'
        );
        """,
        "CREATE TYPE identity.workspace_lens AS ENUM ('DEFAULT', 'EXAM_FOCUS', 'BUILDER');",
        """
        CREATE TABLE identity.campuses (
            id                         uuid PRIMARY KEY DEFAULT uuidv7(),
            code                       text UNIQUE NOT NULL,
            name                       text NOT NULL,
            partner_univ               text,
            timezone                   text NOT NULL DEFAULT 'Asia/Kolkata',
            geofence_json              jsonb NOT NULL DEFAULT '{}'::jsonb,
            attendance_min_pct         numeric(5,2) NOT NULL DEFAULT 75.00,
            attendance_eval_mode       text NOT NULL DEFAULT 'PER_SUBJECT' CHECK (
                attendance_eval_mode IN ('PER_SUBJECT', 'AGGREGATE_AND_SUBJECT')
            ),
            condonation_band_min       numeric(5,2) NOT NULL DEFAULT 65.00,
            late_attendance_weight     numeric(3,2) NOT NULL DEFAULT 0.50,
            nisp_founder_relief        boolean NOT NULL DEFAULT false,
            event_finance_threshold    numeric(12,2) NOT NULL DEFAULT 10000.00,
            medical_doc_retention_days integer NOT NULL DEFAULT 180,
            created_at                 timestamptz NOT NULL DEFAULT now()
        );
        """,
        """
        CREATE TABLE identity.users (
            id                           uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id                    uuid NOT NULL REFERENCES identity.campuses(id),
            institutional_id             text NOT NULL,
            email                        text UNIQUE NOT NULL,
            full_name                    text NOT NULL,
            date_of_birth                date NOT NULL,
            is_minor                     boolean NOT NULL DEFAULT false,
            has_lawful_guardian          boolean NOT NULL DEFAULT false,
            behavioral_profiling_enabled boolean NOT NULL DEFAULT true,
            base_role                    identity.role_tier NOT NULL DEFAULT 'STUDENT',
            active_lens                  identity.workspace_lens NOT NULL DEFAULT 'DEFAULT',
            ui_preferences               jsonb NOT NULL DEFAULT '{}'::jsonb,
            is_active                    boolean NOT NULL DEFAULT true,
            created_at                   timestamptz NOT NULL DEFAULT now(),
            UNIQUE (campus_id, institutional_id),
            CONSTRAINT ck_users_minor_no_profiling
                CHECK (NOT (is_minor = true AND behavioral_profiling_enabled = true))
        );
        """,
        "CREATE INDEX ix_identity_users_campus_id ON identity.users (campus_id);",
        """
        CREATE TABLE identity.parental_consents (
            id                      uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id               uuid NOT NULL REFERENCES identity.campuses(id),
            student_user_id         uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
            guardian_full_name      text NOT NULL,
            guardian_contact_hash   text NOT NULL,
            consent_scope           text NOT NULL CHECK (
                consent_scope IN ('PULSE_SOCIAL', 'LIVE_ROOMS', 'ALL_NON_ACADEMIC')
            ),
            verification_method     text NOT NULL CHECK (
                verification_method IN ('DIGILOCKER_TOKEN', 'VERIFIED_ADULT_ACCOUNT')
            ),
            verification_token_hash text NOT NULL,
            granted_at              timestamptz NOT NULL DEFAULT now(),
            revoked_at              timestamptz,
            revoked_reason          text
        );
        """,
        """
        CREATE INDEX ix_identity_parental_consents_campus_student
            ON identity.parental_consents (campus_id, student_user_id)
            WHERE revoked_at IS NULL;
        """,
        """
        CREATE TABLE identity.passkeys (
            id            uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id     uuid NOT NULL REFERENCES identity.campuses(id),
            user_id       uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
            credential_id bytea UNIQUE NOT NULL,
            public_key    bytea NOT NULL,
            sign_count    bigint NOT NULL DEFAULT 0 CHECK (sign_count >= 0),
            aaguid        uuid,
            transports    text[] NOT NULL DEFAULT '{}',
            device_label  text,
            created_at    timestamptz NOT NULL DEFAULT now(),
            last_used_at  timestamptz
        );
        """,
        "CREATE INDEX ix_identity_passkeys_campus_user ON identity.passkeys (campus_id, user_id);",
        """
        CREATE TABLE identity.bound_devices (
            id                   uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id            uuid NOT NULL REFERENCES identity.campuses(id),
            user_id              uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
            device_fingerprint   text NOT NULL,
            hardware_pubkey_hash text NOT NULL,
            platform             text NOT NULL CHECK (
                platform IN ('ANDROID_STRONGBOX', 'IOS_SECURE_ENCLAVE', 'WEB_PASSKEY')
            ),
            is_primary           boolean NOT NULL DEFAULT true,
            cooldown_until       timestamptz,
            bound_at             timestamptz NOT NULL DEFAULT now(),
            revoked_at           timestamptz
        );
        """,
        """
        CREATE UNIQUE INDEX uq_bound_devices_active_primary
            ON identity.bound_devices (user_id)
            WHERE is_primary = true AND revoked_at IS NULL;
        """,
        """
        CREATE INDEX ix_identity_bound_devices_campus_user
            ON identity.bound_devices (campus_id, user_id);
        """,
        """
        CREATE TABLE identity.jit_role_grants (
            id              uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id       uuid NOT NULL REFERENCES identity.campuses(id),
            user_id         uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
            scope_prefix    text NOT NULL,
            permissions     text[] NOT NULL DEFAULT '{}',
            valid_window    tstzrange NOT NULL,
            granted_by      uuid REFERENCES identity.users(id),
            source_event_id uuid,
            revoked_early   boolean NOT NULL DEFAULT false,
            created_at      timestamptz NOT NULL DEFAULT now()
        );
        """,
        """
        CREATE INDEX ix_jit_role_grants_user_window
            ON identity.jit_role_grants USING gist (user_id, valid_window);
        """,
        "CREATE INDEX ix_jit_role_grants_campus_id ON identity.jit_role_grants (campus_id);",
    ]
    for stmt in statements:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in (
        "DROP TABLE IF EXISTS identity.jit_role_grants;",
        "DROP TABLE IF EXISTS identity.bound_devices;",
        "DROP TABLE IF EXISTS identity.passkeys;",
        "DROP TABLE IF EXISTS identity.parental_consents;",
        "DROP TABLE IF EXISTS identity.users;",
        "DROP TABLE IF EXISTS identity.campuses;",
        "DROP TYPE IF EXISTS identity.workspace_lens;",
        "DROP TYPE IF EXISTS identity.role_tier;",
    ):
        op.execute(stmt)
