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
