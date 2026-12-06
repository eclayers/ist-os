"""SQLAlchemy 2.0.59 async ORM models for Schema 02: academics."""

from __future__ import annotations

from datetime import date, time
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    Text,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from ist_api.db.base import Base


class Cohort(Base):
    """Academic program cohort and section."""

    __tablename__ = "cohorts"
    __table_args__ = (
        UniqueConstraint("campus_id", "program_name", "intake_year", "section_code"),
        CheckConstraint("semester BETWEEN 1 AND 10", name="semester_range"),
        {"schema": "academics"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    program_name: Mapped[str] = mapped_column(Text, nullable=False)
    intake_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    semester: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    section_code: Mapped[str] = mapped_column(Text, nullable=False)


class StudentBatch(Base):
    """Split-lab or elective sub-batch inside a cohort."""

    __tablename__ = "student_batches"
    __table_args__ = (
        UniqueConstraint("cohort_id", "batch_code"),
        Index("ix_academics_student_batches_campus", "campus_id"),
        {"schema": "academics"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    cohort_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("academics.cohorts.id", ondelete="CASCADE"),
        nullable=False,
    )
    batch_code: Mapped[str] = mapped_column(Text, nullable=False)


class BatchMembership(Base):
    """Many-to-many student membership inside a sub-batch."""

    __tablename__ = "batch_memberships"
    __table_args__ = (
        Index("ix_academics_batch_memberships_campus_student", "campus_id", "student_id"),
        {"schema": "academics"},
    )

    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    batch_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("academics.student_batches.id", ondelete="CASCADE"),
        primary_key=True,
    )
    student_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity.users.id", ondelete="CASCADE"),
        primary_key=True,
    )


class Course(Base):
    """Canonical course catalog entry with optional campus threshold overrides."""

    __tablename__ = "courses"
    __table_args__ = (
        UniqueConstraint("campus_id", "course_code"),
        {"schema": "academics"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    course_code: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    credits: Mapped[Decimal] = mapped_column(Numeric(3, 1), nullable=False)
    min_attendance: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    late_weight: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    forge_org_slug: Mapped[str | None] = mapped_column(Text)


class TimetableSlot(Base):
    """Recurring timetable slot binding course, sub-batch, faculty, and venue."""

    __tablename__ = "timetable_slots"
    __table_args__ = (
        CheckConstraint(
            "slot_type IN ('LECTURE', 'LAB', 'TUTORIAL', 'MENTORSHIP')",
            name="slot_type",
        ),
        CheckConstraint("day_of_week BETWEEN 1 AND 7", name="day_of_week"),
        CheckConstraint("end_time > start_time", name="slot_window"),
        Index("ix_academics_timetable_campus_day", "campus_id", "day_of_week", "start_time"),
        {"schema": "academics"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    course_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("academics.courses.id"), nullable=False
    )
    batch_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("academics.student_batches.id"), nullable=False
    )
    faculty_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.users.id"), nullable=False
    )
    venue_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("arena_events.venues.id"), nullable=False
    )
    slot_type: Mapped[str] = mapped_column(Text, nullable=False)
    day_of_week: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
