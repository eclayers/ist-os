"""Air-gapped FastAPI service for Anonymous Pulse (ist_anon_writer ONLY, zero ist_api imports)."""

from __future__ import annotations

import json
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from ist_anon_pulse.blind_verify import BlindTokenError, verify_and_spend_blind_token
from ist_anon_pulse.config import settings
from ist_anon_pulse.db import AnonSessionFactory, anon_tx, engine
from ist_anon_pulse.jitter_flusher import JitterFlusher

_STRIP_IDENTITY_HEADERS = frozenset(
    {
        b"x-forwarded-for",
        b"x-real-ip",
        b"forwarded",
        b"cf-connecting-ip",
        b"true-client-ip",
        b"x-client-ip",
        b"user-agent",
    }
)


class StripIdentityHeadersMiddleware:
    """Pure ASGI middleware stripping client IP and identifying headers before routing."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            scope["headers"] = [
                (name, value)
                for name, value in scope.get("headers", [])
                if name.lower() not in _STRIP_IDENTITY_HEADERS
            ]
            scope["client"] = None
        await self.app(scope, receive, send)


class AnonHealthResponse(BaseModel):
    """Health response for air-gapped anon-pulse."""

    status: Literal["ok"]
    service: Literal["anon-pulse"]


class AnonSubmissionRequest(BaseModel):
    """Unblinded whistleblower submission payload (zero user/device/IP fields)."""

    cycle_slug: str = Field(min_length=3, max_length=32)
    token_b64: str = Field(min_length=16, max_length=256)
    signature_b64: str = Field(min_length=64, max_length=2048)
    campus_code: str = Field(min_length=2, max_length=32)
    category: Literal["ACADEMICS", "INFRA", "HOSTEL_MESS", "CULTURE", "SAFETY"]
    body_text: str = Field(min_length=5, max_length=4000)


class AnonSubmissionResponse(BaseModel):
    accepted: bool
    submission_id: UUID
    published_bucket: datetime


def create_anon_app(
    *,
    rsa_public_key_pem: str | None = None,
    jitter_min_sec: int | None = None,
    jitter_max_sec: int | None = None,
) -> FastAPI:
    """Create air-gapped Anonymous Pulse ASGI application with graceful shutdown drain."""
    flusher = JitterFlusher(
        session_factory=AnonSessionFactory,
        jitter_min_sec=settings.jitter_min_sec if jitter_min_sec is None else jitter_min_sec,
        jitter_max_sec=settings.jitter_max_sec if jitter_max_sec is None else jitter_max_sec,
        bucket_seconds=settings.bucket_seconds,
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.flusher = flusher
        if rsa_public_key_pem is not None:
            application.state.rsa_public_key_pem = rsa_public_key_pem
        else:
            application.state.rsa_public_key_pem = settings.rsa_public_key_pem
        flusher.start()
        try:
            yield
        finally:
            await flusher.stop_and_drain()
            await engine.dispose()

    application = FastAPI(
        title="IST OS Air-Gapped Anon-Pulse",
        version="0.2.0",
        lifespan=lifespan,
    )
    application.add_middleware(StripIdentityHeadersMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
    )
    application.add_middleware(
        TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts, www_redirect=False
    )

    @application.exception_handler(BlindTokenError)
    async def handle_blind_err(_request: Request, exc: BlindTokenError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": exc.detail},
            media_type="application/problem+json",
        )

    @application.get("/healthz", response_model=AnonHealthResponse)
    async def healthz() -> AnonHealthResponse:
        """Air-gapped liveness probe."""
        return AnonHealthResponse(status="ok", service="anon-pulse")

    @application.post("/api/v1/anon/submissions", response_model=AnonSubmissionResponse)
    async def submit_anonymous_pulse(
        req: AnonSubmissionRequest,
        request: Request,
    ) -> AnonSubmissionResponse:
        """Verify RSABSSA-SHA384-PSS token, reject replay (409), and queue with jitter."""
        pub_pem: str | None = getattr(
            request.app.state, "rsa_public_key_pem", settings.rsa_public_key_pem
        )
        if not pub_pem:
            raise BlindTokenError(
                status=503,
                code="VERIFICATION_KEY_UNCONFIGURED",
                detail="Cycle RSA public verification key is not configured.",
            )

        async with anon_tx(AnonSessionFactory) as session:
            await verify_and_spend_blind_token(
                session,
                public_key_pem=pub_pem,
                cycle_slug=req.cycle_slug,
                token_b64=req.token_b64,
                signature_b64=req.signature_b64,
            )

        submission_id = uuid4()
        bucket = await request.app.state.flusher.enqueue(
            submission_id=submission_id,
            campus_code=req.campus_code,
            category=req.category,
            body_text=req.body_text,
        )
        return AnonSubmissionResponse(
            accepted=True,
            submission_id=submission_id,
            published_bucket=bucket,
        )

    return application


app = create_anon_app()


def export_openapi(output_path: Path) -> None:
    """Export air-gapped anon-pulse OpenAPI 3.1 schema deterministically."""
    schema = app.openapi()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(schema, indent=2, sort_keys=True) + "\n"
    output_path.write_text(rendered, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--export-openapi":
        export_openapi(Path(sys.argv[2]))
