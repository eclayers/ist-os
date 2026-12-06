"""003 Academics schema: cohorts, split-lab batches, memberships, courses, timetable slots.

Revision ID: 003_academics_cohorts_and_batches
Revises: 002_identity_dpdp_and_jit_auth
Create Date: 2026-12-07
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "003"
down_revision: str | Sequence[str] | None = "002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    statements = [
        """
        CREATE TABLE academics.cohorts (
            id           uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id    uuid NOT NULL REFERENCES identity.campuses(id),
            program_name text NOT NULL,
            intake_year  smallint NOT NULL,
            semester     smallint NOT NULL CHECK (semester BETWEEN 1 AND 10),
            section_code text NOT NULL,
            UNIQUE (campus_id, program_name, intake_year, section_code)
        );
        """,
        """
        CREATE TABLE academics.student_batches (
            id         uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id  uuid NOT NULL REFERENCES identity.campuses(id),
            cohort_id  uuid NOT NULL REFERENCES academics.cohorts(id) ON DELETE CASCADE,
            batch_code text NOT NULL,
            UNIQUE (cohort_id, batch_code)
        );
        """,
        """
        CREATE INDEX ix_academics_student_batches_campus
            ON academics.student_batches (campus_id);
        """,
        """
        CREATE TABLE academics.batch_memberships (
            campus_id  uuid NOT NULL REFERENCES identity.campuses(id),
            batch_id   uuid NOT NULL REFERENCES academics.student_batches(id) ON DELETE CASCADE,
            student_id uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
            PRIMARY KEY (batch_id, student_id)
        );
        """,
        """
        CREATE INDEX ix_academics_batch_memberships_campus_student
            ON academics.batch_memberships (campus_id, student_id);
        """,
        """
        CREATE TABLE academics.courses (
            id             uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id      uuid NOT NULL REFERENCES identity.campuses(id),
            course_code    text NOT NULL,
            title          text NOT NULL,
            credits        numeric(3,1) NOT NULL,
            min_attendance numeric(5,2),
            late_weight    numeric(3,2),
            forge_org_slug text,
            UNIQUE (campus_id, course_code)
        );
        """,
        """
        CREATE TABLE academics.timetable_slots (
            id             uuid PRIMARY KEY DEFAULT uuidv7(),
            campus_id      uuid NOT NULL REFERENCES identity.campuses(id),
            course_id      uuid NOT NULL REFERENCES academics.courses(id),
            batch_id       uuid NOT NULL REFERENCES academics.student_batches(id),
            faculty_id     uuid NOT NULL REFERENCES identity.users(id),
            venue_id       uuid NOT NULL,
            slot_type      text NOT NULL CHECK (
                slot_type IN ('LECTURE', 'LAB', 'TUTORIAL', 'MENTORSHIP')
            ),
            day_of_week    smallint NOT NULL CHECK (day_of_week BETWEEN 1 AND 7),
            start_time     time NOT NULL,
            end_time       time NOT NULL,
            effective_from date,
            effective_to   date,
            CHECK (end_time > start_time)
        );
        """,
        """
        CREATE INDEX ix_academics_timetable_campus_day
            ON academics.timetable_slots (campus_id, day_of_week, start_time);
        """,
    ]
    for stmt in statements:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in (
        "DROP TABLE IF EXISTS academics.timetable_slots;",
        "DROP TABLE IF EXISTS academics.courses;",
        "DROP TABLE IF EXISTS academics.batch_memberships;",
        "DROP TABLE IF EXISTS academics.student_batches;",
        "DROP TABLE IF EXISTS academics.cohorts;",
    ):
        op.execute(stmt)
