"""Academics service merging cohort lectures, split-lab sub-batches, and venue overrides."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.errors import AppProblemError
from ist_api.core.security import AuthPrincipal
from ist_api.domains.academics.schemas import (
    AcademicCatalogResponse,
    BatchStudentListResponse,
    BatchStudentSummary,
    BatchSummary,
    CourseSummary,
    ResolvedTimetableEntry,
    TimetableResolveRequest,
    TimetableResolveResponse,
    TimetableSlotSummary,
)
from ist_api.domains.identity.models import RoleTier


async def resolve_timetable(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    req: TimetableResolveRequest,
) -> TimetableResolveResponse:
    """Resolve dated timetable occurrences across cohort lectures, sub-batches, and overrides."""
    if req.to_date < req.from_date or (req.to_date - req.from_date).days > 62:
        raise AppProblemError(
            status=400,
            code="INVALID_DATE_WINDOW",
            title="Invalid Timetable Window",
            detail="Date window must be valid and span at most 62 days.",
        )

    is_student = principal.role in (RoleTier.STUDENT, RoleTier.CR_LEAD)
    query = """
        SELECT
            ts.id AS slot_id,
            ts.course_id,
            c.course_code,
            c.title AS course_title,
            ts.batch_id,
            sb.batch_code,
            ts.faculty_id,
            ts.venue_id,
            v.code AS venue_code,
            ts.slot_type,
            ts.day_of_week,
            ts.start_time,
            ts.end_time,
            ts.effective_from,
            ts.effective_to
        FROM academics.timetable_slots ts
        JOIN academics.courses c ON c.id = ts.course_id
        JOIN academics.student_batches sb ON sb.id = ts.batch_id
        JOIN arena_events.venues v ON v.id = ts.venue_id
        WHERE 1=1
    """
    params: dict[str, object] = {}

    if is_student:
        query += """
            AND EXISTS (
                SELECT 1 FROM academics.batch_memberships bm
                WHERE bm.batch_id = ts.batch_id AND bm.student_id = :uid
            )
        """
        params["uid"] = principal.user_id
    elif principal.role == RoleTier.FACULTY and req.batch_id is None and req.cohort_id is None:
        query += " AND ts.faculty_id = :uid"
        params["uid"] = principal.user_id

    if req.batch_id is not None:
        query += " AND ts.batch_id = :batch_id"
        params["batch_id"] = req.batch_id
    if req.cohort_id is not None:
        query += " AND sb.cohort_id = :cohort_id"
        params["cohort_id"] = req.cohort_id

    query += " ORDER BY ts.day_of_week, ts.start_time"
    slot_rows = (await session.execute(text(query), params)).mappings().all()

    win_start = datetime.combine(req.from_date, datetime.min.time(), tzinfo=UTC)
    win_end = datetime.combine(req.to_date + timedelta(days=1), datetime.min.time(), tzinfo=UTC)
    booking_rows = (
        await session.execute(
            text(
                """
                SELECT venue_id, event_id,
                       lower(booking_slot) AS starts,
                       upper(booking_slot) AS ends
                FROM arena_events.venue_bookings
                WHERE status IN ('HELD', 'CONFIRMED')
                  AND booking_slot && tstzrange(:wstart, :wend, '[)')
                """
            ),
            {"wstart": win_start, "wend": win_end},
        )
    ).mappings().all()

    entries: list[ResolvedTimetableEntry] = []
    cur = req.from_date
    while cur <= req.to_date:
        iso_dow = cur.isoweekday()
        for row in slot_rows:
            if int(row["day_of_week"]) != iso_dow:
                continue
            eff_from = row["effective_from"]
            eff_to = row["effective_to"]
            if eff_from is not None and cur < eff_from:
                continue
            if eff_to is not None and cur > eff_to:
                continue

            occ_start = datetime.combine(cur, row["start_time"], tzinfo=UTC)
            occ_end = datetime.combine(cur, row["end_time"], tzinfo=UTC)
            override_event_id: UUID | None = None
            for b in booking_rows:
                if (
                    b["venue_id"] == row["venue_id"]
                    and b["starts"] < occ_end
                    and b["ends"] > occ_start
                ):
                    override_event_id = b["event_id"]
                    break

            entries.append(
                ResolvedTimetableEntry(
                    occurrence_date=cur,
                    slot_id=row["slot_id"],
                    course_id=row["course_id"],
                    course_code=str(row["course_code"]),
                    course_title=str(row["course_title"]),
                    batch_id=row["batch_id"],
                    batch_code=str(row["batch_code"]),
                    faculty_id=row["faculty_id"],
                    venue_id=row["venue_id"],
                    venue_code=str(row["venue_code"]),
                    slot_type=str(row["slot_type"]),
                    start_time=row["start_time"],
                    end_time=row["end_time"],
                    has_venue_override=override_event_id is not None,
                    override_event_id=override_event_id,
                )
            )
        cur += timedelta(days=1)

    return TimetableResolveResponse(
        from_date=req.from_date,
        to_date=req.to_date,
        entries=entries,
    )


async def list_academic_catalog(
    *,
    session: AsyncSession,
) -> AcademicCatalogResponse:
    """List campus courses, student batches, and recurring timetable slots under RLS."""
    course_rows = (
        await session.execute(
            text(
                """
                SELECT id, course_code, title, credits, min_attendance
                FROM academics.courses
                ORDER BY course_code ASC
                """
            )
        )
    ).mappings().all()

    batch_rows = (
        await session.execute(
            text(
                """
                SELECT sb.id AS batch_id, sb.cohort_id, sb.batch_code,
                       c.program_name, c.semester, c.section_code
                FROM academics.student_batches sb
                JOIN academics.cohorts c ON c.id = sb.cohort_id
                ORDER BY c.program_name, c.semester, c.section_code, sb.batch_code
                """
            )
        )
    ).mappings().all()

    slot_rows = (
        await session.execute(
            text(
                """
                SELECT id, course_id, batch_id, faculty_id, venue_id,
                       slot_type, day_of_week, start_time, end_time
                FROM academics.timetable_slots
                ORDER BY day_of_week, start_time
                """
            )
        )
    ).mappings().all()

    return AcademicCatalogResponse(
        courses=[
            CourseSummary(
                course_id=r["id"],
                course_code=str(r["course_code"]),
                title=str(r["title"]),
                credits=float(r["credits"]),
                min_attendance=(
                    float(r["min_attendance"]) if r["min_attendance"] is not None else None
                ),
            )
            for r in course_rows
        ],
        batches=[
            BatchSummary(
                batch_id=r["batch_id"],
                cohort_id=r["cohort_id"],
                program_name=str(r["program_name"]),
                semester=int(r["semester"]),
                section_code=str(r["section_code"]),
                batch_code=str(r["batch_code"]),
            )
            for r in batch_rows
        ],
        timetable_slots=[
            TimetableSlotSummary(
                slot_id=r["id"],
                course_id=r["course_id"],
                batch_id=r["batch_id"],
                faculty_id=r["faculty_id"],
                venue_id=r["venue_id"],
                slot_type=str(r["slot_type"]),
                day_of_week=int(r["day_of_week"]),
                start_time=r["start_time"],
                end_time=r["end_time"],
            )
            for r in slot_rows
        ],
    )


async def list_batch_students(
    *,
    session: AsyncSession,
    batch_id: UUID,
) -> BatchStudentListResponse:
    """List students enrolled in a batch under campus RLS for faculty manual override."""
    rows = (
        await session.execute(
            text(
                """
                SELECT u.id AS user_id, u.institutional_id, u.full_name, u.email
                FROM academics.batch_memberships bm
                JOIN identity.users u ON u.id = bm.student_id
                WHERE bm.batch_id = :batch_id
                  AND u.is_active = true
                ORDER BY u.full_name ASC, u.email ASC
                """
            ),
            {"batch_id": batch_id},
        )
    ).mappings().all()
    return BatchStudentListResponse(
        batch_id=batch_id,
        students=[
            BatchStudentSummary(
                user_id=r["user_id"],
                institutional_id=str(r["institutional_id"]),
                full_name=str(r["full_name"]),
                email=str(r["email"]),
            )
            for r in rows
        ],
    )
