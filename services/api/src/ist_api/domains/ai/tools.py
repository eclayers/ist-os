"""Canonical RBAC-enforced AI Copilot tools (server-injected principal + RLS session only)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.errors import AppProblemError
from ist_api.core.security import AuthPrincipal
from ist_api.domains.ai.provider import CopilotIntentPlan
from ist_api.domains.ai.schemas import CopilotActionType
from ist_api.domains.attendance.service import get_safe_bunk_simulator
from ist_api.domains.identity.models import RoleTier

WRITE_INTENT_ACTION_MAP: dict[str, CopilotActionType] = {
    "VENUE_BOOKING": "VENUE_BOOKING",
    "OD_EXEMPTION": "OD_EXEMPTION",
    "SLA_TICKET": "SLA_TICKET",
    "ACTION_BROADCAST": "ACTION_BROADCAST",
}

TOOL_ALLOWED_ROLES: dict[str, frozenset[RoleTier]] = {
    "COPILOT_CAPABILITIES": frozenset(RoleTier),
    "SAFE_BUNK_TELEMETRY": frozenset({RoleTier.STUDENT, RoleTier.CR_LEAD}),
    "POLICY_RAG_QA": frozenset(RoleTier),
    "FIND_FREE_VENUES": frozenset(
        {
            RoleTier.CR_LEAD,
            RoleTier.FACULTY,
            RoleTier.CAMPUS_OPS,
            RoleTier.HOD_DEAN,
            RoleTier.EXEC_MANAGEMENT,
        }
    ),
    "VENUE_BOOKING": frozenset(
        {
            RoleTier.CR_LEAD,
            RoleTier.FACULTY,
            RoleTier.CAMPUS_OPS,
            RoleTier.HOD_DEAN,
        }
    ),
    "OD_EXEMPTION": frozenset({RoleTier.STUDENT, RoleTier.CR_LEAD}),
    "SLA_TICKET": frozenset(RoleTier),
    "ACTION_BROADCAST": frozenset(
        {
            RoleTier.FACULTY,
            RoleTier.CAMPUS_OPS,
            RoleTier.HOD_DEAN,
        }
    ),
}


def assert_tool_rbac(principal: AuthPrincipal, intent: str) -> None:
    """Fail-closed RBAC check using server-verified AuthPrincipal (never LLM-supplied roles)."""
    allowed = TOOL_ALLOWED_ROLES.get(intent, frozenset())
    if principal.role not in allowed:
        raise AppProblemError(
            status=403,
            code="AI_TOOL_FORBIDDEN",
            title="Copilot Tool Authorization Failed",
            detail=f"Role '{principal.role.value}' is not permitted to invoke '{intent}'.",
            meta={"intent": intent, "role": principal.role.value},
        )


_CAPABILITY_DESCRIPTIONS: tuple[tuple[str, str], ...] = (
    (
        "POLICY_RAG_QA",
        "Policy & Ordinance Q&A ([Ordinance §4.2], §5.1, §6.3)",
    ),
    (
        "SAFE_BUNK_TELEMETRY",
        "Safe-Bunk margin & live attendance lookup",
    ),
    (
        "FIND_FREE_VENUES",
        "Find free campus venues by capacity",
    ),
    (
        "SLA_TICKET",
        "Draft SLA facility tickets (1-click HITL confirm)",
    ),
    (
        "OD_EXEMPTION",
        "Draft OD / NISP Founder relief request (1-click HITL confirm)",
    ),
    (
        "VENUE_BOOKING",
        "Draft GiST-locked venue bookings (1-click HITL confirm)",
    ),
    (
        "ACTION_BROADCAST",
        "Draft actionable campus broadcasts (1-click HITL confirm)",
    ),
)


def run_capabilities_help_tool(*, principal: AuthPrincipal) -> dict[str, Any]:
    """Return deterministic role-scoped Copilot capabilities derived from TOOL_ALLOWED_ROLES."""
    allowed_intents: list[str] = []
    bullets: list[str] = []
    for intent_key, description in _CAPABILITY_DESCRIPTIONS:
        if principal.role in TOOL_ALLOWED_ROLES.get(intent_key, frozenset()):
            allowed_intents.append(intent_key)
            bullets.append(f"• {description}")

    answer_md = (
        f"Available ⌘K Copilot actions for {principal.role.value}:\n"
        + "\n".join(bullets)
        + "\nAll database writes pause for your 1-click HITL confirmation."
    )
    return {
        "title": f"⌘K Copilot Capabilities ({principal.role.value})",
        "answer_md": answer_md,
        "telemetry": {
            "role": principal.role.value,
            "allowed_intents": allowed_intents,
        },
    }


async def run_safe_bunk_tool(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
) -> dict[str, Any]:
    """Read-only Safe-Bunk telemetry strictly scoped to caller principal.user_id under RLS."""
    sim = await get_safe_bunk_simulator(principal=principal, session=session)
    return {
        "title": "Live Safe-Bunk Telemetry",
        "answer_md": (
            f"Aggregate attendance: {sim.aggregate_pct}% "
            f"({len(sim.courses)} course(s), condonation floor {sim.condonation_band_min}%)."
        ),
        "telemetry": {
            "eval_mode": sim.eval_mode,
            "aggregate_pct": str(sim.aggregate_pct),
            "courses": [
                {
                    "course_code": c.course_code,
                    "attendance_pct": str(c.attendance_pct),
                    "b_safe": c.b_safe,
                    "r_needed": c.r_needed,
                    "band_status": c.band_status,
                }
                for c in sim.courses
            ],
        },
    }


async def run_find_free_venues_tool(
    *,
    session: AsyncSession,
    min_capacity: int,
) -> dict[str, Any]:
    """Read-only campus venue availability check under RLS."""
    rows = (
        await session.execute(
            text(
                """
                SELECT v.id, v.code, v.name, v.capacity,
                       (
                           SELECT count(*)::int
                           FROM arena_events.venue_bookings vb
                           WHERE vb.venue_id = v.id
                             AND vb.status IN ('HELD', 'CONFIRMED')
                             AND upper(vb.booking_slot) > now()
                       ) AS active_bookings
                FROM arena_events.venues v
                WHERE v.capacity >= :min_cap
                ORDER BY active_bookings ASC, v.capacity DESC
                LIMIT 10
                """
            ),
            {"min_cap": min_capacity},
        )
    ).mappings().all()
    venues = [
        {
            "venue_id": str(r["id"]),
            "code": str(r["code"]),
            "name": str(r["name"]),
            "capacity": int(r["capacity"]),
            "active_bookings": int(r["active_bookings"]),
        }
        for r in rows
    ]
    summary = (
        ", ".join(f"{v['code']} (cap {v['capacity']})" for v in venues[:3])
        if venues
        else "No campus venues match the requested capacity."
    )
    return {
        "title": "Campus Venue Availability",
        "answer_md": f"Available venues: {summary}",
        "telemetry": {"venues": venues},
    }


async def prepare_write_proposal(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    plan: CopilotIntentPlan,
    redacted_query: str,
) -> dict[str, Any]:
    """Read-only validation and normalization of HITL write proposal (ZERO DB mutations)."""
    intent = plan.intent
    assert_tool_rbac(principal, intent)

    if intent == "VENUE_BOOKING":
        code = (plan.venue_code or "AUDI-A").upper()
        venue_row = (
            await session.execute(
                text(
                    """
                    SELECT id, code, name, capacity
                    FROM arena_events.venues
                    WHERE upper(code) = :code
                    LIMIT 1
                    """
                ),
                {"code": code},
            )
        ).mappings().first()
        if venue_row is None:
            venue_row = (
                await session.execute(
                    text(
                        """
                        SELECT id, code, name, capacity
                        FROM arena_events.venues
                        ORDER BY capacity DESC
                        LIMIT 1
                        """
                    )
                )
            ).mappings().first()
        if venue_row is None:
            raise AppProblemError(
                status=404,
                code="VENUE_NOT_FOUND",
                title="No Campus Venue Found",
                detail="No venues are configured in your campus tenant.",
            )

        now = datetime.now(UTC)
        start_dt = (
            datetime.fromisoformat(plan.start_iso)
            if plan.start_iso
            else (now + timedelta(days=1)).replace(hour=16, minute=0, second=0, microsecond=0)
        )
        end_dt = (
            datetime.fromisoformat(plan.end_iso)
            if plan.end_iso
            else start_dt + timedelta(hours=2)
        )
        venue_id = str(venue_row["id"])
        title = (plan.event_title or f"Booking {venue_row['code']}")[:180]
        return {
            "action_type": "VENUE_BOOKING",
            "title": f"Book Venue: {venue_row['code']} ({venue_row['name']})",
            "summary": (
                f"Create event '{title}' and hold {venue_row['code']} "
                f"from {start_dt.isoformat()} to {end_dt.isoformat()}."
            ),
            "target_endpoint": "/api/v1/arena/events",
            "tool_args": {
                "title": title,
                "scope": plan.event_scope,
                "venue_id": venue_id,
                "venue_code": str(venue_row["code"]),
                "event_start": start_dt.isoformat(),
                "event_end": end_dt.isoformat(),
                "is_od_eligible": True,
                "budget_inr": "0.00",
            },
            "warnings": ["Requires explicit 1-click confirmation before GiST venue hold."],
        }

    if intent == "SLA_TICKET":
        sla_venue_id: str | None = None
        if plan.venue_code:
            v_row = (
                await session.execute(
                    text("SELECT id FROM arena_events.venues WHERE upper(code) = :c LIMIT 1"),
                    {"c": plan.venue_code.upper()},
                )
            ).first()
            if v_row is not None:
                sla_venue_id = str(v_row[0])
        title = (plan.ticket_title or redacted_query[:140]).strip()
        if len(title) < 3:
            title = "Campus SLA Operations Ticket"
        desc = (plan.ticket_description or redacted_query).strip()
        if len(desc) < 5:
            desc = f"SLA ticket drafted via ⌘K Copilot: {title}"
        return {
            "action_type": "SLA_TICKET",
            "title": f"Raise {plan.ticket_severity} SLA Ticket ({plan.ticket_category})",
            "summary": (
                f"Open {plan.ticket_severity} ticket '{title}' and start Temporal SLA watchdog."
            ),
            "target_endpoint": "/api/v1/ops/tickets",
            "tool_args": {
                "venue_id": sla_venue_id,
                "category": plan.ticket_category,
                "severity": plan.ticket_severity,
                "title": title[:200],
                "description": desc[:2000],
            },
            "warnings": ["Starts durable TicketSLAWorkflow escalation timer on confirm."],
        }

    if intent == "ACTION_BROADCAST":
        title = (plan.broadcast_title or redacted_query[:120]).strip()
        if len(title) < 3:
            title = "Campus Action Broadcast"
        body = (plan.broadcast_body or redacted_query).strip()
        if len(body) < 3:
            body = title
        cohort_row = (
            await session.execute(
                text("SELECT count(*)::int FROM identity.users WHERE is_active = true")
            )
        ).first()
        audience_count = int(cohort_row[0]) if cohort_row else 0
        return {
            "action_type": "ACTION_BROADCAST",
            "title": "Send Campus Action Broadcast",
            "summary": f"Broadcast '{title}' to ~{audience_count} active campus accounts.",
            "target_endpoint": "/api/v1/ops/broadcasts",
            "tool_args": {
                "title": title[:200],
                "body_md": body[:4000],
                "target_cohort_id": None,
                "action_schema": {"actions": ["ACKNOWLEDGE"]},
            },
            "warnings": [f"Targets {audience_count} campus users upon explicit sign-off."],
        }

    # OD_EXEMPTION
    now = datetime.now(UTC)
    start_dt = datetime.fromisoformat(plan.start_iso) if plan.start_iso else now
    end_dt = (
        datetime.fromisoformat(plan.end_iso)
        if plan.end_iso
        else start_dt + timedelta(hours=2)
    )
    event_id: str | None = None
    if plan.exemption_type == "EVENT_OD":
        pass_row = (
            await session.execute(
                text(
                    """
                    SELECT ep.event_id
                    FROM arena_events.event_passes ep
                    WHERE ep.user_id = :uid AND ep.checked_in_at IS NOT NULL
                    ORDER BY ep.checked_in_at DESC
                    LIMIT 1
                    """
                ),
                {"uid": principal.user_id},
            )
        ).first()
        if pass_row is not None:
            event_id = str(pass_row[0])

    return {
        "action_type": "OD_EXEMPTION",
        "title": f"File {plan.exemption_type} Exemption Request",
        "summary": (
            f"Submit {plan.exemption_type} covering {start_dt.isoformat()} to {end_dt.isoformat()}."
        ),
        "target_endpoint": "/api/v1/attendance/exemptions",
        "tool_args": {
            "exemption_type": plan.exemption_type,
            "event_id": event_id,
            "window_start": start_dt.isoformat(),
            "window_end": end_dt.isoformat(),
        },
        "warnings": ["Leaves exemption PENDING unless event check-in pass is verified."],
    }


def parse_uuid_or_none(val: Any) -> UUID | None:
    if val is None:
        return None
    return UUID(str(val))
