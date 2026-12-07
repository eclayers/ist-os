"""Application configuration for IST OS Core API."""

from __future__ import annotations

from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables."""

    model_config = SettingsConfigDict(env_prefix="IST_", extra="ignore")

    service_name: str = "ist-api"
    environment: str = "development"
    allowed_hosts: list[str] = ["localhost", "127.0.0.1", "testserver", "*.ist.edu.in"]
    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # Runtime services MUST use non-superuser roles via PgBouncer (:6432);
    # Alembic migrations connect directly to PostgreSQL (:5432) as `ist_migrator`.
    database_url: str = "postgresql+asyncpg://ist_app_rw:ist_dev_app_pw@localhost:6432/ist_os"
    migrator_database_url: str = (
        "postgresql+asyncpg://ist_migrator:ist_dev_migrator_pw@localhost:5432/ist_os"
    )
    anon_database_url: str = (
        "postgresql+asyncpg://ist_anon_writer:ist_dev_anon_pw@localhost:6432/ist_os"
    )
    analytics_database_url: str = (
        "postgresql+asyncpg://ist_analytics_ro:ist_dev_ro_pw@localhost:6432/ist_os"
    )
    valkey_url: str = "valkey://localhost:6379/0"

    db_statement_timeout_ms: int = 3000
    db_ssl_verify_full: bool = False

    # WebAuthn 3.0.1 Relying Party
    webauthn_rp_id: str = "localhost"
    webauthn_rp_name: str = "IST OS"
    webauthn_origin: str = "http://localhost:3000"

    # Asymmetric Ed25519 (EdDSA) JWT configuration
    jwt_ed25519_private_key_pem: str | None = None
    jwt_ed25519_public_key_pem: str | None = None
    jwt_key_id: str = "ist-ed25519-v1"
    access_token_ttl_sec: int = 900
    refresh_token_ttl_sec: int = 7 * 86_400
    cookie_secure: bool = False

    # Institutional OIDC Bootstrap (fail-closed in production)
    oidc_jwks_url: str | None = None
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_allowed_hd: str = "ist.edu.in"

    # Air-gapped Anon-Pulse RSABSSA-SHA384-PSS signing key (issuer holds private key)
    anon_rsa_private_key_pem: str | None = None
    anon_rsa_public_key_pem: str | None = None
    anon_active_cycle_slug: str = "2026-W49"

    # RustFS (dev) / AWS S3 ap-south-1 (prod) object storage
    s3_endpoint_url: str | None = "http://localhost:9000"
    s3_region: str = "ap-south-1"
    s3_bucket: str = "ist-os-artifacts"
    s3_access_key: str = "ist_rustfs_dev_access"
    s3_secret_key: str = "ist_rustfs_dev_secret_key_change_me"
    s3_addressing_style: Literal["auto", "path", "virtual"] = "path"

    # Temporal 1.37.0
    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "ist-os-main"

    @model_validator(mode="after")
    def _validate_production_secrets(self) -> Settings:
        if self.environment == "production":
            if not self.jwt_ed25519_private_key_pem or not self.jwt_ed25519_public_key_pem:
                raise ValueError("Production requires explicit IST_JWT_ED25519_* PEM keys.")
            if not self.oidc_jwks_url or not self.oidc_issuer or not self.oidc_client_id:
                raise ValueError("Production requires explicit IST_OIDC_* configuration.")
            if not self.anon_rsa_private_key_pem:
                raise ValueError("Production requires IST_ANON_RSA_PRIVATE_KEY_PEM.")
            if self.s3_secret_key == "ist_rustfs_dev_secret_key_change_me":
                raise ValueError("Production cannot use default dev S3 secret key.")
        return self


settings = Settings()
