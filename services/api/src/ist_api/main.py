"""FastAPI entrypoint and deterministic OpenAPI 3.1 exporter for IST OS."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from ist_api.core.config import settings


class HealthResponse(BaseModel):
    """Canonical health check response model for Phase 0 contract parity."""

    status: Literal["ok"]
    service: str
    environment: str
    version: str


def create_app() -> FastAPI:
    """Construct the FastAPI application instance."""
    application = FastAPI(
        title="IST OS Core API",
        version="0.1.0",
    )

    @application.get("/healthz", response_model=HealthResponse, tags=["system"])
    async def healthz() -> HealthResponse:
        """Liveness probe used for Phase 0 OpenAPI 3.1 contract verification."""
        return HealthResponse(
            status="ok",
            service=settings.service_name,
            environment=settings.environment,
            version="0.1.0",
        )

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
