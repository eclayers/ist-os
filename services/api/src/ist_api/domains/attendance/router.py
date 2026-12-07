"""Attendance REST & Live WebSocket router."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.db import get_rls_session
from ist_api.core.deps import get_valkey, get_valkey_ws
from ist_api.core.guards import require_roles
from ist_api.core.security import AuthPrincipal
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.attendance import service
from ist_api.domains.attendance.schemas import (
    AttendanceCheckInRequest,
    AttendanceCheckInResponse,
    AttendanceSessionListResponse,
    AttendanceSimulatorResponse,
    CreateAttendanceSessionRequest,
    CreateAttendanceSessionResponse,
    ExemptionRequestCreate,
    ExemptionRequestResponse,
    ManualOverrideRequest,
    ManualOverrideResponse,
)
from ist_api.domains.identity.models import RoleTier

router = APIRouter(tags=["attendance"])


@router.get("/api/v1/attendance/sessions", response_model=AttendanceSessionListResponse)
async def list_attendance_sessions_route(
    principal: Annotated[
        AuthPrincipal,
        Depends(
            require_roles(
                RoleTier.STUDENT,
                RoleTier.CR_LEAD,
                RoleTier.FACULTY,
                RoleTier.HOD_DEAN,
            )
        ),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> AttendanceSessionListResponse:
    """List open/recent campus attendance sessions (hmac_secret always masked)."""
    return await service.list_attendance_sessions(principal=principal, session=session)


@router.get(
    "/api/v1/attendance/sessions/{session_id}/projector",
    response_model=CreateAttendanceSessionResponse,
)
async def get_attendance_projector_route(
    session_id: UUID,
    principal: Annotated[
        AuthPrincipal,
        Depends(require_roles(RoleTier.FACULTY, RoleTier.HOD_DEAN)),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> CreateAttendanceSessionResponse:
    """Fetch QR HMAC secret and fresh WS ticket strictly for session owner or HOD/Dean."""
    return await service.get_attendance_projector_payload(
        principal=principal,
        session=session,
        session_id=session_id,
        valkey=valkey,
    )


@router.post(
    "/api/v1/attendance/sessions",
    response_model=CreateAttendanceSessionResponse,
)
async def create_attendance_session_route(
    req: CreateAttendanceSessionRequest,
    principal: Annotated[
        AuthPrincipal,
        Depends(require_roles(RoleTier.FACULTY, RoleTier.HOD_DEAN)),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> CreateAttendanceSessionResponse:
    """Open a live attendance session and return 5s QR HMAC secret + single-use WS ticket."""
    return await service.open_attendance_session(
        principal=principal,
        session=session,
        req=req,
        valkey=valkey,
    )


@router.post("/api/v1/attendance/checkin", response_model=AttendanceCheckInResponse)
async def attendance_checkin_route(
    req: AttendanceCheckInRequest,
    principal: Annotated[
        AuthPrincipal,
        Depends(require_roles(RoleTier.STUDENT, RoleTier.CR_LEAD)),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> AttendanceCheckInResponse:
    """Execute Triple-Signal anti-proxy verification and post-commit live broadcast."""
    return await service.triple_signal_checkin(
        principal=principal,
        session=session,
        req=req,
        valkey=valkey,
    )


@router.post(
    "/api/v1/attendance/sessions/{session_id}/override",
    response_model=ManualOverrideResponse,
)
async def attendance_override_route(
    session_id: UUID,
    req: ManualOverrideRequest,
    principal: Annotated[
        AuthPrincipal,
        Depends(require_roles(RoleTier.FACULTY, RoleTier.HOD_DEAN)),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> ManualOverrideResponse:
    """2-tap dead-battery faculty manual override with mandatory audit trail."""
    return await service.manual_override_attendance(
        principal=principal,
        session=session,
        session_id=session_id,
        req=req,
    )


@router.get("/api/v1/attendance/simulator", response_model=AttendanceSimulatorResponse)
async def attendance_simulator_route(
    principal: Annotated[
        AuthPrincipal,
        Depends(require_roles(RoleTier.STUDENT, RoleTier.CR_LEAD)),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> AttendanceSimulatorResponse:
    """Return Safe-Bunk margin (b_safe), recovery classes (r_needed), and condonation status."""
    return await service.get_safe_bunk_simulator(principal=principal, session=session)


@router.post("/api/v1/attendance/exemptions", response_model=ExemptionRequestResponse)
async def attendance_exemption_route(
    req: ExemptionRequestCreate,
    principal: Annotated[
        AuthPrincipal,
        Depends(require_roles(RoleTier.STUDENT, RoleTier.CR_LEAD)),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> ExemptionRequestResponse:
    """File Event OD, Medical OCR certificate, or NISP Founder relief request."""
    return await service.submit_exemption_request(principal=principal, session=session, req=req)


@router.websocket("/ws/v1/attendance/{session_id}")
async def attendance_live_ws(
    websocket: WebSocket,
    session_id: UUID,
    valkey: Annotated[ValkeyClient, Depends(get_valkey_ws)],
    ticket: str = Query(min_length=8, max_length=256),
) -> None:
    """Stream live Valkey Pub/Sub attendance events using a 30s single-use Valkey ticket."""
    raw_ticket = await valkey.consume_ws_ticket(ticket)
    if raw_ticket is None:
        await websocket.close(code=4401)
        return

    meta = json.loads(raw_ticket)
    if meta.get("role") not in (RoleTier.FACULTY.value, RoleTier.HOD_DEAN.value):
        await websocket.close(code=4403)
        return
    if meta.get("session_id") != str(session_id):
        await websocket.close(code=4403)
        return

    await websocket.accept()
    pubsub = valkey.raw.pubsub()
    channel = valkey.attendance_channel(str(session_id))
    await pubsub.subscribe(channel)

    async def _forward_pubsub() -> None:
        while True:
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if msg is not None and msg.get("data") is not None:
                await websocket.send_text(str(msg["data"]))
            await asyncio.sleep(0.01)

    async def _heartbeat() -> None:
        while True:
            await asyncio.sleep(20.0)
            await websocket.send_json({"type": "ping"})

    forward_task = asyncio.create_task(_forward_pubsub())
    heartbeat_task = asyncio.create_task(_heartbeat())
    try:
        while True:
            _ = await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        forward_task.cancel()
        heartbeat_task.cancel()
        await asyncio.gather(forward_task, heartbeat_task, return_exceptions=True)
        await pubsub.unsubscribe(channel)
        close_fn = cast(Callable[[], Awaitable[None]], pubsub.aclose)
        await close_fn()
