"""Phase 0 Temporal worker bootstrap placeholder (workflows added in Phase 2)."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    """Runtime settings for Temporal Python workers."""

    model_config = SettingsConfigDict(env_prefix="IST_WORKER_", extra="ignore")

    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    task_queue: str = "ist-os-main"


def get_worker_settings() -> WorkerSettings:
    """Return validated worker settings."""
    return WorkerSettings()
