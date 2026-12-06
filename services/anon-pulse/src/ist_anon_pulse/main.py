"""Air-gapped FastAPI service for Anonymous Pulse (uses ist_anon_writer role only)."""

from __future__ import annotations

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict


class AnonPulseSettings(BaseSettings):
    """Isolated settings for air-gapped anon-pulse service."""

    model_config = SettingsConfigDict(env_prefix="IST_ANON_", extra="ignore")

    database_url: str = "postgresql+asyncpg://ist_anon_writer:ist_dev_anon_pw@localhost:6432/ist_os"


class AnonHealthResponse(BaseModel):
    """Health response for air-gapped anon-pulse."""

    status: Literal["ok"]
    service: Literal["anon-pulse"]


settings = AnonPulseSettings()
app = FastAPI(title="IST OS Air-Gapped Anon-Pulse", version="0.1.0")


@app.get("/healthz", response_model=AnonHealthResponse)
async def healthz() -> AnonHealthResponse:
    """Air-gapped liveness probe."""
    return AnonHealthResponse(status="ok", service="anon-pulse")
