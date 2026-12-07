"""Pydantic v2 contracts for IST Forge domain."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

RepoVisibility = Literal["PRIVATE", "CAMPUS", "CROSS_CAMPUS", "PUBLIC_MIRROR"]
CiStatus = Literal["PENDING", "PASSED", "FAILED"]


class ProvisionRepoRequest(BaseModel):
    """Request to auto-provision a headless Forgejo v15 repository."""

    repo_name: str = Field(min_length=2, max_length=64)
    template_slug: str = Field(default="ist-starter-python", max_length=64)
    course_id: UUID | None = None
    visibility: RepoVisibility = "CAMPUS"
    description: str = Field(default="IST OS Builder Repository", max_length=300)


class RepositorySummary(BaseModel):
    """Repository telemetry card (never exposes encrypted PAT secrets)."""

    id: UUID
    campus_id: UUID
    forgejo_repo_id: int
    owner_user_id: UUID | None
    course_id: UUID | None
    repo_full_name: str
    visibility: RepoVisibility
    github_mirror_url: str | None
    default_branch: str
    template_slug: str | None
    latest_commit_sha: str | None
    latest_ci_status: CiStatus | None
    ci_score_pct: Decimal | None
    updated_at: datetime


class PowArtifactSummary(BaseModel):
    """Verified Proof-of-Work artifact feeding IST Pulse & builder profiles."""

    id: UUID
    campus_id: UUID
    user_id: UUID
    artifact_type: str
    source_ref_id: str
    title: str
    skills_extracted: list[str]
    recruiter_visible: bool
    verified_at: datetime


class ForgeWorkspaceResponse(BaseModel):
    """Caller's IST Forge repositories and verified PoW artifacts."""

    repositories: list[RepositorySummary]
    pow_artifacts: list[PowArtifactSummary]


class ForgeWebhookAckResponse(BaseModel):
    """202 Accepted acknowledgement for HMAC-verified Forgejo webhooks."""

    status: Literal["accepted", "duplicate"]
    delivery_id: str
    event_type: str


class SandboxGradeRequest(BaseModel):
    """Trigger isolated CI grading run inside Firecracker (prod) or Hardened Docker (dev)."""

    script_source: str = Field(min_length=1, max_length=32_000)
    skills: list[str] = Field(default_factory=list, max_length=20)
    timeout_sec: int = Field(default=10, ge=1, le=90)


class SandboxGradeResponse(BaseModel):
    """Result of isolated sandbox grading execution."""

    repository_id: UUID
    status: Literal["PASSED", "FAILED"]
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    duration_ms: int
    driver: str
    pow_artifact_id: UUID | None = None


class PrRubricRequest(BaseModel):
    """Faculty / Industry Mentor inline PR rubric grading request."""

    repository_id: UUID
    student_user_id: UUID | None = None
    rubric_score_pct: Decimal = Field(ge=Decimal("0"), le=Decimal("100"))
    criteria: dict[str, Any] = Field(default_factory=dict)
    feedback_md: str = Field(min_length=1, max_length=4000)
    skills: list[str] = Field(default_factory=list, max_length=20)


class PrRubricResponse(BaseModel):
    """Recorded faculty PR rubric + minted CI_ASSIGNMENT_PASS PoW artifact."""

    rubric_id: UUID
    repository_id: UUID
    pr_number: int
    rubric_score_pct: Decimal
    pow_artifact_id: UUID
    created_at: datetime


class GitHubMirrorRequest(BaseModel):
    """1-click public GitHub mirror configuration with scoped personal access token."""

    github_repo_url: str = Field(min_length=12, max_length=300)
    github_pat: str = Field(min_length=8, max_length=256)


class GitHubMirrorResponse(BaseModel):
    """Mirror status response (encrypted PAT is strictly write-only)."""

    repository_id: UUID
    github_mirror_url: str
    visibility: RepoVisibility
    queued: bool
