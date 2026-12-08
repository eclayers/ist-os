"""Academics FastAPI router."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.db import get_rls_session
from ist_api.core.guards import require_roles
from ist_api.core.security import AuthPrincipal
from ist_api.domains.academics import service
from ist_api.domains.academics.schemas import (
    AcademicCatalogResponse,
    BatchStudentListResponse,
    TimetableResolveRequest,
    TimetableResolveResponse,
)
from ist_api.domains.identity.models import RoleTier

router = APIRouter(prefix="/api/v1/academics", tags=["academics"])


@router.get("/courses", response_model=AcademicCatalogResponse)
async def list_courses_route(
    _principal: Annotated[
        AuthPrincipal,
        Depends(
            require_roles(
                RoleTier.STUDENT,
                RoleTier.CR_LEAD,
                RoleTier.FACULTY,
                RoleTier.CAMPUS_OPS,
                RoleTier.HOD_DEAN,
            )
        ),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> AcademicCatalogResponse:
    """List campus courses, student batches, and recurring timetable slots."""
    return await service.list_academic_catalog(session=session)


@router.post("/timetables/resolve", response_model=TimetableResolveResponse)
async def resolve_timetable_route(
    req: TimetableResolveRequest,
    principal: Annotated[
        AuthPrincipal,
        Depends(require_roles(RoleTier.STUDENT, RoleTier.CR_LEAD, RoleTier.FACULTY)),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> TimetableResolveResponse:
    """Merge cohort theory lectures, split-lab sub-batches, and room overrides."""
    return await service.resolve_timetable(principal=principal, session=session, req=req)


@router.get("/batches/{batch_id}/students", response_model=BatchStudentListResponse)
async def list_batch_students_route(
    batch_id: UUID,
    _principal: Annotated[
        AuthPrincipal,
        Depends(require_roles(RoleTier.FACULTY, RoleTier.CAMPUS_OPS, RoleTier.HOD_DEAN)),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> BatchStudentListResponse:
    """List enrolled students in a batch for 2-tap faculty attendance override."""
    return await service.list_batch_students(session=session, batch_id=batch_id)
