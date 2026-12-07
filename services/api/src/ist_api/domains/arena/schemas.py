"""Pydantic 2.14.4 schemas for Arena Events, GiST Venue Bookings & Parallel Approval DAGs."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from ist_api.domains.identity.models import RoleTier


class ApprovalStageInput(BaseModel):
    stage_name: str = Field(min_length=2, max_length=100)
    approver_role: RoleTier
    depends_on_indices: list[int] = Field(default_factory=list)
    assigned_to: UUID | None = None


class CreateEventRequest(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    scope: Literal[
        "CLUB_MEETUP",
        "HACKATHON",
        "FLAGSHIP_FEST",
        "ACADEMIC_SEMINAR",
        "CROSS_CAMPUS",
    ]
    venue_id: UUID
    event_start: datetime
    event_end: datetime
    is_od_eligible: bool = False
    budget_inr: Decimal = Field(default=Decimal("0.00"), ge=0)
    approval_stages: list[ApprovalStageInput] | None = None


class ApprovalNodeSummary(BaseModel):
    node_id: UUID
    stage_name: str
    approver_role: RoleTier
    depends_on_node_ids: list[UUID]
    decision: str


class CreateEventResponse(BaseModel):
    event_id: UUID
    booking_id: UUID
    venue_id: UUID
    status: str
    booking_status: str
    workflow_id: str
    approval_nodes: list[ApprovalNodeSummary]


class DecideApprovalRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    comment: str | None = Field(default=None, max_length=500)


class DecideApprovalResponse(BaseModel):
    node_id: UUID
    event_id: UUID
    decision: str
    event_status: str
    booking_status: str


class IssueEventPassRequest(BaseModel):
    user_id: UUID | None = None
    guest_name: str | None = Field(default=None, max_length=160)


class EventPassResponse(BaseModel):
    pass_id: UUID
    event_id: UUID
    pass_code: str
    checked_in_at: datetime | None = None


class CloseEventResponse(BaseModel):
    event_id: UUID
    status: str
    certificate_workflow_id: str


class VenueSummary(BaseModel):
    venue_id: UUID
    code: str
    name: str
    capacity: int


class VenueListResponse(BaseModel):
    venues: list[VenueSummary] = Field(default_factory=list)


class EventSummary(BaseModel):
    event_id: UUID
    title: str
    scope: str
    status: str
    booking_status: str | None = None
    venue_id: UUID | None = None
    venue_code: str | None = None
    venue_name: str | None = None
    event_start: datetime
    event_end: datetime
    is_od_eligible: bool
    budget_inr: Decimal
    approval_nodes: list[ApprovalNodeSummary] = Field(default_factory=list)


class EventListResponse(BaseModel):
    events: list[EventSummary] = Field(default_factory=list)
