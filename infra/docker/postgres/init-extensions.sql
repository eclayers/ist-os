-- Phase 0 Local Parity Database Initialization
-- Ensures TimescaleDB, pgvector, and pg_trgm extensions + non-superuser roles exist.
-- Note: Alembic migrations (Phase 1) MUST connect directly to postgres:5432 as ist_migrator,
-- NOT through PgBouncer (transaction pool mode).

CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ist_migrator') THEN
        CREATE ROLE ist_migrator WITH LOGIN PASSWORD 'ist_dev_migrator_pw' CREATEDB;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ist_app_rw') THEN
        CREATE ROLE ist_app_rw WITH LOGIN PASSWORD 'ist_dev_app_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ist_anon_writer') THEN
        CREATE ROLE ist_anon_writer WITH LOGIN PASSWORD 'ist_dev_anon_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
    END IF;
END
$$;

-- Temporal database for local Temporal auto-setup container
SELECT 'CREATE DATABASE temporal'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'temporal')\gexec

SELECT 'CREATE DATABASE temporal_visibility'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'temporal_visibility')\gexec
