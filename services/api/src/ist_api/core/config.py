"""Application configuration for IST OS Core API."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables."""

    model_config = SettingsConfigDict(env_prefix="IST_", extra="ignore")

    service_name: str = "ist-api"
    environment: str = "development"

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


settings = Settings()
