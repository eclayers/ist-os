"""Pydantic v2 contracts for IST Pulse cross-campus social graph & Guilds."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

PulsePostType = Literal["SHIPPED", "TEARDOWN_TIL", "LOOKING_FOR_BUILDERS", "CAMPUS_CULTURE"]
FeedRankingMode = Literal["CHRONOLOGICAL_ONLY", "VECTOR_ITERATIVE"]


class CreateGuildRequest(BaseModel):
    """Create a cross-campus engineering or creative Guild."""

    slug: str = Field(min_length=2, max_length=48)
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(min_length=4, max_length=500)
    forge_org_slug: str | None = Field(default=None, max_length=64)


class GuildSummary(BaseModel):
    """Cross-campus Guild summary."""

    id: UUID
    slug: str
    name: str
    description: str
    forge_org_slug: str | None
    member_count: int
    is_member: bool
    created_at: datetime


class GuildListResponse(BaseModel):
    """List of cross-campus Guilds."""

    guilds: list[GuildSummary]


class CreatePulsePostRequest(BaseModel):
    """Publish a typed builder post onto IST Pulse."""

    post_type: PulsePostType
    title: str = Field(min_length=3, max_length=180)
    body_md: str = Field(min_length=3, max_length=8000)
    guild_id: UUID | None = None
    linked_repo_id: UUID | None = None
    live_demo_url: str | None = Field(default=None, max_length=300)
    lfb_roles_needed: list[str] = Field(default_factory=list, max_length=12)
    is_academic_safe: bool = False
    is_cross_campus: bool = True


class LinkedForgeTelemetry(BaseModel):
    """Live IST Forge repository & CI telemetry attached to Pulse builder cards."""

    repository_id: UUID
    repo_full_name: str
    latest_ci_status: str | None
    ci_score_pct: Decimal | None
    latest_commit_sha: str | None
    updated_at: datetime


class PulsePostSummary(BaseModel):
    """Typed IST Pulse post card with optional attached Forge telemetry."""

    id: UUID
    campus_id: UUID
    author_id: UUID
    author_display_name: str
    author_campus_code: str
    guild_id: UUID | None
    post_type: PulsePostType
    title: str
    body_md: str
    linked_repo_id: UUID | None
    forge_telemetry: LinkedForgeTelemetry | None = None
    lfb_roles_needed: list[str]
    is_academic_safe: bool
    is_cross_campus: bool
    created_at: datetime


class PulseFeedResponse(BaseModel):
    """DPDP-compliant, Exam-Lens-aware Pulse feed response."""

    posts: list[PulsePostSummary]
    ranking_mode: FeedRankingMode
    exam_focus_muted: bool
    behavioral_profiling_active: bool
    cached_post_ids_count: int


class MatchmakingCandidate(BaseModel):
    """pgvector 0.8.7 iterative HNSW cross-campus matchmaking recommendation."""

    source_type: str
    source_id: UUID
    section_title: str
    content_text: str
    similarity_score: float


class PulseMatchmakingResponse(BaseModel):
    """Cross-campus LFB & Guild matchmaking results (strictly disabled for minors)."""

    ranking_mode: FeedRankingMode
    behavioral_profiling_active: bool
    candidates: list[MatchmakingCandidate]
