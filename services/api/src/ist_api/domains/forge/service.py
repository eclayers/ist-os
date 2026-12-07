"""IST Forge domain service: Headless Forgejo provisioning, HMAC webhooks, Sandbox & PoW."""

from __future__ import annotations

import hashlib
import hmac
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.config import settings
from ist_api.core.db import AsyncSessionFactory, rls_transaction
from ist_api.core.errors import AppProblemError
from ist_api.core.security import AuthPrincipal
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.forge.forgejo_client import (
    ForgejoClient,
    parse_forgejo_webhook_payload,
    sanitize_forge_slug,
)
from ist_api.domains.forge.kms import encrypt_github_pat
from ist_api.domains.forge.models import ForgePrRubric, PowArtifact, Repository
from ist_api.domains.forge.sandbox import get_sandbox_driver
from ist_api.domains.forge.schemas import (
    ForgeWebhookAckResponse,
    ForgeWorkspaceResponse,
    GitHubMirrorRequest,
    GitHubMirrorResponse,
    PowArtifactSummary,
    ProvisionRepoRequest,
    PrRubricRequest,
    PrRubricResponse,
    RepositorySummary,
    SandboxGradeRequest,
    SandboxGradeResponse,
)
from ist_api.domains.identity.models import Campus
from ist_api.domains.ops.models import TemporalOutbox

_ANCHOR_CAMPUS_ID = UUID("019b0000-0000-7000-8000-000000000001")


def _to_repo_summary(repo: Repository) -> RepositorySummary:
    return RepositorySummary(
        id=repo.id,
        campus_id=repo.campus_id,
        forgejo_repo_id=repo.forgejo_repo_id,
        owner_user_id=repo.owner_user_id,
        course_id=repo.course_id,
        repo_full_name=repo.repo_full_name,
        visibility=repo.visibility,  # type: ignore[arg-type]
        github_mirror_url=repo.github_mirror_url,
        default_branch=repo.default_branch,
        template_slug=repo.template_slug,
        latest_commit_sha=repo.latest_commit_sha,
        latest_ci_status=repo.latest_ci_status,  # type: ignore[arg-type]
        ci_score_pct=repo.ci_score_pct,
        updated_at=repo.updated_at,
    )


async def list_forge_workspace(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
) -> ForgeWorkspaceResponse:
    """List tenant repositories and verified Proof-of-Work artifacts."""
    repos = (
        await session.execute(
            select(Repository).order_by(Repository.updated_at.desc()).limit(50)
        )
    ).scalars().all()
    artifacts = (
        await session.execute(
            select(PowArtifact)
            .where(PowArtifact.campus_id == principal.campus_id)
            .order_by(PowArtifact.verified_at.desc())
            .limit(50)
        )
    ).scalars().all()
    return ForgeWorkspaceResponse(
        repositories=[_to_repo_summary(r) for r in repos],
        pow_artifacts=[
            PowArtifactSummary(
                id=a.id,
                campus_id=a.campus_id,
                user_id=a.user_id,
                artifact_type=a.artifact_type,
                source_ref_id=a.source_ref_id,
                title=a.title,
                skills_extracted=list(a.skills_extracted or []),
                recruiter_visible=a.recruiter_visible,
                verified_at=a.verified_at,
            )
            for a in artifacts
        ],
    )


async def provision_repository(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    req: ProvisionRepoRequest,
    forgejo: ForgejoClient | None = None,
) -> RepositorySummary:
    """Auto-provision a private Forgejo v15 repository + webhook + branch protection."""
    campus = (
        await session.execute(select(Campus).where(Campus.id == principal.campus_id))
    ).scalar_one()
    org_slug = sanitize_forge_slug(f"ist-{campus.code}")
    client = forgejo or ForgejoClient()
    provisioned = await client.provision_org_repo(
        org_slug=org_slug,
        org_full_name=f"IST Forge — {campus.name}",
        repo_name=req.repo_name,
        description=req.description,
        private=(req.visibility != "PUBLIC_MIRROR"),
        webhook_url=settings.forgejo_webhook_target_url,
        webhook_secret=settings.forgejo_webhook_secret,
    )

    existing = (
        await session.execute(
            select(Repository).where(
                Repository.forgejo_repo_id == provisioned.forgejo_repo_id
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return _to_repo_summary(existing)

    repo = Repository(
        campus_id=principal.campus_id,
        forgejo_repo_id=provisioned.forgejo_repo_id,
        owner_user_id=principal.user_id,
        course_id=req.course_id,
        repo_full_name=provisioned.repo_full_name,
        visibility=req.visibility,
        default_branch=provisioned.default_branch,
        template_slug=req.template_slug,
        latest_ci_status="PENDING",
    )
    session.add(repo)
    await session.flush()
    return _to_repo_summary(repo)


def verify_forgejo_hmac_signature(raw_body: bytes, signature_header: str | None) -> bool:
    """Constant-time HMAC-SHA256 verification for Forgejo webhook signatures."""
    if not signature_header:
        return False
    provided = signature_header.strip()
    if provided.startswith("sha256="):
        provided = provided[7:]
    expected = hmac.new(
        settings.forgejo_webhook_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, provided.lower())


async def ingest_forgejo_webhook(
    *,
    raw_body: bytes,
    signature_header: str | None,
    delivery_id: str | None,
    event_type: str,
    valkey: ValkeyClient,
) -> ForgeWebhookAckResponse:
    """Verify HMAC-SHA256, deduplicate delivery UUID in Valkey (24h), and enqueue Temporal."""
    if not verify_forgejo_hmac_signature(raw_body, signature_header):
        raise AppProblemError(
            status=401,
            code="FORGE_WEBHOOK_SIGNATURE_INVALID",
            title="Invalid Webhook Signature",
            detail="X-Forgejo-Signature failed constant-time HMAC-SHA256 verification.",
        )

    effective_delivery = (delivery_id or "").strip() or uuid4().hex
    claimed = await valkey.claim_forge_delivery_id(effective_delivery, ttl_seconds=86_400)
    if not claimed:
        return ForgeWebhookAckResponse(
            status="duplicate",
            delivery_id=effective_delivery,
            event_type=event_type,
        )

    payload = parse_forgejo_webhook_payload(raw_body)
    repo_obj = payload.get("repository") or {}
    forgejo_repo_id = repo_obj.get("id")
    repo_full_name = repo_obj.get("full_name")

    # Resolve tenant campus_id safely via RLS cross-campus lookup on ist_app_rw
    async with rls_transaction(
        campus_id=_ANCHOR_CAMPUS_ID,
        cross_campus=True,
        session_factory=AsyncSessionFactory,
    ) as lookup_session:
        row = None
        if forgejo_repo_id is not None:
            row = (
                await lookup_session.execute(
                    select(Repository.id, Repository.campus_id, Repository.owner_user_id).where(
                        Repository.forgejo_repo_id == int(forgejo_repo_id)
                    )
                )
            ).first()
        if row is None and repo_full_name:
            row = (
                await lookup_session.execute(
                    select(Repository.id, Repository.campus_id, Repository.owner_user_id).where(
                        Repository.repo_full_name == str(repo_full_name)
                    )
                )
            ).first()

    if row is None:
        raise AppProblemError(
            status=404,
            code="FORGE_REPOSITORY_NOT_FOUND",
            title="Unknown Forge Repository",
            detail="Webhook repository is not registered in IST Forge.",
        )

    repo_id, campus_id, owner_user_id = row[0], row[1], row[2]
    commit_sha = str(
        payload.get("after")
        or (payload.get("head_commit") or {}).get("id")
        or (payload.get("workflow_run") or {}).get("head_sha")
        or uuid4().hex[:12]
    )
    commit_count = len(payload.get("commits") or []) or 1

    async with rls_transaction(
        campus_id=campus_id,
        user_id=owner_user_id,
        session_factory=AsyncSessionFactory,
    ) as tx:
        outbox = TemporalOutbox(
            campus_id=campus_id,
            workflow_type="ForgeWebhookIngestWorkflow",
            workflow_id=f"forge-webhook-{effective_delivery}",
            task_queue=settings.temporal_task_queue,
            payload={
                "campus_id": str(campus_id),
                "repository_id": str(repo_id),
                "owner_user_id": str(owner_user_id) if owner_user_id else None,
                "delivery_id": effective_delivery,
                "event_type": event_type,
                "commit_sha": commit_sha,
                "commit_count": commit_count,
                "repo_full_name": str(repo_full_name or ""),
            },
        )
        tx.add(outbox)
        await tx.flush()

    return ForgeWebhookAckResponse(
        status="accepted",
        delivery_id=effective_delivery,
        event_type=event_type,
    )


async def grade_submission_in_sandbox(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    repo_id: UUID,
    req: SandboxGradeRequest,
) -> SandboxGradeResponse:
    """Execute untrusted submission in Firecracker (prod) or Hardened Docker (dev/test)."""
    repo = (
        await session.execute(
            select(Repository).where(Repository.id == repo_id).with_for_update()
        )
    ).scalar_one_or_none()
    if repo is None:
        raise AppProblemError(
            status=404,
            code="FORGE_REPOSITORY_NOT_FOUND",
            title="Repository Not Found",
            detail="Target repository not found in campus tenant.",
        )

    driver = get_sandbox_driver()
    result = await driver.run(script_source=req.script_source, timeout_sec=req.timeout_sec)

    repo.latest_ci_status = result.status
    repo.ci_score_pct = Decimal("100.00") if result.status == "PASSED" else Decimal("0.00")

    pow_id: UUID | None = None
    if result.status == "PASSED":
        artifact = PowArtifact(
            campus_id=principal.campus_id,
            user_id=repo.owner_user_id or principal.user_id,
            artifact_type="CI_ASSIGNMENT_PASS",
            source_ref_id=f"sandbox:{repo.id}:{uuid4().hex[:8]}",
            title=f"CI Sandbox Pass: {repo.repo_full_name}",
            skills_extracted=req.skills or ["python", "ci-verified"],
            recruiter_visible=True,
        )
        session.add(artifact)
        await session.flush()
        pow_id = artifact.id
    else:
        await session.flush()

    return SandboxGradeResponse(
        repository_id=repo.id,
        status=result.status,
        exit_code=result.exit_code,
        stdout=result.stdout,
        stderr=result.stderr,
        timed_out=result.timed_out,
        duration_ms=result.duration_ms,
        driver=result.driver,
        pow_artifact_id=pow_id,
    )


async def grade_pr_with_rubric(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    pr_number: int,
    req: PrRubricRequest,
    forgejo: ForgejoClient | None = None,
) -> PrRubricResponse:
    """Attach inline faculty/mentor rubric to a Forge PR and mint verified PoW artifact."""
    repo = (
        await session.execute(
            select(Repository).where(Repository.id == req.repository_id)
        )
    ).scalar_one_or_none()
    if repo is None:
        raise AppProblemError(
            status=404,
            code="FORGE_REPOSITORY_NOT_FOUND",
            title="Repository Not Found",
            detail="Target repository not found in campus tenant.",
        )

    target_student = req.student_user_id or repo.owner_user_id or principal.user_id
    artifact = PowArtifact(
        campus_id=principal.campus_id,
        user_id=target_student,
        artifact_type="CI_ASSIGNMENT_PASS",
        source_ref_id=f"pr:{repo.repo_full_name}#{pr_number}",
        title=f"PR #{pr_number} Rubric Verified ({req.rubric_score_pct}%): {repo.repo_full_name}",
        skills_extracted=req.skills or ["code-review", "systems"],
        recruiter_visible=True,
    )
    session.add(artifact)
    await session.flush()

    rubric = ForgePrRubric(
        campus_id=principal.campus_id,
        repository_id=repo.id,
        pr_number=pr_number,
        reviewer_user_id=principal.user_id,
        student_user_id=target_student,
        rubric_score_pct=req.rubric_score_pct,
        criteria_json=req.criteria,
        feedback_md=req.feedback_md,
        pow_artifact_id=artifact.id,
    )
    session.add(rubric)
    repo.ci_score_pct = req.rubric_score_pct
    repo.latest_ci_status = "PASSED" if req.rubric_score_pct >= Decimal("50.00") else "FAILED"
    await session.flush()

    # Best-effort post review to Forgejo PR (non-blocking if PR is mocked/local)
    client = forgejo or ForgejoClient()
    await client.post_pr_review(
        repo_full_name=repo.repo_full_name,
        pr_number=pr_number,
        body_md=f"**IST Faculty Rubric ({req.rubric_score_pct}%)**\n\n{req.feedback_md}",
    )

    return PrRubricResponse(
        rubric_id=rubric.id,
        repository_id=repo.id,
        pr_number=pr_number,
        rubric_score_pct=rubric.rubric_score_pct,
        pow_artifact_id=artifact.id,
        created_at=rubric.created_at,
    )


async def configure_github_mirror(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    repo_id: UUID,
    req: GitHubMirrorRequest,
) -> GitHubMirrorResponse:
    """Encrypt scoped GitHub PAT (AWS KMS in prod) and enqueue public GitHub mirror job."""
    repo = (
        await session.execute(
            select(Repository).where(Repository.id == repo_id).with_for_update()
        )
    ).scalar_one_or_none()
    if repo is None:
        raise AppProblemError(
            status=404,
            code="FORGE_REPOSITORY_NOT_FOUND",
            title="Repository Not Found",
            detail="Target repository not found in campus tenant.",
        )

    encrypted_pat = await encrypt_github_pat(req.github_pat)
    repo.github_pat_enc = encrypted_pat
    repo.github_mirror_url = req.github_repo_url.strip()
    repo.visibility = "PUBLIC_MIRROR"

    outbox = TemporalOutbox(
        campus_id=principal.campus_id,
        workflow_type="ForgeGitHubMirrorWorkflow",
        workflow_id=f"forge-mirror-{repo.id}-{uuid4().hex[:8]}",
        task_queue=settings.temporal_task_queue,
        payload={
            "campus_id": str(principal.campus_id),
            "repository_id": str(repo.id),
            "repo_full_name": repo.repo_full_name,
            "github_mirror_url": repo.github_mirror_url,
        },
    )
    session.add(outbox)
    await session.flush()

    await session.execute(
        text("SELECT 1")
    )

    return GitHubMirrorResponse(
        repository_id=repo.id,
        github_mirror_url=repo.github_mirror_url,
        visibility="PUBLIC_MIRROR",
        queued=True,
    )
