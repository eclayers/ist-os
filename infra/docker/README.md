# IST OS Local Docker Parity Stack

## Connection Rules
- **Runtime services (`services/api`, `services/anon-pulse`)**: Connect via **PgBouncer** (`localhost:6432`) in `transaction` pool mode (`max_prepared_statements = 200`, `auth_type = scram-sha-256`) using non-superuser roles (`ist_app_rw`, `ist_anon_writer`).
- **Alembic migrations (Phase 1+)**: Connect **directly** to **PostgreSQL** (`postgres:5432` / `localhost:5432`) as `ist_migrator` — never route DDL migrations through PgBouncer.
- **Object Storage**: `rustfs/rustfs:1.0.7` (Apache-2.0 S3-compatible drop-in replacing MinIO) on ports `9000` (S3 API) and `9001` (Console).
