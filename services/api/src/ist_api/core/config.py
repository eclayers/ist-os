"""Application configuration for IST OS Core API."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables."""

    model_config = SettingsConfigDict(env_prefix="IST_", extra="ignore")

    service_name: str = "ist-api"
    environment: str = "development"
    # Runtime services MUST use non-superuser `ist_app_rw` via PgBouncer;
    # Alembic migrations connect directly to postgres:5432 as `ist_migrator`.
    database_url: str = "postgresql+asyncpg://ist_app_rw:ist_dev_app_pw@localhost:6432/ist_os"
    valkey_url: str = "redis://localhost:6379/0"


settings = Settings()
