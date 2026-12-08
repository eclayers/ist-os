"""Ambient AI REST router (/api/v1/ai): HITL Copilot, Policy RAG, OCR & Radar Briefs."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.db import get_rls_session
from ist_api.core.deps import get_storage, get_valkey
from ist_api.core.guards import require_roles
from ist_api.core.security import AuthPrincipal, get_current_principal
from ist_api.core.storage import S3StorageClient
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.ai import service
from ist_api.domains.ai.schemas import (
    CopilotExecuteRequest,
    CopilotExecuteResponse,
    CopilotPlanRequest,
    CopilotPlanResponse,
    OcrExtractRequest,
    OcrExtractResponse,
    RadarBriefListResponse,
    RagQueryRequest,
    RagQueryResponse,
)
from ist_api.domains.identity.models import RoleTier

router = APIRouter(prefix="/api/v1/ai", tags=["ai"])


@router.post("/copilot/plan", response_model=CopilotPlanResponse)
async def copilot_plan_route(
    req: CopilotPlanRequest,
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> CopilotPlanResponse:
    """Plan a read-only telemetry/RAG card or pause via LangGraph interrupt() for HITL sign-off."""
    return await service.plan_copilot_action(
        principal=principal,
        session=session,
        valkey=valkey,
        req=req,
    )


@router.post("/copilot/execute", response_model=CopilotExecuteResponse)
async def copilot_execute_route(
    req: CopilotExecuteRequest,
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> CopilotExecuteResponse:
    """Statelessly consume Valkey proposal via DELIFEQ and execute under caller RLS."""
    return await service.execute_copilot_action(
        principal=principal,
        session=session,
        valkey=valkey,
        req=req,
    )


@router.post("/rag/query", response_model=RagQueryResponse)
async def rag_query_route(
    req: RagQueryRequest,
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> RagQueryResponse:
    """Run hybrid pgvector 0.8.7 halfvec HNSW + tsvector RRF policy search."""
    return await service.query_policy_rag(
        principal=principal,
        session=session,
        req=req,
    )


@router.post("/ocr/extract", response_model=OcrExtractResponse)
async def ocr_extract_route(
    req: OcrExtractRequest,
    principal: Annotated[
        AuthPrincipal,
        Depends(
            require_roles(
                RoleTier.STUDENT,
                RoleTier.CR_LEAD,
                RoleTier.FACULTY,
                RoleTier.CAMPUS_OPS,
                RoleTier.HOD_DEAN,
            )
        ),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    storage: Annotated[S3StorageClient, Depends(get_storage)],
) -> OcrExtractResponse:
    """Extract structured medical/OD OCR fields and tamper score from stored S3 object."""
    return await service.extract_exemption_ocr(
        principal=principal,
        session=session,
        storage=storage,
        req=req,
    )


@router.get("/radar/briefs", response_model=RadarBriefListResponse)
async def list_radar_briefs_route(
    _principal: Annotated[
        AuthPrincipal,
        Depends(require_roles(RoleTier.HOD_DEAN, RoleTier.EXEC_MANAGEMENT)),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> RadarBriefListResponse:
    """Return nightly 3-Point Executive Action Briefs scoped to campus RLS."""
    return await service.list_radar_briefs(session=session)
