"""Arena Events & Approval DAG FastAPI router."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.db import get_rls_session
from ist_api.core.deps import get_temporal_signals
from ist_api.core.guards import require_roles
from ist_api.core.security import AuthPrincipal, get_current_principal
from ist_api.core.temporal import TemporalSignalClient
from ist_api.domains.arena import service
from ist_api.domains.arena.schemas import (
    CloseEventResponse,
    CreateEventRequest,
    CreateEventResponse,
    DecideApprovalRequest,
    DecideApprovalResponse,
    EventListResponse,
    EventPassResponse,
    IssueEventPassRequest,
    VenueListResponse,
)
from ist_api.domains.identity.models import RoleTier

router = APIRouter(prefix="/api/v1/arena", tags=["arena"])


@router.get("/venues", response_model=VenueListResponse)
async def list_venues_route(
    _principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> VenueListResponse:
    """List campus venues inside SET LOCAL RLS scope."""
    return await service.list_venues(session=session)


@router.get("/events", response_model=EventListResponse)
async def list_events_route(
    _principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> EventListResponse:
    """List campus events, venue bookings, and parallel approval DAG nodes."""
    return await service.list_events(session=session)


@router.post("/events", response_model=CreateEventResponse)
async def create_event_route(
    req: CreateEventRequest,
    principal: Annotated[
        AuthPrincipal,
        Depends(
            require_roles(
                RoleTier.CR_LEAD,
                RoleTier.FACULTY,
                RoleTier.CAMPUS_OPS,
                RoleTier.HOD_DEAN,
            )
        ),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> CreateEventResponse:
    """Create event, acquire atomic PG 18 Partial GiST venue lock, and enqueue ApprovalDAG."""
    return await service.create_event_with_booking_and_dag(
        principal=principal,
        session=session,
        req=req,
    )


@router.post("/approvals/{node_id}/decide", response_model=DecideApprovalResponse)
async def decide_approval_route(
    node_id: UUID,
    req: DecideApprovalRequest,
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    temporal_signals: Annotated[TemporalSignalClient, Depends(get_temporal_signals)],
) -> DecideApprovalResponse:
    """Record stage approval/rejection, immediately release booking on reject, signal Temporal."""
    return await service.decide_approval_node(
        principal=principal,
        session=session,
        node_id=node_id,
        req=req,
        temporal_signals=temporal_signals,
    )


@router.post("/events/{event_id}/passes", response_model=EventPassResponse)
async def issue_event_pass_route(
    event_id: UUID,
    req: IssueEventPassRequest,
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> EventPassResponse:
    """Mint QR pass for an approved/live Arena event."""
    return await service.issue_event_pass(
        principal=principal,
        session=session,
        event_id=event_id,
        req=req,
    )


@router.post("/events/{event_id}/passes/{pass_id}/checkin", response_model=EventPassResponse)
async def checkin_event_pass_route(
    event_id: UUID,
    pass_id: UUID,
    _principal: Annotated[
        AuthPrincipal,
        Depends(
            require_roles(
                RoleTier.STUDENT,
                RoleTier.CR_LEAD,
                RoleTier.FACULTY,
                RoleTier.CAMPUS_OPS,
            )
        ),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> EventPassResponse:
    """Check in attendee pass at event venue gate."""
    return await service.checkin_event_pass(
        session=session,
        event_id=event_id,
        pass_id=pass_id,
    )


@router.post("/events/{event_id}/close", response_model=CloseEventResponse)
async def close_event_route(
    event_id: UUID,
    principal: Annotated[
        AuthPrincipal,
        Depends(require_roles(RoleTier.CR_LEAD, RoleTier.FACULTY, RoleTier.CAMPUS_OPS)),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> CloseEventResponse:
    """Close event and enqueue CertificateMintWorkflow via outbox."""
    return await service.close_event_and_enqueue_certificates(
        principal=principal,
        session=session,
        event_id=event_id,
    )
