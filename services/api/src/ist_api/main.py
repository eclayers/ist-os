"""FastAPI entrypoint and deterministic OpenAPI 3.1 exporter for IST OS."""

from __future__ import annotations

import json
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from ist_api.core.config import settings
from ist_api.core.db import engine
from ist_api.core.errors import register_exception_handlers
from ist_api.core.middleware import register_pure_asgi_middlewares
from ist_api.core.storage import S3StorageClient
from ist_api.core.temporal import TemporalSignalClient
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.academics import models as _academics_models  # noqa: F401
from ist_api.domains.academics.router import router as academics_router
from ist_api.domains.ai.router import router as ai_router
from ist_api.domains.arena import models as _arena_models  # noqa: F401
from ist_api.domains.arena.router import router as arena_router
from ist_api.domains.attendance import models as _attendance_models  # noqa: F401
from ist_api.domains.attendance.router import router as attendance_router
from ist_api.domains.audit import models as _audit_models  # noqa: F401
from ist_api.domains.forge import models as _forge_models  # noqa: F401
from ist_api.domains.forge.router import router as forge_router
from ist_api.domains.identity import models as _identity_models  # noqa: F401
from ist_api.domains.identity.router import router as identity_router
from ist_api.domains.ops import models as _ops_models  # noqa: F401
from ist_api.domains.ops.router import router as ops_router
from ist_api.domains.pulse import models as _pulse_models  # noqa: F401
from ist_api.domains.pulse.router import router as pulse_router
from ist_api.domains.rooms import models as _rooms_models  # noqa: F401
from ist_api.domains.rooms.router import router as rooms_router
from ist_api.domains.storage.router import router as storage_router


class HealthResponse(BaseModel):
    """Canonical health check response model for Phase 0 contract parity."""

    status: Literal["ok"]
    service: str
    environment: str
    version: str


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Initialize and cleanly tear down async Valkey, S3, Temporal, and SQLAlchemy resources."""
    valkey_client = ValkeyClient.from_url(settings.valkey_url)
    application.state.valkey = valkey_client
    application.state.storage = S3StorageClient()
    application.state.temporal_signals = TemporalSignalClient()
    try:
        yield
    finally:
        await valkey_client.close()
        await engine.dispose()


def create_app() -> FastAPI:
    """Construct the FastAPI 0.165.1 application with Pure ASGI middleware stack."""
    application = FastAPI(
        title="IST OS Core API",
        version="0.2.0",
        lifespan=lifespan,
    )

    register_pure_asgi_middlewares(application, allowed_hosts=settings.allowed_hosts)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Trace-Id", "X-Ist-Retry"],
    )
    register_exception_handlers(application)

    @application.get("/healthz", response_model=HealthResponse, tags=["system"])
    async def healthz() -> HealthResponse:
        """Liveness probe used for Phase 0/2 OpenAPI 3.1 contract verification."""
        return HealthResponse(
            status="ok",
            service=settings.service_name,
            environment=settings.environment,
            version="0.2.0",
        )

    application.include_router(identity_router)
    application.include_router(academics_router)
    application.include_router(attendance_router)
    application.include_router(arena_router)
    application.include_router(ops_router)
    application.include_router(storage_router)
    application.include_router(forge_router)
    application.include_router(pulse_router)
    application.include_router(rooms_router)
    application.include_router(ai_router)

    return application


app = create_app()


def export_openapi(output_path: Path) -> None:
    """Export the FastAPI OpenAPI 3.1 schema deterministically."""
    schema = app.openapi()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(schema, indent=2, sort_keys=True) + "\n"
    output_path.write_text(rendered, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--export-openapi":
        export_openapi(Path(sys.argv[2]))
