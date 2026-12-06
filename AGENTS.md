# IST OS Permanent Workspace Rules
Source of truth for all builds: @docs/blueprints/PDF 01 — IST OS Master PRD & Product Boundaries.pdf and @docs/blueprints/PDF 02 — IST OS System Architecture, Monorepo & Technical Report.pdf


# IST OS — PERMANENT ANTIGRAVITY WORKSPACE RULES (v1.0 PRODUCTION LOCK)
# Authority: docs/blueprints/PDF 01 — IST OS Master PRD & Product Boundaries.pdf through docs/blueprints/PDF 08 — IST OS Antigravity Execution Playbook, DevOps & QA Gatekeeper.pdf
1. BUILD ORDER (STRICT):
Phase 0 (Monorepo/Docker) -> Phase 1 (PG 18.7/Valkey) -> Phase 2
(FastAPI/Temporal)
-> Phase 3 (Next.js 16.5/Expo 58) -> Phase 4A (Forge/Pulse/Rooms) -> Phase 4B
(Ambient AI).
NEVER write code for Phase N+1 until all automated tests in Phase N pass 100%
green.
2. ZERO-DRIFT CONTRACTS:
- PostgreSQL 18.7 is the source of truth (uuidv7() PKs, STORED tsvector, FORCE
RLS).
- NEVER handwrite TypeScript API types or fetch() wrappers in apps/web or
apps/mobile.
- Always run `pnpm run contracts:generate` after any FastAPI Pydantic schema
change.
3. HARD SECURITY & COMPLIANCE PROHIBITIONS:
- NEVER connect runtime services as `postgres` superuser; use `ist_app_rw` +
SET LOCAL RLS.
- NEVER use Starlette BaseHTTPMiddleware; write Pure ASGI middleware only.
- NEVER install `py-webauthn` (use Duo Labs `webauthn==3.0.1`) or allow HS256
JWTs (EdDSA only).
- NEVER import `services/api` inside `services/anon-pulse` or add FKs to
`anon_vault`.
- NEVER store JWTs/refresh tokens in localStorage; NEVER run student code
outside Firecracker.
- NEVER enable behavioral profiling on `is_minor = true` accounts (India DPDP
Rules 10-11).
- NEVER allow AI tools to mutate DB state without LangGraph `interrupt()` + 1-
click user confirm.
4. SPATIAL UI/UX PROHIBITIONS:
- ZERO legacy left sidebars, ZERO floating bottom-right AI chat bubbles, ZERO
mock JSON data.
- All rooms are Full-Bleed Spatial Canvases navigated via Kinetic Dock, Cmd+K
Bar, and Radial Menus.
5. VERIFICATION INTEGRITY:
- NEVER add `@pytest.mark.skip`, `test.skip`, or weaken assertions to make a
gate pass.
- Every PR/milestone must output full terminal logs for lint, typecheck,
contract diff, and gates.
