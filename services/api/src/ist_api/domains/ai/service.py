"""Ambient AI service: HITL LangGraph Copilot, Model Armor auditing, OCR & Radar Briefs."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.config import settings
from ist_api.core.db import AsyncSessionFactory, rls_transaction
from ist_api.core.errors import AppProblemError
from ist_api.core.security import AuthPrincipal
from ist_api.core.storage import S3StorageClient
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.ai.circuit_breaker import ai_circuit_breaker
from ist_api.domains.ai.graph import build_copilot_graph
from ist_api.domains.ai.model_armor import model_armor_guard
from ist_api.domains.ai.provider import get_gemini_provider
from ist_api.domains.ai.rag import (
    _build_or_tsquery,
    hybrid_policy_rag_search,
    pg_trgm_fallback_search,
)
from ist_api.domains.ai.redaction import redact_pii
from ist_api.domains.ai.schemas import (
    CopilotActionType,
    CopilotExecuteRequest,
    CopilotExecuteResponse,
    CopilotPlanRequest,
    CopilotPlanResponse,
    CopilotReadResult,
    OcrExtractRequest,
    OcrExtractResponse,
    ProposedActionCard,
    RadarBriefListResponse,
    RadarBriefSummary,
    RagCitation,
    RagQueryRequest,
    RagQueryResponse,
)
from ist_api.domains.ai.tools import assert_tool_rbac, parse_uuid_or_none
from ist_api.domains.arena import service as arena_service
from ist_api.domains.arena.schemas import CreateEventRequest
from ist_api.domains.attendance import service as attendance_service
from ist_api.domains.attendance.schemas import ExemptionRequestCreate
from ist_api.domains.audit.models import AuditEvent
from ist_api.domains.identity.models import RoleTier
from ist_api.domains.ops import service as ops_service
from ist_api.domains.ops.schemas import CreateBroadcastRequest, CreateTicketRequest

_COPILOT_GRAPH = build_copilot_graph()


async def _record_audit_standalone(
    *,
    principal: AuthPrincipal,
    action_code: str,
    target_table: str,
    target_id: UUID,
    after_state: dict[str, Any],
) -> None:
    """Persist an immutable zero-PII audit event in its own committed RLS transaction."""
    async with rls_transaction(
        campus_id=principal.campus_id,
        user_id=principal.user_id,
        cross_campus=principal.cross_campus_allowed,
        session_factory=AsyncSessionFactory,
    ) as audit_session:
        audit_session.add(
            AuditEvent(
                campus_id=principal.campus_id,
                actor_user_id=principal.user_id,
                action_code=action_code,
                target_table=target_table,
                target_id=target_id,
                after_state=after_state,
            )
        )


async def _fetch_caller_name(session: AsyncSession, user_id: UUID) -> tuple[str, ...]:
    row = (
        await session.execute(
            text("SELECT full_name FROM identity.users WHERE id = :uid LIMIT 1"),
            {"uid": user_id},
        )
    ).first()
    if row is None or not row[0]:
        return ()
    return (str(row[0]),)


async def plan_copilot_action(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    valkey: ValkeyClient,
    req: CopilotPlanRequest,
) -> CopilotPlanResponse:
    """Screen prompt via Model Armor, redact PII, and plan read or HITL interrupt() action."""
    t0 = time.perf_counter()
    provider = get_gemini_provider()

    try:
        await model_armor_guard.check_input(req.query, source="COPILOT_PLAN")
    except AppProblemError as exc:
        if exc.code == "AI_SAFETY_BLOCKED":
            await _record_audit_standalone(
                principal=principal,
                action_code="AI_SAFETY_BLOCKED",
                target_table="audit.events",
                target_id=uuid4(),
                after_state={
                    "model": settings.gemini_flash_model,
                    "latency_ms": max(1, int((time.perf_counter() - t0) * 1000)),
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "safety_verdict": "BLOCKED",
                    "rule_id": (exc.meta or {}).get("rule_id"),
                },
            )
        raise

    if ai_circuit_breaker.is_open():
        redacted_fb, fb_redactions = redact_pii(req.query)
        tsquery_expr, _ = _build_or_tsquery(redacted_fb)
        fb_outcome = await pg_trgm_fallback_search(
            session=session,
            redacted_query=redacted_fb,
            tsquery_expr=tsquery_expr,
            top_k=5,
            t0=t0,
        )
        fb_latency = max(1, int((time.perf_counter() - t0) * 1000))
        session.add(
            AuditEvent(
                campus_id=principal.campus_id,
                actor_user_id=principal.user_id,
                action_code="AI_COPILOT_READ",
                target_table="audit.events",
                target_id=uuid4(),
                after_state={
                    "intent": "POLICY_RAG_QA",
                    "model": fb_outcome.model_used,
                    "latency_ms": fb_latency,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "pii_redactions": fb_redactions,
                    "fallback_mode": True,
                    "safety_verdict": "PASSED",
                },
            )
        )
        await session.commit()
        return CopilotPlanResponse(
            status="DEGRADED_FALLBACK",
            intent="POLICY_RAG_QA",
            proposed_action=None,
            read_result=CopilotReadResult(
                intent="POLICY_RAG_QA",
                title="Campus Ordinance & Policy Search (Degraded Fallback)",
                answer_md=fb_outcome.answer_md,
                citations=fb_outcome.citations,
                telemetry=None,
                fallback_mode=True,
                grounded=fb_outcome.grounded,
            ),
            model_used=fb_outcome.model_used,
            latency_ms=fb_latency,
        )

    caller_names = await _fetch_caller_name(session, principal.user_id)
    redacted_query, redaction_count = redact_pii(req.query, extra_names=caller_names)

    thread_id = f"ai-thread-{uuid4()}"
    graph_result = await _COPILOT_GRAPH.ainvoke(
        {
            "redacted_query": redacted_query,
            "caller_names": caller_names,
        },
        config={
            "configurable": {
                "thread_id": thread_id,
                "principal": principal,
                "session": session,
                "provider": provider,
                "guard": model_armor_guard,
                "breaker": ai_circuit_breaker,
            }
        },
    )

    latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
    model_used = str(graph_result.get("model_used", settings.gemini_flash_model))
    input_tokens = int(graph_result.get("input_tokens", 0))
    output_tokens = int(graph_result.get("output_tokens", 0))
    intent = str(graph_result.get("intent", "POLICY_RAG_QA"))

    interrupts = graph_result.get("__interrupt__")
    if interrupts:
        draft = dict(interrupts[0].value)
        proposal_id = uuid4()
        expires_at = datetime.now(UTC) + timedelta(seconds=300)
        action_type = cast(CopilotActionType, draft["action_type"])

        stored_payload = json.dumps(
            {
                "proposal_id": str(proposal_id),
                "thread_id": thread_id,
                "user_id": str(principal.user_id),
                "campus_id": str(principal.campus_id),
                "role_tier": principal.role.value,
                "action_type": action_type,
                "title": str(draft["title"]),
                "summary": str(draft["summary"]),
                "target_endpoint": str(draft["target_endpoint"]),
                "tool_args": dict(draft["tool_args"]),
                "model_used": model_used,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "expires_at": expires_at.isoformat(),
            },
            sort_keys=True,
        )
        await valkey.store_ai_proposal(str(proposal_id), stored_payload, ttl_seconds=300)

        session.add(
            AuditEvent(
                campus_id=principal.campus_id,
                actor_user_id=principal.user_id,
                action_code="AI_COPILOT_PLANNED",
                target_table="audit.events",
                target_id=proposal_id,
                after_state={
                    "intent": intent,
                    "action_type": action_type,
                    "model": model_used,
                    "latency_ms": latency_ms,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "pii_redactions": redaction_count,
                    "safety_verdict": "PASSED",
                },
            )
        )
        await session.commit()

        return CopilotPlanResponse(
            status="AWAITING_CONFIRMATION",
            intent=intent,
            proposed_action=ProposedActionCard(
                proposal_id=proposal_id,
                thread_id=thread_id,
                action_type=action_type,
                title=str(draft["title"]),
                summary=str(draft["summary"]),
                target_endpoint=str(draft["target_endpoint"]),
                tool_args=dict(draft["tool_args"]),
                warnings=[str(w) for w in draft.get("warnings", [])],
                expires_at=expires_at,
            ),
            read_result=None,
            model_used=model_used,
            latency_ms=latency_ms,
        )

    raw_read = dict(graph_result.get("read_result") or {})
    await model_armor_guard.check_output(str(raw_read.get("answer_md", "")))

    fallback_mode = bool(raw_read.get("fallback_mode", False))
    read_model = CopilotReadResult(
        intent=str(raw_read.get("intent", intent)),
        title=str(raw_read.get("title", "Copilot Telemetry")),
        answer_md=str(raw_read.get("answer_md", "")),
        citations=[RagCitation.model_validate(c) for c in raw_read.get("citations", [])],
        telemetry=raw_read.get("telemetry"),
        fallback_mode=fallback_mode,
        grounded=bool(raw_read.get("grounded", True)),
    )

    session.add(
        AuditEvent(
            campus_id=principal.campus_id,
            actor_user_id=principal.user_id,
            action_code="AI_COPILOT_READ",
            target_table="audit.events",
            target_id=uuid4(),
            after_state={
                "intent": read_model.intent,
                "model": model_used,
                "latency_ms": latency_ms,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "pii_redactions": redaction_count,
                "fallback_mode": fallback_mode,
                "safety_verdict": "PASSED",
            },
        )
    )
    await session.commit()

    return CopilotPlanResponse(
        status="DEGRADED_FALLBACK" if fallback_mode else "READ_COMPLETE",
        intent=read_model.intent,
        proposed_action=None,
        read_result=read_model,
        model_used=model_used,
        latency_ms=latency_ms,
    )


async def execute_copilot_action(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    valkey: ValkeyClient,
    req: CopilotExecuteRequest,
) -> CopilotExecuteResponse:
    """Statelessly consume Valkey ai:proposal:{id} via DELIFEQ and execute under caller RLS."""
    raw_json = await valkey.get_ai_proposal(str(req.proposal_id))
    if raw_json is None:
        raise AppProblemError(
            status=404,
            code="AI_PROPOSAL_NOT_FOUND",
            title="AI Proposal Expired or Not Found",
            detail="Proposal has expired (5-minute TTL) or was already executed.",
        )

    stored = json.loads(raw_json)
    if (
        str(stored.get("user_id")) != str(principal.user_id)
        or str(stored.get("campus_id")) != str(principal.campus_id)
    ):
        raise AppProblemError(
            status=403,
            code="AI_PROPOSAL_FORBIDDEN",
            title="Cross-User Proposal Execution Denied",
            detail="Only the proposing user in the same campus tenant may execute this proposal.",
        )

    action_type = cast(CopilotActionType, stored["action_type"])
    assert_tool_rbac(principal, action_type)

    consumed = await valkey.consume_ai_proposal_if_eq(str(req.proposal_id), raw_json)
    if not consumed:
        raise AppProblemError(
            status=409,
            code="AI_PROPOSAL_ALREADY_EXECUTED",
            title="Proposal Already Consumed",
            detail="This single-use AI proposal was already consumed.",
        )

    if not req.confirm:
        await _record_audit_standalone(
            principal=principal,
            action_code="AI_COPILOT_CANCELLED",
            target_table="audit.events",
            target_id=req.proposal_id,
            after_state={
                "action_type": action_type,
                "safety_verdict": "PASSED",
            },
        )
        return CopilotExecuteResponse(
            proposal_id=req.proposal_id,
            status="CANCELLED",
            action_type=action_type,
            result_id=None,
            result_summary="Proposal cancelled by user; zero database changes applied.",
            result_payload={},
        )

    args = dict(stored.get("tool_args", {}))
    result_id: UUID | None = None
    result_summary = ""
    result_payload: dict[str, Any] = {}
    target_table = "audit.events"

    if action_type == "VENUE_BOOKING":
        ev_req = CreateEventRequest(
            title=str(args["title"]),
            scope=args.get("scope", "ACADEMIC_SEMINAR"),
            venue_id=UUID(str(args["venue_id"])),
            event_start=datetime.fromisoformat(str(args["event_start"])),
            event_end=datetime.fromisoformat(str(args["event_end"])),
            is_od_eligible=bool(args.get("is_od_eligible", True)),
            budget_inr=Decimal(str(args.get("budget_inr", "0.00"))),
        )
        ev_res = await arena_service.create_event_with_booking_and_dag(
            principal=principal, session=session, req=ev_req
        )
        await session.commit()
        result_id = ev_res.event_id
        target_table = "arena_events.venue_bookings"
        result_summary = (
            f"Booked venue (booking {ev_res.booking_id}, status {ev_res.booking_status})."
        )
        result_payload = ev_res.model_dump(mode="json")

    elif action_type == "SLA_TICKET":
        tk_req = CreateTicketRequest(
            venue_id=parse_uuid_or_none(args.get("venue_id")),
            category=args["category"],
            severity=args["severity"],
            title=str(args["title"]),
            description=str(args["description"]),
        )
        tk_res = await ops_service.create_sla_ticket(
            principal=principal, session=session, req=tk_req, valkey=valkey
        )
        result_id = tk_res.ticket_id
        target_table = "ops_sla.tickets"
        result_summary = f"Created {tk_res.severity} SLA ticket {tk_res.ticket_id}."
        result_payload = tk_res.model_dump(mode="json")

    elif action_type == "ACTION_BROADCAST":
        bc_req = CreateBroadcastRequest(
            title=str(args["title"]),
            body_md=str(args["body_md"]),
            target_cohort_id=parse_uuid_or_none(args.get("target_cohort_id")),
            action_schema=dict(args.get("action_schema") or {}),
        )
        bc_res = await ops_service.create_broadcast(
            principal=principal, session=session, req=bc_req
        )
        await session.commit()
        result_id = bc_res.broadcast_id
        target_table = "ops_sla.broadcasts"
        result_summary = f"Published broadcast '{bc_res.title}'."
        result_payload = bc_res.model_dump(mode="json")

    elif action_type == "OD_EXEMPTION":
        ex_req = ExemptionRequestCreate(
            exemption_type=args["exemption_type"],
            event_id=parse_uuid_or_none(args.get("event_id")),
            window_start=datetime.fromisoformat(str(args["window_start"])),
            window_end=datetime.fromisoformat(str(args["window_end"])),
            s3_object_key=args.get("s3_object_key"),
        )
        ex_res = await attendance_service.submit_exemption_request(
            principal=principal, session=session, req=ex_req
        )
        await session.commit()
        result_id = ex_res.exemption_id
        target_table = "attendance.exemption_requests"
        result_summary = f"Submitted {ex_res.exemption_type} ({ex_res.status})."
        result_payload = ex_res.model_dump(mode="json")

    await _record_audit_standalone(
        principal=principal,
        action_code="AI_COPILOT_EXECUTED",
        target_table=target_table,
        target_id=result_id or req.proposal_id,
        after_state={
            "proposal_id": str(req.proposal_id),
            "action_type": action_type,
            "model": stored.get("model_used"),
            "input_tokens": stored.get("input_tokens", 0),
            "output_tokens": stored.get("output_tokens", 0),
            "safety_verdict": "PASSED",
        },
    )

    return CopilotExecuteResponse(
        proposal_id=req.proposal_id,
        status="EXECUTED",
        action_type=action_type,
        result_id=result_id,
        result_summary=result_summary,
        result_payload=result_payload,
    )


async def query_policy_rag(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    req: RagQueryRequest,
) -> RagQueryResponse:
    """Run hybrid halfvec HNSW + tsvector RRF search with audit logging."""
    t0 = time.perf_counter()
    provider = get_gemini_provider()
    caller_names = await _fetch_caller_name(session, principal.user_id)

    try:
        outcome = await hybrid_policy_rag_search(
            session=session,
            provider=provider,
            guard=model_armor_guard,
            breaker=ai_circuit_breaker,
            query=req.query,
            caller_names=caller_names,
            top_k=req.top_k,
        )
    except AppProblemError as exc:
        if exc.code == "AI_SAFETY_BLOCKED":
            await _record_audit_standalone(
                principal=principal,
                action_code="AI_SAFETY_BLOCKED",
                target_table="forge_pulse.ai_embeddings",
                target_id=uuid4(),
                after_state={
                    "model": settings.gemini_flash_model,
                    "latency_ms": max(1, int((time.perf_counter() - t0) * 1000)),
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "safety_verdict": "BLOCKED",
                    "rule_id": (exc.meta or {}).get("rule_id"),
                },
            )
        raise

    session.add(
        AuditEvent(
            campus_id=principal.campus_id,
            actor_user_id=principal.user_id,
            action_code="AI_RAG_QUERY",
            target_table="forge_pulse.ai_embeddings",
            target_id=uuid4(),
            after_state={
                "grounded": outcome.grounded,
                "citation_count": len(outcome.citations),
                "model": outcome.model_used,
                "latency_ms": outcome.latency_ms,
                "input_tokens": outcome.input_tokens,
                "output_tokens": outcome.output_tokens,
                "fallback_mode": outcome.fallback_mode,
                "safety_verdict": "PASSED",
            },
        )
    )
    await session.commit()

    return RagQueryResponse(
        query=req.query,
        grounded=outcome.grounded,
        answer_md=outcome.answer_md,
        citations=outcome.citations,
        model_used=outcome.model_used,
        latency_ms=outcome.latency_ms,
        fallback_mode=outcome.fallback_mode,
    )


async def extract_exemption_ocr(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    storage: S3StorageClient,
    req: OcrExtractRequest,
) -> OcrExtractResponse:
    """IDOR-safe Multimodal OCR extraction from RustFS/S3 into exemption_requests."""
    t0 = time.perf_counter()
    row = (
        await session.execute(
            text(
                """
                SELECT id, student_id, exemption_type, affected_window,
                       lower(affected_window) AS win_start,
                       upper(affected_window) AS win_end,
                       s3_object_key, status
                FROM attendance.exemption_requests
                WHERE id = :eid
                LIMIT 1
                """
            ),
            {"eid": req.exemption_id},
        )
    ).mappings().first()
    if row is None:
        raise AppProblemError(
            status=404,
            code="EXEMPTION_NOT_FOUND",
            title="Exemption Request Not Found",
            detail="Exemption request does not exist in your campus tenant.",
        )

    if (
        principal.role in (RoleTier.STUDENT, RoleTier.CR_LEAD)
        and row["student_id"] != principal.user_id
    ):
        raise AppProblemError(
            status=403,
            code="EXEMPTION_FORBIDDEN",
            title="Exemption Access Denied",
            detail="Students may only trigger OCR extraction on their own exemption requests.",
        )

    stored_key = row["s3_object_key"]
    if not stored_key:
        raise AppProblemError(
            status=400,
            code="S3_OBJECT_KEY_REQUIRED",
            title="No Attached Certificate",
            detail="Exemption request has no stored S3 object key to extract.",
        )
    stored_key_str = str(stored_key)

    if req.s3_object_key is not None and req.s3_object_key != stored_key_str:
        raise AppProblemError(
            status=403,
            code="S3_OBJECT_KEY_MISMATCH",
            title="S3 Object Key Mismatch",
            detail="Caller-supplied s3_object_key does not match stored exemption object key.",
        )

    expected_prefix = f"campuses/{principal.campus_id}/"
    if not stored_key_str.startswith(expected_prefix):
        raise AppProblemError(
            status=403,
            code="S3_CROSS_TENANT_KEY_FORBIDDEN",
            title="Cross-Tenant S3 Key Blocked",
            detail="Stored object key is outside the caller's campus tenant prefix.",
        )

    raw_bytes, content_type = await storage.get_object_bytes(object_key=stored_key_str)
    decoded_preview = raw_bytes.decode("utf-8", errors="ignore")[:8000]
    await model_armor_guard.check_input(decoded_preview, source="OCR_DOCUMENT")

    provider = get_gemini_provider()
    ocr_res = await provider.extract_medical_ocr(
        data=raw_bytes,
        content_type=content_type,
        affected_start=row["win_start"],
        affected_end=row["win_end"],
    )

    extracted_dict = ocr_res.value.model_dump(mode="json")
    await session.execute(
        text(
            """
            UPDATE attendance.exemption_requests
            SET ocr_extracted_json = CAST(:ocr_json AS jsonb),
                tamper_risk_score = :tamper
            WHERE id = :eid
            """
        ),
        {
            "eid": req.exemption_id,
            "ocr_json": json.dumps(extracted_dict),
            "tamper": Decimal(str(ocr_res.value.tamper_risk_score)),
        },
    )
    latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
    session.add(
        AuditEvent(
            campus_id=principal.campus_id,
            actor_user_id=principal.user_id,
            action_code="AI_OCR_EXTRACTED",
            target_table="attendance.exemption_requests",
            target_id=req.exemption_id,
            after_state={
                "tamper_risk_score": ocr_res.value.tamper_risk_score,
                "anomaly_count": len(ocr_res.value.anomalies),
                "model": ocr_res.model_used,
                "latency_ms": latency_ms,
                "input_tokens": ocr_res.usage.input_tokens,
                "output_tokens": ocr_res.usage.output_tokens,
                "safety_verdict": "PASSED",
            },
        )
    )
    await session.commit()

    return OcrExtractResponse(
        exemption_id=req.exemption_id,
        status=cast(Any, str(row["status"])),
        extracted=ocr_res.value,
        model_used=ocr_res.model_used,
        latency_ms=latency_ms,
    )


async def list_radar_briefs(*, session: AsyncSession) -> RadarBriefListResponse:
    """Return latest campus 3-Point Executive Action Briefs strictly under RLS."""
    rows = (
        await session.execute(
            text(
                """
                SELECT id, campus_id, brief_date, summary_points, detainment_alerts,
                       sla_anomalies, venue_utilization, anon_pulse_themes,
                       dpdp_minors_excluded, exam_focus_suppressed, model_used, created_at
                FROM ops_sla.radar_briefs
                ORDER BY brief_date DESC, created_at DESC
                LIMIT 14
                """
            )
        )
    ).mappings().all()

    return RadarBriefListResponse(
        briefs=[
            RadarBriefSummary(
                brief_id=r["id"],
                campus_id=r["campus_id"],
                brief_date=r["brief_date"],
                summary_points=[str(p) for p in (r["summary_points"] or [])],
                detainment_alerts=[dict(a) for a in (r["detainment_alerts"] or [])],
                sla_anomalies=[dict(a) for a in (r["sla_anomalies"] or [])],
                venue_utilization=[dict(v) for v in (r["venue_utilization"] or [])],
                anon_pulse_themes=[dict(t) for t in (r["anon_pulse_themes"] or [])],
                dpdp_minors_excluded=int(r["dpdp_minors_excluded"]),
                exam_focus_suppressed=bool(r["exam_focus_suppressed"]),
                model_used=str(r["model_used"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]
    )
