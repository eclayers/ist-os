# IST OS Stage 2 Pilot Runbook

Operational guide for running a single-host or multi-device IST OS pilot via Docker parity, detached local services, Cloudflare Tunnel (`cloudflared`), and internal Android companion `.apk` builds.

---

## 1. Prerequisites

- Docker Desktop running (`infra/docker/docker-compose.dev.yml`)
- Python 3.13 + `uv` (`$env:USERPROFILE\.local\bin\uv.exe`)
- Node.js 22+ + `pnpm`
- `cloudflared` (for multi-device HTTPS ingress) and `eas-cli` (for internal Android `.apk` builds)

---

## 2. Clean E2E Artifacts & Seed Pilot Data

Start the Docker parity stack, ensure the Temporal `default` namespace exists, then run the idempotent pilot overlay seeder with `--purge-e2e`:

```powershell
docker compose -f infra/docker/docker-compose.dev.yml up -d
uv run --package ist-api python -m ist_api.db.seed_pilot --purge-e2e
```

What `seed_pilot.py --purge-e2e` does:
1. Executes canonical `ist_api.db.seed` (`PNE-DYPU`, `BLR-HQ`, `HYD-01`, ordinances `§4.2`, `§5.1`, `§6.3`).
2. Purges leftover Playwright/E2E fixtures (`E2E Notice *`, `E2E-HALL-*`, `Overlapping Workshop`, `Phase 3 Primary Event`) in FK-safe order without touching canonical records.
3. Seeds `CAMPUS_OPS` and `HOD_DEAN` accounts, `academics.batch_memberships`, extra venues (`LAB-AI1`, `CR-302`, `SEMINAR-B`), extra courses (`AI204`, `SE202`, `MA201`), 7-day timetable slots, historical `attendance.sessions` + `attendance.records`, and realistic campus broadcasts.
4. Refreshes `attendance.student_course_standing_mv` via `ist_migrator` so the Safe-Bunk Simulator displays live per-subject cards immediately.

### Pilot Demo Accounts (Default `PNE-DYPU`)

| Role | Email | Key Demo Capabilities |
| :--- | :--- | :--- |
| `STUDENT` | `student.pne-dypu@ist.edu.in` | Safe-Bunk Simulator, Medical OCR upload, `⌘K` Copilot + RAG, Arena read-only DAG view |
| `FACULTY` | `faculty.pne-dypu@ist.edu.in` | 5s Rotating QR Projector, Arena event booking, Faculty DAG sign-off |
| `CAMPUS_OPS` | `ops.pne-dypu@ist.edu.in` | Ops Radar SLA triage, Broadcasts, Campus Ops DAG sign-off |
| `HOD_DEAN` | `dean.pne-dypu@ist.edu.in` | Full Arena DAG override/sign-off, Predictive Radar Executive Briefs |
| `STUDENT` (Minor) | `fresher.pne-dypu@ist.edu.in` | DPDP Rule 10 minor account (`behavioral_profiling_enabled = false`) |

---

## 3. Production Build & Detached Local Launch

Build the Next.js spatial web app before starting the local stack:

```powershell
pnpm --filter @ist-os/web build
.\scripts\start-ist-os.ps1
```

`scripts/start-ist-os.ps1` prepends `$env:USERPROFILE\.local\bin` to `PATH`, ensures Docker parity is up, and launches 4 detached PowerShell windows:
- `ist-api` (`http://localhost:8000`, `/healthz`)
- `ist-anon-pulse` (`http://localhost:8001`, `/healthz`)
- `ist-workers` (Temporal worker on `ist-os-main` & `ist-os-ai` + Outbox relay)
- `@ist-os/web` (`http://localhost:3000/login`)

Stop all 4 local processes (keeping Docker containers intact):

```powershell
.\scripts\stop-ist-os.ps1
```

---

## 4. Cloudflare Tunnel Ingress & Same-Origin Cookie Routing

Use `infra/pilot/cloudflared-config.example.yml` as your tunnel template.

### Cookie & Origin Architecture
- **Same-origin `/api/*` and `/sse/*` on `pilot.<domain>` (`:3000`)**: `apps/web/next.config.ts` proxies `/api/:path*` and `/sse/:path*` to `IST_API_ORIGIN` (`http://127.0.0.1:8000`). Keeping browser API/SSE traffic on `pilot.<domain>` ensures `SameSite=Strict` refresh cookies stay valid and matches the single `IST_WEBAUTHN_RP_ID` (`pilot.<domain>`).
- **Cookie-free `anon.<domain>` (`:8001`)**: Air-gapped Anon Pulse runs on its own origin with `credentials: "omit"` and zero cookies or identity headers.
- **Realtime & Media**: Map `yjs.<domain>` to `:1234` (Hocuspocus CRDT) and `livekit.<domain>` to `:7880` (LiveKit signaling), ending with `- service: http_status:404`.

### Multi-Device Presigned Uploads (`IST_S3_PUBLIC_ENDPOINT` & RustFS CORS)
- **Single-host localhost demo**: `IST_S3_ENDPOINT_URL=http://localhost:9000` works directly; `S3StorageClient.ensure_bucket_exists()` automatically applies a RustFS bucket CORS rule allowing `GET`, `PUT`, and `HEAD` from `IST_CORS_ORIGINS` (including `http://localhost:3000`).
- **Multi-device pilot via tunnel**: Phones/laptops on external networks cannot reach `localhost:9000`. Expose RustFS via `s3.<pilot-domain>` -> `http://localhost:9000`, set `IST_S3_PUBLIC_ENDPOINT=https://s3.<pilot-domain>` (keeping `IST_S3_ENDPOINT_URL=http://localhost:9000` for backend OCR reads), and include `https://pilot.<pilot-domain>` in `IST_CORS_ORIGINS` so RustFS accepts browser `PUT` preflights from external devices.

Launch the tunnel:

```powershell
cloudflared tunnel --config C:\Users\<USER>\.cloudflared\config.yml run <TUNNEL_UUID>
```

---

## 5. Mobile Companion Internal Android `.apk` (`apps/mobile/eas.json`)

Build an internal installable Android `.apk` with Expo EAS:

```powershell
cd apps/mobile
npx eas-cli build --platform android --profile preview
```

The `preview` profile in `apps/mobile/eas.json` sets `"distribution": "internal"` and `"android": { "buildType": "apk" }` for direct sideloading on pilot Android devices.
