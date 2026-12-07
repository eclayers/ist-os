"""Arena domain service: atomic GiST venue booking + outbox + parallel approval DAG."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.config import settings
from ist_api.core.errors import AppProblemError
from ist_api.core.security import AuthPrincipal, hash_sha256_text
from ist_api.core.temporal import TemporalSignalClient
from ist_api.domains.arena.models import (
    ApprovalNode,
    Event,
    EventPass,
    Venue,
    VenueBooking,
)
from ist_api.domains.arena.schemas import (
    ApprovalNodeSummary,
    CloseEventResponse,
    CreateEventRequest,
    CreateEventResponse,
    DecideApprovalRequest,
    DecideApprovalResponse,
    EventListResponse,
    EventPassResponse,
    EventSummary,
    IssueEventPassRequest,
    VenueListResponse,
    VenueSummary,
)
from ist_api.domains.audit.models import AuditEvent
from ist_api.domains.identity.models import Campus, RoleTier
from ist_api.domains.ops.models import TemporalOutbox


async def _find_nearest_free_slots(
    session: AsyncSession,
    *,
    venue_id: UUID,
    desired_start: datetime,
    duration: timedelta,
    limit: int = 3,
) -> list[dict[str, str]]:
    """Suggest nearest available slots on the conflicted venue."""
    rows = (
        await session.execute(
            text(
                """
                SELECT lower(booking_slot) AS starts, upper(booking_slot) AS ends
                FROM arena_events.venue_bookings
                WHERE venue_id = :vid
                  AND status IN ('HELD', 'CONFIRMED')
                  AND upper(booking_slot) > :desired_start
                ORDER BY lower(booking_slot) ASC
                LIMIT 20
                """
            ),
            {"vid": venue_id, "desired_start": desired_start},
        )
    ).mappings().all()

    suggestions: list[dict[str, str]] = []
    candidate_start = desired_start
    for row in rows:
        b_start: datetime = row["starts"]
        b_end: datetime = row["ends"]
        if candidate_start + duration <= b_start:
            suggestions.append(
                {
                    "start": candidate_start.isoformat(),
                    "end": (candidate_start + duration).isoformat(),
                }
            )
            if len(suggestions) >= limit:
                return suggestions
        if b_end > candidate_start:
            candidate_start = b_end

    while len(suggestions) < limit:
        suggestions.append(
            {
                "start": candidate_start.isoformat(),
                "end": (candidate_start + duration).isoformat(),
            }
        )
        candidate_start += duration
    return suggestions


async def create_event_with_booking_and_dag(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    req: CreateEventRequest,
) -> CreateEventResponse:
    """Atomically insert event, acquire GiST venue lock, build DAG, and write temporal_outbox."""
    if req.event_end <= req.event_start:
        raise AppProblemError(
            status=400,
            code="INVALID_EVENT_WINDOW",
            title="Invalid Event Window",
            detail="event_end must be strictly after event_start.",
        )

    venue = (
        await session.execute(
            select(Venue).where(Venue.id == req.venue_id).with_for_update()
        )
    ).scalar_one_or_none()
    if venue is None:
        raise AppProblemError(
            status=404,
            code="VENUE_NOT_FOUND",
            title="Venue Not Found",
            detail="Target venue does not exist in campus tenant.",
        )

    campus = (
        await session.execute(select(Campus).where(Campus.id == principal.campus_id))
    ).scalar_one()

    event = Event(
        campus_id=principal.campus_id,
        organizer_id=principal.user_id,
        title=req.title,
        scope=req.scope,
        is_od_eligible=req.is_od_eligible,
        budget_inr=req.budget_inr,
        event_window=(req.event_start, req.event_end),
        status="IN_APPROVAL",
    )
    session.add(event)
    await session.flush()

    booking_id: UUID | None = None
    try:
        async with session.begin_nested():
            res = (
                await session.execute(
                    text(
                        """
                        INSERT INTO arena_events.venue_bookings (
                            campus_id, venue_id, event_id, booked_by, booking_slot, status
                        )
                        VALUES (
                            :cid, :vid, :eid, :uid, tstzrange(:estart, :eend, '[)'), 'HELD'
                        )
                        RETURNING id
                        """
                    ),
                    {
                        "cid": principal.campus_id,
                        "vid": req.venue_id,
                        "eid": event.id,
                        "uid": principal.user_id,
                        "estart": req.event_start,
                        "eend": req.event_end,
                    },
                )
            ).first()
            assert res is not None
            booking_id = res[0]
    except IntegrityError as exc:
        orig = getattr(exc, "orig", None)
        if getattr(orig, "sqlstate", None) == "23P01":
            suggestions = await _find_nearest_free_slots(
                session,
                venue_id=req.venue_id,
                desired_start=req.event_start,
                duration=req.event_end - req.event_start,
            )
            raise AppProblemError(
                status=409,
                code="VENUE_SLOT_CONFLICT",
                title="Venue Slot Conflict",
                detail="Requested venue time window overlaps an existing active booking.",
                meta={"venue_id": str(req.venue_id), "suggested_slots": suggestions},
            ) from exc
        raise

    assert booking_id is not None

    stages = req.approval_stages
    if not stages:
        from ist_api.domains.arena.schemas import ApprovalStageInput

        stages = [
            ApprovalStageInput(stage_name="Faculty Advisor", approver_role=RoleTier.FACULTY),
            ApprovalStageInput(stage_name="Campus Ops", approver_role=RoleTier.CAMPUS_OPS),
        ]
        if req.budget_inr > campus.event_finance_threshold:
            stages.append(
                ApprovalStageInput(
                    stage_name="Dean Finance Sign-Off",
                    approver_role=RoleTier.HOD_DEAN,
                    depends_on_indices=[0, 1],
                )
            )

    created_nodes: list[ApprovalNode] = []
    for stage in stages:
        dep_ids = [
            created_nodes[idx].id
            for idx in stage.depends_on_indices
            if 0 <= idx < len(created_nodes)
        ]
        node = ApprovalNode(
            campus_id=principal.campus_id,
            event_id=event.id,
            stage_name=stage.stage_name,
            depends_on_node_ids=dep_ids,
            approver_role=stage.approver_role,
            assigned_to=stage.assigned_to,
            decision="PENDING",
        )
        session.add(node)
        await session.flush()
        created_nodes.append(node)

    workflow_id = f"approval-dag-{event.id}"
    outbox = TemporalOutbox(
        campus_id=principal.campus_id,
        workflow_type="ApprovalDAGWorkflow",
        workflow_id=workflow_id,
        task_queue=settings.temporal_task_queue,
        payload={
            "event_id": str(event.id),
            "campus_id": str(principal.campus_id),
            "booking_id": str(booking_id),
            "organizer_id": str(principal.user_id),
            "event_start_iso": req.event_start.isoformat(),
            "event_end_iso": req.event_end.isoformat(),
            "nodes": [
                {
                    "node_id": str(n.id),
                    "stage_name": n.stage_name,
                    "approver_role": n.approver_role.value,
                    "depends_on_node_ids": [str(d) for d in n.depends_on_node_ids],
                    "assigned_to": str(n.assigned_to) if n.assigned_to else None,
                }
                for n in created_nodes
            ],
        },
    )
    session.add(outbox)
    await session.flush()

    return CreateEventResponse(
        event_id=event.id,
        booking_id=booking_id,
        venue_id=req.venue_id,
        status=event.status,
        booking_status="HELD",
        workflow_id=workflow_id,
        approval_nodes=[
            ApprovalNodeSummary(
                node_id=n.id,
                stage_name=n.stage_name,
                approver_role=n.approver_role,
                depends_on_node_ids=list(n.depends_on_node_ids),
                decision=n.decision,
            )
            for n in created_nodes
        ],
    )


async def decide_approval_node(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    node_id: UUID,
    req: DecideApprovalRequest,
    temporal_signals: TemporalSignalClient,
) -> DecideApprovalResponse:
    """Record approval DAG decision, release booking on rejection, and signal Temporal."""
    node = (
        await session.execute(
            select(ApprovalNode).where(ApprovalNode.id == node_id).with_for_update()
        )
    ).scalar_one_or_none()
    if node is None:
        raise AppProblemError(
            status=404,
            code="APPROVAL_NODE_NOT_FOUND",
            title="Approval Node Not Found",
            detail="Approval node does not exist in campus tenant.",
        )

    is_authorized = (
        principal.role == node.approver_role
        or node.assigned_to == principal.user_id
        or principal.role in (RoleTier.HOD_DEAN, RoleTier.EXEC_MANAGEMENT)
    )
    if not is_authorized:
        raise AppProblemError(
            status=403,
            code="APPROVER_ROLE_REQUIRED",
            title="Approver Authorization Required",
            detail="Caller is not authorized to decide this approval DAG node.",
        )

    if node.decision != "PENDING":
        raise AppProblemError(
            status=409,
            code="NODE_ALREADY_DECIDED",
            title="Node Already Decided",
            detail=f"Approval node already resolved as {node.decision}.",
        )

    now = datetime.now(UTC)
    node.decision = req.decision
    node.decided_by = principal.user_id
    node.decided_at = now
    node.comment = req.comment

    event = (
        await session.execute(select(Event).where(Event.id == node.event_id).with_for_update())
    ).scalar_one()
    booking = (
        await session.execute(
            select(VenueBooking).where(VenueBooking.event_id == node.event_id).with_for_update()
        )
    ).scalar_one()

    if req.decision == "REJECTED":
        booking.status = "RELEASED"
        event.status = "CANCELLED"
    else:
        pending_remaining = (
            await session.execute(
                text(
                    """
                    SELECT count(*)
                    FROM arena_events.approval_nodes
                    WHERE event_id = :eid AND id <> :nid AND decision = 'PENDING'
                    """
                ),
                {"eid": node.event_id, "nid": node.id},
            )
        ).scalar_one()
        if int(pending_remaining) == 0 and event.status == "IN_APPROVAL":
            booking.status = "CONFIRMED"
            event.status = "APPROVED"

    session.add(
        AuditEvent(
            campus_id=principal.campus_id,
            actor_user_id=principal.user_id,
            action_code="ARENA_APPROVAL_DECIDED",
            target_table="arena_events.approval_nodes",
            target_id=node.id,
            after_state={
                "event_id": str(node.event_id),
                "decision": req.decision,
                "event_status": event.status,
                "booking_status": booking.status,
            },
        )
    )
    await session.commit()

    await temporal_signals.signal_workflow(
        workflow_id=f"approval-dag-{node.event_id}",
        signal_name="node_decided",
        arg={
            "node_id": str(node.id),
            "decision": req.decision,
            "decided_by": str(principal.user_id),
            "comment": req.comment,
        },
    )

    return DecideApprovalResponse(
        node_id=node.id,
        event_id=node.event_id,
        decision=node.decision,
        event_status=event.status,
        booking_status=booking.status,
    )


async def issue_event_pass(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    event_id: UUID,
    req: IssueEventPassRequest,
) -> EventPassResponse:
    """Mint an Arena Event QR pass for an approved event."""
    event = (await session.execute(select(Event).where(Event.id == event_id))).scalar_one_or_none()
    if event is None:
        raise AppProblemError(
            status=404,
            code="EVENT_NOT_FOUND",
            title="Event Not Found",
            detail="Target event not found.",
        )
    if event.status not in ("APPROVED", "LIVE"):
        raise AppProblemError(
            status=409,
            code="EVENT_NOT_APPROVED",
            title="Event Not Approved",
            detail="Passes can only be minted for APPROVED or LIVE events.",
        )

    raw_code = secrets.token_urlsafe(24)
    pass_row = EventPass(
        campus_id=principal.campus_id,
        event_id=event_id,
        user_id=req.user_id or principal.user_id,
        guest_name=req.guest_name,
        pass_code_hash=hash_sha256_text(raw_code),
    )
    session.add(pass_row)
    await session.flush()
    return EventPassResponse(
        pass_id=pass_row.id,
        event_id=event_id,
        pass_code=raw_code,
        checked_in_at=pass_row.checked_in_at,
    )


async def checkin_event_pass(
    *,
    session: AsyncSession,
    event_id: UUID,
    pass_id: UUID,
) -> EventPassResponse:
    """Mark event pass checked in at gate (enables EVENT_OD auto-verification)."""
    pass_row = (
        await session.execute(
            select(EventPass).where(
                EventPass.id == pass_id,
                EventPass.event_id == event_id,
            )
        )
    ).scalar_one_or_none()
    if pass_row is None:
        raise AppProblemError(
            status=404,
            code="EVENT_PASS_NOT_FOUND",
            title="Event Pass Not Found",
            detail="Event pass does not exist in campus tenant.",
        )
    if pass_row.checked_in_at is None:
        pass_row.checked_in_at = datetime.now(UTC)
        await session.flush()
    return EventPassResponse(
        pass_id=pass_row.id,
        event_id=event_id,
        pass_code="REDACTED",
        checked_in_at=pass_row.checked_in_at,
    )


async def close_event_and_enqueue_certificates(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    event_id: UUID,
) -> CloseEventResponse:
    """Close event and enqueue CertificateMintWorkflow via ops_sla.temporal_outbox."""
    event = (
        await session.execute(select(Event).where(Event.id == event_id).with_for_update())
    ).scalar_one_or_none()
    if event is None:
        raise AppProblemError(
            status=404,
            code="EVENT_NOT_FOUND",
            title="Event Not Found",
            detail="Event not found in campus tenant.",
        )

    event.status = "COMPLETED"
    wf_id = f"cert-mint-{event.id}"
    existing: Any = (
        await session.execute(
            select(TemporalOutbox.id).where(TemporalOutbox.workflow_id == wf_id)
        )
    ).first()
    if existing is None:
        session.add(
            TemporalOutbox(
                campus_id=principal.campus_id,
                workflow_type="CertificateMintWorkflow",
                workflow_id=wf_id,
                task_queue=settings.temporal_task_queue,
                payload={
                    "event_id": str(event.id),
                    "campus_id": str(principal.campus_id),
                    "event_title": event.title,
                },
            )
        )
    await session.flush()
    return CloseEventResponse(
        event_id=event.id,
        status=event.status,
        certificate_workflow_id=wf_id,
    )


async def list_venues(*, session: AsyncSession) -> VenueListResponse:
    """List campus venues under RLS."""
    rows = (
        await session.execute(
            text(
                """
                SELECT id, code, name, capacity
                FROM arena_events.venues
                ORDER BY code ASC
                """
            )
        )
    ).mappings().all()
    return VenueListResponse(
        venues=[
            VenueSummary(
                venue_id=r["id"],
                code=str(r["code"]),
                name=str(r["name"]),
                capacity=int(r["capacity"]),
            )
            for r in rows
        ]
    )


async def list_events(*, session: AsyncSession) -> EventListResponse:
    """List campus events, venue bookings, and parallel approval DAG nodes under RLS."""
    ev_rows = (
        await session.execute(
            text(
                """
                SELECT e.id AS event_id, e.title, e.scope, e.status,
                       e.is_od_eligible, e.budget_inr,
                       lower(e.event_window) AS event_start,
                       upper(e.event_window) AS event_end,
                       vb.status AS booking_status,
                       v.id AS venue_id, v.code AS venue_code, v.name AS venue_name
                FROM arena_events.events e
                LEFT JOIN arena_events.venue_bookings vb ON vb.event_id = e.id
                LEFT JOIN arena_events.venues v ON v.id = vb.venue_id
                ORDER BY lower(e.event_window) DESC
                LIMIT 40
                """
            )
        )
    ).mappings().all()

    event_ids = [r["event_id"] for r in ev_rows]
    nodes_by_event: dict[UUID, list[ApprovalNodeSummary]] = {eid: [] for eid in event_ids}
    if event_ids:
        node_rows = (
            await session.execute(
                select(ApprovalNode)
                .where(ApprovalNode.event_id.in_(event_ids))
                .order_by(ApprovalNode.id)
            )
        ).scalars().all()
        for n in node_rows:
            nodes_by_event.setdefault(n.event_id, []).append(
                ApprovalNodeSummary(
                    node_id=n.id,
                    stage_name=n.stage_name,
                    approver_role=n.approver_role,
                    depends_on_node_ids=list(n.depends_on_node_ids),
                    decision=n.decision,
                )
            )

    return EventListResponse(
        events=[
            EventSummary(
                event_id=r["event_id"],
                title=str(r["title"]),
                scope=str(r["scope"]),
                status=str(r["status"]),
                booking_status=str(r["booking_status"]) if r["booking_status"] else None,
                venue_id=r["venue_id"],
                venue_code=str(r["venue_code"]) if r["venue_code"] else None,
                venue_name=str(r["venue_name"]) if r["venue_name"] else None,
                event_start=r["event_start"],
                event_end=r["event_end"],
                is_od_eligible=bool(r["is_od_eligible"]),
                budget_inr=Decimal(str(r["budget_inr"])),
                approval_nodes=nodes_by_event.get(r["event_id"], []),
            )
            for r in ev_rows
        ]
    )
