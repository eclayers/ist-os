"""Pydantic 2.14.4 schemas for Academics timetable resolution."""

from __future__ import annotations

from datetime import date, time
from uuid import UUID

from pydantic import BaseModel, Field


class TimetableResolveRequest(BaseModel):
    from_date: date
    to_date: date
    batch_id: UUID | None = None
    cohort_id: UUID | None = None


class ResolvedTimetableEntry(BaseModel):
    occurrence_date: date
    slot_id: UUID
    course_id: UUID
    course_code: str
    course_title: str
    batch_id: UUID
    batch_code: str
    faculty_id: UUID
    venue_id: UUID
    venue_code: str
    slot_type: str
    start_time: time
    end_time: time
    has_venue_override: bool
    override_event_id: UUID | None = None


class TimetableResolveResponse(BaseModel):
    from_date: date
    to_date: date
    entries: list[ResolvedTimetableEntry] = Field(default_factory=list)


class CourseSummary(BaseModel):
    course_id: UUID
    course_code: str
    title: str
    credits: float
    min_attendance: float | None = None


class BatchSummary(BaseModel):
    batch_id: UUID
    cohort_id: UUID
    program_name: str
    semester: int
    section_code: str
    batch_code: str


class TimetableSlotSummary(BaseModel):
    slot_id: UUID
    course_id: UUID
    batch_id: UUID
    faculty_id: UUID
    venue_id: UUID
    slot_type: str
    day_of_week: int
    start_time: time
    end_time: time


class AcademicCatalogResponse(BaseModel):
    courses: list[CourseSummary] = Field(default_factory=list)
    batches: list[BatchSummary] = Field(default_factory=list)
    timetable_slots: list[TimetableSlotSummary] = Field(default_factory=list)


class BatchStudentSummary(BaseModel):
    user_id: UUID
    institutional_id: str
    full_name: str
    email: str


class BatchStudentListResponse(BaseModel):
    batch_id: UUID
    students: list[BatchStudentSummary] = Field(default_factory=list)
