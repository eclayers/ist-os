"""005 Arena Events & Ops SLA: venues, partial GiST bookings, DAGs, broadcasts, tickets, outbox.

Revision ID: 005_arena_venues_dags_and_ops_sla
Revises: 004_attendance_acid_and_hypertable
Create Date: 2026-12-07
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "005"
down_revision: str | Sequence[str] | None = "004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    statements = [
        """
        CREATE TABLE arena_events.venues (
            id             uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id      uuid NOT NULL REFERENCES identity.campuses(id),
            code           text NOT NULL,
            name           text NOT NULL,
            capacity       integer NOT NULL CHECK (capacity > 0),
            ble_beacon_mac macaddr,
            av_inventory   jsonb NOT NULL DEFAULT '{}'::jsonb,
            UNIQUE (campus_id, code)
        );
        """,
        """
        ALTER TABLE academics.timetable_slots
            ADD CONSTRAINT fk_timetable_slots_venue_id
            FOREIGN KEY (venue_id) REFERENCES arena_events.venues(id);
        """,
        """
        ALTER TABLE attendance.sessions
            ADD CONSTRAINT fk_attendance_sessions_venue_id
            FOREIGN KEY (venue_id) REFERENCES arena_events.venues(id);
        """,
        """
        CREATE TABLE arena_events.events (
            id             uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id      uuid NOT NULL REFERENCES identity.campuses(id),
            organizer_id   uuid NOT NULL REFERENCES identity.users(id),
            title          text NOT NULL,
            scope          text NOT NULL CHECK (
                scope IN (
                    'CLUB_MEETUP', 'HACKATHON', 'FLAGSHIP_FEST',
                    'ACADEMIC_SEMINAR', 'CROSS_CAMPUS'
                )
            ),
            is_od_eligible boolean NOT NULL DEFAULT false,
            budget_inr     numeric(12,2) NOT NULL DEFAULT 0.00,
            event_window   tstzrange NOT NULL,
            status         text NOT NULL DEFAULT 'DRAFT' CHECK (
                status IN ('DRAFT', 'IN_APPROVAL', 'APPROVED', 'LIVE', 'COMPLETED', 'CANCELLED')
            ),
            created_at     timestamptz NOT NULL DEFAULT now()
        );
        """,
        "CREATE INDEX ix_arena_events_campus_status ON arena_events.events (campus_id, status);",
        """
        ALTER TABLE attendance.exemption_requests
            ADD CONSTRAINT fk_exemption_requests_event_id
            FOREIGN KEY (event_id) REFERENCES arena_events.events(id);
        """,
        """
        CREATE TABLE arena_events.venue_bookings (
            id           uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id    uuid NOT NULL REFERENCES identity.campuses(id),
            venue_id     uuid NOT NULL REFERENCES arena_events.venues(id),
            event_id     uuid REFERENCES arena_events.events(id),
            booked_by    uuid NOT NULL REFERENCES identity.users(id),
            booking_slot tstzrange NOT NULL,
            status       text NOT NULL DEFAULT 'HELD' CHECK (
                status IN ('HELD', 'CONFIRMED', 'RELEASED', 'REJECTED')
            ),
            CONSTRAINT no_overlapping_active_bookings
                EXCLUDE USING gist (venue_id WITH =, booking_slot WITH &&)
                WHERE (status IN ('HELD', 'CONFIRMED'))
        );
        """,
        """
        CREATE INDEX ix_arena_venue_bookings_campus_venue
            ON arena_events.venue_bookings (campus_id, venue_id);
        """,
        """
        CREATE TABLE arena_events.approval_nodes (
            id                  uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id           uuid NOT NULL REFERENCES identity.campuses(id),
            event_id            uuid NOT NULL REFERENCES arena_events.events(id) ON DELETE CASCADE,
            stage_name          text NOT NULL,
            depends_on_node_ids uuid[] NOT NULL DEFAULT '{}',
            approver_role       identity.role_tier NOT NULL,
            assigned_to         uuid REFERENCES identity.users(id),
            decision            text NOT NULL DEFAULT 'PENDING' CHECK (
                decision IN ('PENDING', 'APPROVED', 'REJECTED', 'SKIPPED')
            ),
            decided_by          uuid REFERENCES identity.users(id),
            decided_at          timestamptz,
            comment             text
        );
        """,
        """
        CREATE INDEX ix_arena_approval_nodes_campus_event
            ON arena_events.approval_nodes (campus_id, event_id);
        """,
        """
        CREATE TABLE arena_events.event_passes (
            id                 uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id          uuid NOT NULL REFERENCES identity.campuses(id),
            event_id           uuid NOT NULL REFERENCES arena_events.events(id) ON DELETE CASCADE,
            user_id            uuid REFERENCES identity.users(id),
            guest_name         text,
            guest_kyc_hash     text,
            pass_code_hash     text UNIQUE NOT NULL,
            checked_in_at      timestamptz,
            certificate_sha256 text,
            certificate_s3_key text,
            created_at         timestamptz NOT NULL DEFAULT now()
        );
        """,
        """
        CREATE INDEX ix_arena_event_passes_campus_event
            ON arena_events.event_passes (campus_id, event_id);
        """,
        """
        CREATE TABLE ops_sla.broadcasts (
            id               uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id        uuid NOT NULL REFERENCES identity.campuses(id),
            sender_id        uuid NOT NULL REFERENCES identity.users(id),
            target_cohort_id uuid REFERENCES academics.cohorts(id),
            title            text NOT NULL,
            body_md          text NOT NULL,
            action_schema    jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at       timestamptz NOT NULL DEFAULT now(),
            expires_at       timestamptz
        );
        """,
        """
        CREATE INDEX ix_ops_broadcasts_campus_created
            ON ops_sla.broadcasts (campus_id, created_at DESC);
        """,
        """
        CREATE TABLE ops_sla.broadcast_responses (
            broadcast_id uuid NOT NULL REFERENCES ops_sla.broadcasts(id) ON DELETE CASCADE,
            campus_id    uuid NOT NULL REFERENCES identity.campuses(id),
            user_id      uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
            action_taken text NOT NULL,
            payload      jsonb NOT NULL DEFAULT '{}'::jsonb,
            responded_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (broadcast_id, user_id)
        );
        """,
        """
        CREATE INDEX ix_ops_broadcast_responses_campus
            ON ops_sla.broadcast_responses (campus_id, user_id);
        """,
        """
        CREATE TABLE ops_sla.tickets (
            id               uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id        uuid NOT NULL REFERENCES identity.campuses(id),
            reporter_id      uuid NOT NULL REFERENCES identity.users(id),
            venue_id         uuid REFERENCES arena_events.venues(id),
            category         text NOT NULL CHECK (
                category IN ('LAB_HARDWARE', 'HOSTEL', 'MESS', 'NETWORK', 'ACADEMIC')
            ),
            severity         text NOT NULL CHECK (
                severity IN ('P1_CRITICAL', 'P2_HIGH', 'P3_STANDARD')
            ),
            title            text NOT NULL,
            description      text NOT NULL,
            photo_s3_keys    text[] NOT NULL DEFAULT '{}',
            status           text NOT NULL DEFAULT 'OPEN' CHECK (
                status IN ('OPEN', 'IN_PROGRESS', 'RESOLVED', 'CLOSED')
            ),
            escalation_level smallint NOT NULL DEFAULT 0,
            assigned_to      uuid REFERENCES identity.users(id),
            sla_due_at       timestamptz NOT NULL,
            resolved_at      timestamptz,
            created_at       timestamptz NOT NULL DEFAULT now()
        );
        """,
        """
        CREATE INDEX ix_ops_tickets_campus_status_due
            ON ops_sla.tickets (campus_id, status, sla_due_at);
        """,
        """
        CREATE TABLE ops_sla.temporal_outbox (
            id            uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id     uuid NOT NULL REFERENCES identity.campuses(id),
            workflow_type text NOT NULL,
            workflow_id   text UNIQUE NOT NULL,
            task_queue    text NOT NULL,
            payload       jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at    timestamptz NOT NULL DEFAULT now(),
            dispatched_at timestamptz,
            attempts      integer NOT NULL DEFAULT 0,
            last_error    text
        );
        """,
        """
        CREATE INDEX ix_ops_temporal_outbox_pending
            ON ops_sla.temporal_outbox (created_at)
            WHERE dispatched_at IS NULL;
        """,
        "CREATE INDEX ix_ops_temporal_outbox_campus ON ops_sla.temporal_outbox (campus_id);",
    ]
    for stmt in statements:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in (
        "DROP TABLE IF EXISTS ops_sla.temporal_outbox;",
        "DROP TABLE IF EXISTS ops_sla.tickets;",
        "DROP TABLE IF EXISTS ops_sla.broadcast_responses;",
        "DROP TABLE IF EXISTS ops_sla.broadcasts;",
        "DROP TABLE IF EXISTS arena_events.event_passes;",
        "DROP TABLE IF EXISTS arena_events.approval_nodes;",
        "DROP TABLE IF EXISTS arena_events.venue_bookings;",
        "ALTER TABLE attendance.exemption_requests "
        "DROP CONSTRAINT IF EXISTS fk_exemption_requests_event_id;",
        "DROP TABLE IF EXISTS arena_events.events;",
        "ALTER TABLE attendance.sessions "
        "DROP CONSTRAINT IF EXISTS fk_attendance_sessions_venue_id;",
        "ALTER TABLE academics.timetable_slots "
        "DROP CONSTRAINT IF EXISTS fk_timetable_slots_venue_id;",
        "DROP TABLE IF EXISTS arena_events.venues;",
    ):
        op.execute(stmt)
