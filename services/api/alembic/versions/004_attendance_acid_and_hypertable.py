"""004 Attendance: sessions, ACID records, scan_telemetry hypertable, exemptions, Safe-Bunk MV.

Revision ID: 004_attendance_acid_and_hypertable
Revises: 003_academics_cohorts_and_batches
Create Date: 2026-12-07
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "004"
down_revision: str | Sequence[str] | None = "003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    statements = [
        """
        CREATE TYPE attendance.mark_status AS ENUM (
            'PRESENT',
            'LATE',
            'ABSENT',
            'ON_DUTY',
            'MEDICAL_EXCUSED'
        );
        """,
        """
        CREATE TYPE attendance.mark_source AS ENUM (
            'QR_BLE',
            'QR_WIFI',
            'OFFLINE_SYNC',
            'FACULTY_MANUAL',
            'OD_AUTO',
            'MEDICAL_OCR',
            'NISP_WAIVER'
        );
        """,
        """
        CREATE TABLE attendance.sessions (
            id                uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id         uuid NOT NULL REFERENCES identity.campuses(id),
            timetable_slot_id uuid REFERENCES academics.timetable_slots(id),
            course_id         uuid NOT NULL REFERENCES academics.courses(id),
            batch_id          uuid NOT NULL REFERENCES academics.student_batches(id),
            faculty_id        uuid NOT NULL REFERENCES identity.users(id),
            venue_id          uuid NOT NULL,
            hmac_secret_enc   bytea NOT NULL,
            qr_rotation_sec   smallint NOT NULL DEFAULT 5,
            grace_window_min  smallint NOT NULL DEFAULT 10,
            session_weight    numeric(3,1) NOT NULL DEFAULT 1.0,
            opened_at         timestamptz NOT NULL DEFAULT now(),
            closed_at         timestamptz,
            is_locked         boolean NOT NULL DEFAULT false
        );
        """,
        """
        CREATE INDEX ix_attendance_sessions_campus_course
            ON attendance.sessions (campus_id, course_id, opened_at DESC);
        """,
        """
        CREATE TABLE attendance.records (
            id               uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id        uuid NOT NULL REFERENCES identity.campuses(id),
            session_id       uuid NOT NULL REFERENCES attendance.sessions(id) ON DELETE CASCADE,
            student_id       uuid NOT NULL REFERENCES identity.users(id),
            status           attendance.mark_status NOT NULL,
            source           attendance.mark_source NOT NULL,
            idempotency_key  text NOT NULL,
            exemption_req_id uuid,
            marked_at        timestamptz NOT NULL DEFAULT now(),
            override_reason  text,
            UNIQUE (session_id, student_id),
            UNIQUE (campus_id, idempotency_key)
        );
        """,
        """
        CREATE INDEX ix_attendance_records_campus_student
            ON attendance.records (campus_id, student_id, marked_at DESC);
        """,
        """
        CREATE TABLE attendance.scan_telemetry (
            id                 uuid NOT NULL DEFAULT uuidv7(),
            campus_id          uuid NOT NULL,
            session_id         uuid NOT NULL,
            student_id         uuid NOT NULL,
            device_pubkey_hash text NOT NULL,
            qr_nonce           text NOT NULL,
            ble_beacon_id      text,
            ble_rssi           smallint,
            wifi_bssid         macaddr,
            client_captured_at timestamptz NOT NULL,
            scanned_at         timestamptz NOT NULL DEFAULT now(),
            verdict            text NOT NULL CHECK (
                verdict IN (
                    'ACCEPTED',
                    'REJECT_EXPIRED_QR',
                    'REJECT_PROXIMITY',
                    'REJECT_COOLDOWN',
                    'REJECT_REPLAY'
                )
            ),
            PRIMARY KEY (id, scanned_at)
        );
        """,
        """
        SELECT create_hypertable(
            'attendance.scan_telemetry',
            by_range('scanned_at', INTERVAL '7 days'),
            if_not_exists => TRUE
        );
        """,
        """
        CREATE INDEX ix_scan_telemetry_campus_session_scanned
            ON attendance.scan_telemetry (campus_id, session_id, scanned_at DESC);
        """,
        """
        CREATE TABLE attendance.exemption_requests (
            id                 uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id          uuid NOT NULL REFERENCES identity.campuses(id),
            student_id         uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
            exemption_type     text NOT NULL CHECK (
                exemption_type IN ('EVENT_OD', 'MEDICAL_LEAVE', 'NISP_FOUNDER')
            ),
            event_id           uuid,
            affected_window    tstzrange NOT NULL,
            s3_object_key      text,
            ocr_extracted_json jsonb,
            tamper_risk_score  numeric(4,3),
            status             text NOT NULL DEFAULT 'PENDING' CHECK (
                status IN ('PENDING', 'APPROVED', 'REJECTED')
            ),
            reviewed_by        uuid REFERENCES identity.users(id),
            reviewed_at        timestamptz,
            review_note        text,
            created_at         timestamptz NOT NULL DEFAULT now()
        );
        """,
        """
        CREATE INDEX ix_attendance_exemptions_campus_student
            ON attendance.exemption_requests (campus_id, student_id, status);
        """,
        """
        CREATE MATERIALIZED VIEW attendance.student_course_standing_mv AS
        WITH base_agg AS (
            SELECT
                r.campus_id,
                r.student_id,
                s.course_id,
                COALESCE(c.min_attendance, camp.attendance_min_pct) AS threshold_pct,
                SUM(
                    s.session_weight * CASE
                        WHEN r.status IN ('PRESENT', 'ON_DUTY', 'MEDICAL_EXCUSED') THEN 1.0
                        WHEN r.status = 'LATE' THEN
                            COALESCE(c.late_weight, camp.late_attendance_weight)
                        ELSE 0.0
                    END
                )::numeric(10,2) AS weighted_attended,
                SUM(s.session_weight)::numeric(10,2) AS weighted_total
            FROM attendance.records r
            JOIN attendance.sessions s ON s.id = r.session_id
            JOIN academics.courses c ON c.id = s.course_id
            JOIN identity.campuses camp ON camp.id = r.campus_id
            GROUP BY
                r.campus_id,
                r.student_id,
                s.course_id,
                COALESCE(c.min_attendance, camp.attendance_min_pct)
        )
        SELECT
            campus_id,
            student_id,
            course_id,
            threshold_pct,
            weighted_attended,
            weighted_total,
            CASE
                WHEN weighted_total > 0 THEN ROUND((weighted_attended / weighted_total) * 100.0, 2)
                ELSE 100.00
            END AS attendance_pct,
            FLOOR(
                (weighted_attended / NULLIF(threshold_pct / 100.0, 0)) - weighted_total
            )::integer AS b_safe,
            CASE
                WHEN FLOOR(
                    (weighted_attended / NULLIF(threshold_pct / 100.0, 0)) - weighted_total
                ) < 0 THEN
                    CEIL(
                        (((threshold_pct / 100.0) * weighted_total) - weighted_attended)
                        / NULLIF(1.0 - (threshold_pct / 100.0), 0)
                    )::integer
                ELSE 0
            END AS r_needed
        FROM base_agg;
        """,
        """
        CREATE UNIQUE INDEX uq_student_course_standing_mv
            ON attendance.student_course_standing_mv (campus_id, student_id, course_id);
        """,
        """
        CREATE VIEW attendance.student_course_standing
        WITH (security_barrier = true) AS
        SELECT
            campus_id,
            student_id,
            course_id,
            threshold_pct,
            weighted_attended,
            weighted_total,
            attendance_pct,
            b_safe,
            r_needed
        FROM attendance.student_course_standing_mv
        WHERE campus_id = identity.ctx_campus_id()
           OR (identity.ctx_is_cross_campus() AND identity.ctx_campus_id() IS NOT NULL);
        """,
    ]
    for stmt in statements:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in (
        "DROP VIEW IF EXISTS attendance.student_course_standing;",
        "DROP MATERIALIZED VIEW IF EXISTS attendance.student_course_standing_mv;",
        "DROP TABLE IF EXISTS attendance.exemption_requests;",
        "DROP TABLE IF EXISTS attendance.scan_telemetry;",
        "DROP TABLE IF EXISTS attendance.records;",
        "DROP TABLE IF EXISTS attendance.sessions;",
        "DROP TYPE IF EXISTS attendance.mark_source;",
        "DROP TYPE IF EXISTS attendance.mark_status;",
    ):
        op.execute(stmt)
