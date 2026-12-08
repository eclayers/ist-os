"""Pure deterministic workflow/activity contracts (zero I/O imports)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ApprovalNodeSpec:
    node_id: str
    stage_name: str
    approver_role: str
    depends_on_node_ids: list[str] = field(default_factory=list)
    assigned_to: str | None = None


@dataclass
class ApprovalDAGInput:
    event_id: str
    campus_id: str
    booking_id: str
    organizer_id: str
    event_start_iso: str
    event_end_iso: str
    nodes: list[ApprovalNodeSpec]


@dataclass
class NotifyApproverInput:
    campus_id: str
    event_id: str
    node_id: str
    stage_name: str
    approver_role: str
    assigned_to: str | None = None


@dataclass
class FinalizeApprovalInput:
    campus_id: str
    event_id: str
    booking_id: str
    organizer_id: str
    event_start_iso: str
    event_end_iso: str


@dataclass
class RejectApprovalInput:
    campus_id: str
    event_id: str
    booking_id: str
    reason: str = "Approval DAG rejected"


@dataclass
class TicketSLAInput:
    ticket_id: str
    campus_id: str
    severity: str
    sla_hours: int


@dataclass
class TicketEscalationInput:
    ticket_id: str
    campus_id: str
    severity: str


@dataclass
class CertificateMintInput:
    event_id: str
    campus_id: str
    event_title: str


@dataclass
class ForgeWebhookIngestInput:
    campus_id: str
    repository_id: str
    owner_user_id: str | None
    delivery_id: str
    event_type: str
    commit_sha: str
    commit_count: int
    repo_full_name: str


@dataclass
class ForgeGitHubMirrorInput:
    campus_id: str
    repository_id: str
    repo_full_name: str
    github_mirror_url: str


@dataclass
class ExemptionOcrInput:
    exemption_id: str
    campus_id: str


@dataclass
class ExemptionOcrResult:
    exemption_id: str
    status: str
    tamper_risk_score: float
    model_used: str


@dataclass
class PredictiveRadarInput:
    campus_id: str | None = None
    brief_date_iso: str | None = None


@dataclass
class CampusRadarBriefStats:
    minors_excluded: int
    exam_focus_suppressed: bool


@dataclass
class PredictiveRadarResult:
    campuses_processed: int
    total_minors_excluded: int
    exam_focus_suppressed_campuses: int
