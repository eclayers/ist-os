"""Isolated settings for air-gapped Anonymous Pulse service."""

from __future__ import annotations

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AnonPulseSettings(BaseSettings):
    """Settings for air-gapped anon-pulse (ist_anon_writer ONLY, RSA public key ONLY)."""

    model_config = SettingsConfigDict(env_prefix="IST_ANON_", extra="ignore")

    environment: str = "development"
    allowed_hosts: list[str] = ["localhost", "127.0.0.1", "testserver", "*.ist.edu.in"]
    database_url: str = "postgresql+asyncpg://ist_anon_writer:ist_dev_anon_pw@localhost:6432/ist_os"
    db_statement_timeout_ms: int = 3000

    # Public key ONLY — anon-pulse can verify blind tokens but NEVER issue them.
    rsa_public_key_pem: str | None = None
    active_cycle_slug: str = "2026-W49"

    # Randomized 5-15 minute batch flush window in production
    jitter_min_sec: int = 300
    jitter_max_sec: int = 900
    bucket_seconds: int = 900

    @model_validator(mode="after")
    def _validate_role_and_keys(self) -> AnonPulseSettings:
        if "ist_anon_writer" not in self.database_url:
            raise ValueError("anon-pulse MUST connect exclusively as ist_anon_writer.")
        if self.environment == "production" and not self.rsa_public_key_pem:
            raise ValueError("Production anon-pulse requires IST_ANON_RSA_PUBLIC_KEY_PEM.")
        return self


settings = AnonPulseSettings()
