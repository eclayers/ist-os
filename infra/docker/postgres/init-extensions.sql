-- Phase 1 Local Parity Database Bootstrap (runs as `postgres` superuser)
-- Provisions extensions, 4 least-privilege scram-sha-256 roles, and database ownership
-- so Alembic migrations run strictly as non-superuser `ist_migrator` on postgres:5432.
-- Note: Do NOT install pg_cron; in-DB maintenance uses TimescaleDB native add_job().

SET password_encryption = 'scram-sha-256';

CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS timescaledb;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ist_migrator') THEN
        CREATE ROLE ist_migrator WITH LOGIN PASSWORD 'ist_dev_migrator_pw' CREATEDB;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ist_app_rw') THEN
        CREATE ROLE ist_app_rw WITH LOGIN PASSWORD 'ist_dev_app_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ist_anon_writer') THEN
        CREATE ROLE ist_anon_writer WITH LOGIN PASSWORD 'ist_dev_anon_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ist_analytics_ro') THEN
        CREATE ROLE ist_analytics_ro WITH LOGIN PASSWORD 'ist_dev_ro_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
END
$$;

ALTER DATABASE ist_os OWNER TO ist_migrator;

-- Temporal databases for local Temporal auto-setup container
SELECT 'CREATE DATABASE temporal'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'temporal')\gexec

SELECT 'CREATE DATABASE temporal_visibility'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'temporal_visibility')\gexec
