"""IST Forge FastAPI router: Headless Forgejo provisioning, HMAC webhooks, PR rubrics, Sandbox."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.db import get_rls_session
from ist_api.core.deps import get_valkey
from ist_api.core.guards import require_roles
from ist_api.core.security import AuthPrincipal, get_current_principal
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.forge import service
from ist_api.domains.forge.schemas import (
    ForgeWebhookAckResponse,
    ForgeWorkspaceResponse,
    GitHubMirrorRequest,
    GitHubMirrorResponse,
    ProvisionRepoRequest,
    PrRubricRequest,
    PrRubricResponse,
    RepositorySummary,
    SandboxGradeRequest,
    SandboxGradeResponse,
)
from ist_api.domains.identity.models import RoleTier

router = APIRouter(prefix="/api/v1/forge", tags=["forge"])


@router.get("/repos", response_model=ForgeWorkspaceResponse)
async def list_forge_workspace_route(
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> ForgeWorkspaceResponse:
    """List IST Forge repositories and verified Proof-of-Work artifacts."""
    return await service.list_forge_workspace(principal=principal, session=session)


@router.post("/repos/provision", response_model=RepositorySummary)
async def provision_repo_route(
    req: ProvisionRepoRequest,
    principal: Annotated[
        AuthPrincipal,
        Depends(
            require_roles(
                RoleTier.STUDENT,
                RoleTier.CR_LEAD,
                RoleTier.FACULTY,
            )
        ),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> RepositorySummary:
    """Auto-provision a Forgejo v15 repository with branch protection and webhook."""
    return await service.provision_repository(
        principal=principal,
        session=session,
        req=req,
    )


@router.post(
    "/webhooks",
    response_model=ForgeWebhookAckResponse,
    status_code=202,
)
async def forge_webhook_route(
    request: Request,
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
    x_forgejo_signature: Annotated[str | None, Header(alias="X-Forgejo-Signature")] = None,
    x_forgejo_delivery: Annotated[str | None, Header(alias="X-Forgejo-Delivery")] = None,
    x_forgejo_event: Annotated[str, Header(alias="X-Forgejo-Event")] = "push",
) -> ForgeWebhookAckResponse:
    """Ingest HMAC-SHA256 signed Forgejo webhooks with 24h Valkey delivery deduplication."""
    raw_body = await request.body()
    return await service.ingest_forgejo_webhook(
        raw_body=raw_body,
        signature_header=x_forgejo_signature,
        delivery_id=x_forgejo_delivery,
        event_type=x_forgejo_event,
        valkey=valkey,
    )


@router.post("/repos/{repo_id}/grade", response_model=SandboxGradeResponse)
async def sandbox_grade_route(
    repo_id: UUID,
    req: SandboxGradeRequest,
    principal: Annotated[
        AuthPrincipal,
        Depends(
            require_roles(
                RoleTier.STUDENT,
                RoleTier.CR_LEAD,
                RoleTier.FACULTY,
                RoleTier.INDUSTRY_MENTOR,
            )
        ),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> SandboxGradeResponse:
    """Run isolated CI submission inside Firecracker (prod) or Hardened Docker (dev)."""
    return await service.grade_submission_in_sandbox(
        principal=principal,
        session=session,
        repo_id=repo_id,
        req=req,
    )


@router.post("/prs/{pr_id}/rubric", response_model=PrRubricResponse)
async def pr_rubric_route(
    pr_id: int,
    req: PrRubricRequest,
    principal: Annotated[
        AuthPrincipal,
        Depends(require_roles(RoleTier.FACULTY, RoleTier.INDUSTRY_MENTOR)),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> PrRubricResponse:
    """Attach inline faculty/mentor rubric to PR diff and mint CI_ASSIGNMENT_PASS."""
    return await service.grade_pr_with_rubric(
        principal=principal,
        session=session,
        pr_number=pr_id,
        req=req,
    )


@router.post("/repos/{repo_id}/mirror", response_model=GitHubMirrorResponse)
async def mirror_github_route(
    repo_id: UUID,
    req: GitHubMirrorRequest,
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> GitHubMirrorResponse:
    """Encrypt scoped GitHub PAT and mirror IST Forge repository publicly."""
    return await service.configure_github_mirror(
        principal=principal,
        session=session,
        repo_id=repo_id,
        req=req,
    )
