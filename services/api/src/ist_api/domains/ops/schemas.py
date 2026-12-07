"""Pydantic 2.14.4 schemas for Ops Broadcasts, SLA Tickets, and Live SLA Radar."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class CreateBroadcastRequest(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    body_md: str = Field(min_length=3, max_length=8000)
    target_cohort_id: UUID | None = None
    action_schema: dict[str, Any] = Field(default_factory=dict)
    expires_at: datetime | None = None


class CreateBroadcastResponse(BaseModel):
    broadcast_id: UUID
    title: str
    created_at: datetime


class BroadcastRespondRequest(BaseModel):
    action_taken: str = Field(min_length=1, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)


class BroadcastRespondResponse(BaseModel):
    broadcast_id: UUID
    user_id: UUID
    action_taken: str
    responded_at: datetime


class NudgeUnreadResponse(BaseModel):
    broadcast_id: UUID
    nudged_user_ids: list[UUID]
    nudged_count: int


class CreateTicketRequest(BaseModel):
    venue_id: UUID | None = None
    category: Literal["LAB_HARDWARE", "HOSTEL", "MESS", "NETWORK", "ACADEMIC"]
    severity: Literal["P1_CRITICAL", "P2_HIGH", "P3_STANDARD"]
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=5, max_length=4000)
    photo_s3_keys: list[str] = Field(default_factory=list, max_length=5)


class TicketResponse(BaseModel):
    ticket_id: UUID
    campus_id: UUID
    category: str
    severity: str
    title: str
    status: str
    escalation_level: int
    sla_due_at: datetime
    workflow_id: str
    created_at: datetime


class ResolveTicketResponse(BaseModel):
    ticket_id: UUID
    status: str
    resolved_at: datetime


class BroadcastSummary(BaseModel):
    broadcast_id: UUID
    title: str
    body_md: str
    action_schema: dict[str, Any]
    created_at: datetime
    expires_at: datetime | None = None
    my_action_taken: str | None = None
    responded_at: datetime | None = None
    response_count: int = 0


class BroadcastListResponse(BaseModel):
    broadcasts: list[BroadcastSummary] = Field(default_factory=list)


class TicketListResponse(BaseModel):
    tickets: list[TicketResponse] = Field(default_factory=list)
