"""Pydantic 2.14.4 schemas for Phase 4B Ambient AI Copilot, Policy RAG, OCR, and Radar."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from ist_api.domains.identity.models import WorkspaceLens

CopilotActionType = Literal[
    "VENUE_BOOKING",
    "OD_EXEMPTION",
    "SLA_TICKET",
    "ACTION_BROADCAST",
]


class CopilotPlanRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    context_room: str | None = Field(default=None, max_length=32)
    active_lens: WorkspaceLens | None = None


class RagCitation(BaseModel):
    embedding_id: UUID
    source_type: str
    section_title: str
    ordinance_ref: str
    similarity: float
    rrf_score: float
    snippet: str


class ProposedActionCard(BaseModel):
    proposal_id: UUID
    thread_id: str
    action_type: CopilotActionType
    title: str
    summary: str
    target_endpoint: str
    tool_args: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    expires_at: datetime
    requires_confirmation: Literal[True] = True


class CopilotReadResult(BaseModel):
    intent: str
    title: str
    answer_md: str
    citations: list[RagCitation] = Field(default_factory=list)
    telemetry: dict[str, Any] | None = None
    fallback_mode: bool = False
    grounded: bool = True


class CopilotPlanResponse(BaseModel):
    status: Literal["READ_COMPLETE", "AWAITING_CONFIRMATION", "DEGRADED_FALLBACK"]
    intent: str
    proposed_action: ProposedActionCard | None = None
    read_result: CopilotReadResult | None = None
    safety_verdict: Literal["PASSED"] = "PASSED"
    model_used: str
    latency_ms: int


class CopilotExecuteRequest(BaseModel):
    proposal_id: UUID
    confirm: bool = True


class CopilotExecuteResponse(BaseModel):
    proposal_id: UUID
    status: Literal["EXECUTED", "CANCELLED"]
    action_type: CopilotActionType
    result_id: UUID | None = None
    result_summary: str
    result_payload: dict[str, Any] = Field(default_factory=dict)


class RagQueryRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=10)


class RagQueryResponse(BaseModel):
    query: str
    grounded: bool
    answer_md: str
    citations: list[RagCitation] = Field(default_factory=list)
    model_used: str
    latency_ms: int
    fallback_mode: bool = False


class OcrExtractionPayload(BaseModel):
    clinic_name: str
    doctor_name: str
    rest_from: str
    rest_to: str
    tamper_risk_score: float = Field(ge=0.0, le=1.0)
    anomalies: list[str] = Field(default_factory=list)


class OcrExtractRequest(BaseModel):
    exemption_id: UUID
    s3_object_key: str | None = Field(default=None, max_length=512)


class OcrExtractResponse(BaseModel):
    exemption_id: UUID
    status: Literal["PENDING", "APPROVED", "REJECTED"]
    extracted: OcrExtractionPayload
    model_used: str
    latency_ms: int


class RadarBriefSummary(BaseModel):
    brief_id: UUID
    campus_id: UUID
    brief_date: date
    summary_points: list[str] = Field(default_factory=list)
    detainment_alerts: list[dict[str, Any]] = Field(default_factory=list)
    sla_anomalies: list[dict[str, Any]] = Field(default_factory=list)
    venue_utilization: list[dict[str, Any]] = Field(default_factory=list)
    anon_pulse_themes: list[dict[str, Any]] = Field(default_factory=list)
    dpdp_minors_excluded: int
    exam_focus_suppressed: bool
    model_used: str
    created_at: datetime


class RadarBriefListResponse(BaseModel):
    briefs: list[RadarBriefSummary] = Field(default_factory=list)
