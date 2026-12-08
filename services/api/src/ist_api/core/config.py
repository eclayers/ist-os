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
    allowed_hosts: list[str] = [
        "localhost",
        "127.0.0.1",
        "host.docker.internal",
        "testserver",
        "*.ist.edu.in",
    ]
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

    # Attendance Web-QR fallback policy
    allow_web_qr_checkin: bool = True

    # RustFS (dev) / AWS S3 ap-south-1 (prod) object storage
    s3_endpoint_url: str | None = "http://localhost:9000"
    s3_public_endpoint: str | None = None
    s3_region: str = "ap-south-1"
    s3_bucket: str = "ist-os-artifacts"
    s3_access_key: str = "ist_rustfs_dev_access"
    s3_secret_key: str = "ist_rustfs_dev_secret_key_change_me"
    s3_addressing_style: Literal["auto", "path", "virtual"] = "path"

    # Temporal 1.37.0
    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "ist-os-main"
    temporal_ai_task_queue: str = "ist-os-ai"

    # Phase 4A: IST Forge (Forgejo v15.0.12 LTS + Firecracker v1.18 / Hardened Docker Parity)
    forgejo_base_url: str = "http://localhost:3001"
    forgejo_admin_user: str = "ist_forge_admin"
    forgejo_admin_password: str = "IstForgeDevAdmin!2026"
    forgejo_admin_token: str | None = None
    forgejo_webhook_secret: str = "ist_dev_forgejo_webhook_secret_change_me"
    forgejo_webhook_target_url: str = "http://host.docker.internal:8000/api/v1/forge/webhooks"
    sandbox_driver: Literal["firecracker", "docker"] = "docker"
    firecracker_runner_endpoint: str | None = None
    sandbox_docker_image: str = "python:3.13-alpine"
    sandbox_timeout_sec: int = 15
    github_pat_kms_key_id: str | None = None
    github_pat_dev_key_b64: str | None = None

    # Phase 4A: LiveKit v1.9.12 SFU & Hocuspocus 4.9.0 CRDT
    livekit_url: str = "http://localhost:7880"
    livekit_ws_url: str = "ws://localhost:7880"
    livekit_api_key: str = "devkey"
    livekit_api_secret: str = "secret_ist_os_dev_livekit_key_32chars"
    yjs_ws_urls: list[str] = ["ws://localhost:1234", "ws://localhost:1236"]

    # Phase 4B: Vertex AI Mumbai (asia-south1), Model Armor & Circuit Breaker
    vertex_project_id: str | None = None
    vertex_location: str = "asia-south1"
    vertex_use_vertexai: bool = True
    gemini_flash_model: str = "gemini-3.5-flash"
    gemini_ocr_model: str = "gemini-3.1-pro"
    gemini_embedding_model: str = "gemini-embedding-001"
    model_armor_enabled: bool = True
    model_armor_template_id: str | None = None
    ai_timeout_sec: float = 12.0
    ai_circuit_breaker_threshold: int = 5
    ai_circuit_breaker_window_sec: int = 30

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
            if self.sandbox_driver != "firecracker":
                raise ValueError("Production requires Firecracker v1.18 microVM sandbox driver.")
            if not self.firecracker_runner_endpoint:
                raise ValueError("Production requires IST_FIRECRACKER_RUNNER_ENDPOINT.")
            if self.forgejo_webhook_secret == "ist_dev_forgejo_webhook_secret_change_me":
                raise ValueError("Production cannot use default Forgejo webhook secret.")
            if not self.github_pat_kms_key_id:
                raise ValueError("Production requires IST_GITHUB_PAT_KMS_KEY_ID in ap-south-1.")
            if self.livekit_api_secret == "secret_ist_os_dev_livekit_key_32chars":
                raise ValueError("Production cannot use default LiveKit API secret.")
            if self.vertex_location != "asia-south1":
                raise ValueError("Production requires Vertex AI location='asia-south1' (Mumbai).")
            if not self.vertex_use_vertexai:
                raise ValueError("Production requires IST_VERTEX_USE_VERTEXAI=true.")
            if not self.vertex_project_id:
                raise ValueError("Production requires explicit IST_VERTEX_PROJECT_ID.")
            if not self.model_armor_enabled:
                raise ValueError("Production requires IST_MODEL_ARMOR_ENABLED=true.")
        return self


settings = Settings()
