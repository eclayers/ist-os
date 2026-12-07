"""Ops domain service: Actionable Broadcasts, Unread Nudges, and SLA Tickets + Outbox."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.config import settings
from ist_api.core.errors import AppProblemError
from ist_api.core.security import AuthPrincipal
from ist_api.core.temporal import TemporalSignalClient
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.audit.models import AuditEvent
from ist_api.domains.ops.models import Broadcast, TemporalOutbox, Ticket
from ist_api.domains.ops.schemas import (
    BroadcastRespondRequest,
    BroadcastRespondResponse,
    CreateBroadcastRequest,
    CreateBroadcastResponse,
    CreateTicketRequest,
    NudgeUnreadResponse,
    ResolveTicketResponse,
    TicketResponse,
)

_SLA_HOURS: dict[str, int] = {
    "P1_CRITICAL": 4,
    "P2_HIGH": 24,
    "P3_STANDARD": 72,
}


async def create_broadcast(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    req: CreateBroadcastRequest,
) -> CreateBroadcastResponse:
    """Create an actionable JSON broadcast card."""
    card = Broadcast(
        campus_id=principal.campus_id,
        sender_id=principal.user_id,
        target_cohort_id=req.target_cohort_id,
        title=req.title,
        body_md=req.body_md,
        action_schema=req.action_schema,
        expires_at=req.expires_at,
    )
    session.add(card)
    await session.flush()
    return CreateBroadcastResponse(
        broadcast_id=card.id,
        title=card.title,
        created_at=card.created_at,
    )


async def respond_to_broadcast(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    broadcast_id: UUID,
    req: BroadcastRespondRequest,
) -> BroadcastRespondResponse:
    """Record user response to an actionable broadcast card."""
    card = (
        await session.execute(select(Broadcast).where(Broadcast.id == broadcast_id))
    ).scalar_one_or_none()
    if card is None:
        raise AppProblemError(
            status=404,
            code="BROADCAST_NOT_FOUND",
            title="Broadcast Not Found",
            detail="Broadcast card does not exist in campus tenant.",
        )

    res = (
        await session.execute(
            text(
                """
                INSERT INTO ops_sla.broadcast_responses (
                    broadcast_id, campus_id, user_id, action_taken, payload
                )
                VALUES (:bid, :cid, :uid, :act, CAST(:payload AS jsonb))
                ON CONFLICT (broadcast_id, user_id)
                DO UPDATE SET
                    action_taken = EXCLUDED.action_taken,
                    payload = EXCLUDED.payload,
                    responded_at = now()
                RETURNING responded_at
                """
            ),
            {
                "bid": broadcast_id,
                "cid": principal.campus_id,
                "uid": principal.user_id,
                "act": req.action_taken,
                "payload": json.dumps(req.payload),
            },
        )
    ).first()
    assert res is not None
    return BroadcastRespondResponse(
        broadcast_id=broadcast_id,
        user_id=principal.user_id,
        action_taken=req.action_taken,
        responded_at=res[0],
    )


async def nudge_unread_broadcast(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    broadcast_id: UUID,
) -> NudgeUnreadResponse:
    """Target strictly non-responding campus/cohort users for unread nudge."""
    card = (
        await session.execute(select(Broadcast).where(Broadcast.id == broadcast_id))
    ).scalar_one_or_none()
    if card is None:
        raise AppProblemError(
            status=404,
            code="BROADCAST_NOT_FOUND",
            title="Broadcast Not Found",
            detail="Broadcast card does not exist in campus tenant.",
        )

    if card.target_cohort_id is not None:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT DISTINCT bm.student_id
                    FROM academics.batch_memberships bm
                    JOIN academics.student_batches sb ON sb.id = bm.batch_id
                    WHERE sb.cohort_id = :cohort_id
                      AND NOT EXISTS (
                          SELECT 1 FROM ops_sla.broadcast_responses br
                          WHERE br.broadcast_id = :bid AND br.user_id = bm.student_id
                      )
                    """
                ),
                {"cohort_id": card.target_cohort_id, "bid": broadcast_id},
            )
        ).all()
    else:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT u.id
                    FROM identity.users u
                    WHERE u.is_active = true
                      AND u.id <> :sender_id
                      AND NOT EXISTS (
                          SELECT 1 FROM ops_sla.broadcast_responses br
                          WHERE br.broadcast_id = :bid AND br.user_id = u.id
                      )
                    """
                ),
                {"sender_id": card.sender_id, "bid": broadcast_id},
            )
        ).all()

    targets = [row[0] for row in rows]
    session.add(
        AuditEvent(
            campus_id=principal.campus_id,
            actor_user_id=principal.user_id,
            action_code="BROADCAST_NUDGE_UNREAD",
            target_table="ops_sla.broadcasts",
            target_id=broadcast_id,
            after_state={"nudged_count": len(targets)},
        )
    )
    await session.flush()

    return NudgeUnreadResponse(
        broadcast_id=broadcast_id,
        nudged_user_ids=targets,
        nudged_count=len(targets),
    )


async def create_sla_ticket(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    req: CreateTicketRequest,
    valkey: ValkeyClient,
) -> TicketResponse:
    """Create SLA-tracked ticket + temporal_outbox in 1 TX, then update Valkey ZSET + Pub/Sub."""
    now = datetime.now(UTC)
    sla_hours = _SLA_HOURS[req.severity]
    sla_due_at = now + timedelta(hours=sla_hours)

    ticket = Ticket(
        campus_id=principal.campus_id,
        reporter_id=principal.user_id,
        venue_id=req.venue_id,
        category=req.category,
        severity=req.severity,
        title=req.title,
        description=req.description,
        photo_s3_keys=req.photo_s3_keys,
        status="OPEN",
        escalation_level=0,
        sla_due_at=sla_due_at,
    )
    session.add(ticket)
    await session.flush()

    workflow_id = f"ticket-sla-{ticket.id}"
    session.add(
        TemporalOutbox(
            campus_id=principal.campus_id,
            workflow_type="TicketSLAWorkflow",
            workflow_id=workflow_id,
            task_queue=settings.temporal_task_queue,
            payload={
                "ticket_id": str(ticket.id),
                "campus_id": str(principal.campus_id),
                "severity": req.severity,
                "sla_hours": sla_hours,
                "sla_due_at_iso": sla_due_at.isoformat(),
            },
        )
    )
    await session.commit()

    await valkey.upsert_sla_deadline(
        str(principal.campus_id),
        str(ticket.id),
        sla_due_at.timestamp(),
    )
    await valkey.publish_ops_sla_event(
        str(principal.campus_id),
        json.dumps(
            {
                "type": "TICKET_CREATED",
                "ticket_id": str(ticket.id),
                "severity": ticket.severity,
                "escalation_level": 0,
                "sla_due_at": sla_due_at.isoformat(),
            }
        ),
    )

    return TicketResponse(
        ticket_id=ticket.id,
        campus_id=ticket.campus_id,
        category=ticket.category,
        severity=ticket.severity,
        title=ticket.title,
        status=ticket.status,
        escalation_level=ticket.escalation_level,
        sla_due_at=ticket.sla_due_at,
        workflow_id=workflow_id,
        created_at=ticket.created_at,
    )


async def get_ticket_by_id(
    *,
    session: AsyncSession,
    ticket_id: UUID,
) -> TicketResponse:
    """Fetch a single ticket strictly inside SET LOCAL RLS scope."""
    ticket = (
        await session.execute(select(Ticket).where(Ticket.id == ticket_id))
    ).scalar_one_or_none()
    if ticket is None:
        raise AppProblemError(
            status=404,
            code="TICKET_NOT_FOUND",
            title="Ticket Not Found",
            detail="Ticket does not exist in your campus tenant.",
        )
    return TicketResponse(
        ticket_id=ticket.id,
        campus_id=ticket.campus_id,
        category=ticket.category,
        severity=ticket.severity,
        title=ticket.title,
        status=ticket.status,
        escalation_level=ticket.escalation_level,
        sla_due_at=ticket.sla_due_at,
        workflow_id=f"ticket-sla-{ticket.id}",
        created_at=ticket.created_at,
    )


async def resolve_sla_ticket(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    ticket_id: UUID,
    valkey: ValkeyClient,
    temporal_signals: TemporalSignalClient,
) -> ResolveTicketResponse:
    """Resolve ticket, clear Valkey watchdog ZSET, and signal TicketSLAWorkflow."""
    ticket = (
        await session.execute(select(Ticket).where(Ticket.id == ticket_id).with_for_update())
    ).scalar_one_or_none()
    if ticket is None:
        raise AppProblemError(
            status=404,
            code="TICKET_NOT_FOUND",
            title="Ticket Not Found",
            detail="Ticket does not exist in campus tenant.",
        )

    now = datetime.now(UTC)
    ticket.status = "RESOLVED"
    ticket.resolved_at = now
    await session.commit()

    await valkey.remove_sla_deadline(str(principal.campus_id), str(ticket_id))
    await valkey.publish_ops_sla_event(
        str(principal.campus_id),
        json.dumps(
            {
                "type": "TICKET_RESOLVED",
                "ticket_id": str(ticket_id),
                "resolved_at": now.isoformat(),
            }
        ),
    )
    await temporal_signals.signal_workflow(
        workflow_id=f"ticket-sla-{ticket_id}",
        signal_name="ticket_resolved",
        arg=str(principal.user_id),
    )

    return ResolveTicketResponse(
        ticket_id=ticket_id,
        status=ticket.status,
        resolved_at=now,
    )
