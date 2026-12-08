import { execFileSync, spawn } from "node:child_process";
import { generateKeyPairSync } from "node:crypto";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import AxeBuilder from "@axe-core/playwright";
import { chromium } from "@playwright/test";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const WEB_ROOT = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(WEB_ROOT, "..", "..");
const AUDIT_DIR = path.join(REPO_ROOT, "artifacts", "system-audit");
const PYTHON_EXE = path.join(REPO_ROOT, ".venv", "Scripts", "python.exe");

const BASE_URL = "http://localhost:3000";
const API_ORIGIN = "http://127.0.0.1:8000";
const ANON_ORIGIN = "http://127.0.0.1:8001";
const PUNE_CAMPUS_ID = "019b0000-0000-7000-8000-000000000001";

const AUDIT_TAG = Date.now().toString(36).slice(-6);
const ACCOUNTS = {
  student: `audit.stu.${AUDIT_TAG}@ist.edu.in`,
  faculty: `audit.fac.${AUDIT_TAG}@ist.edu.in`,
  dean: `audit.dean.${AUDIT_TAG}@ist.edu.in`,
};

const FALLBACK_PATTERNS = [
  "No course attendance",
  "No scheduled",
  "No active campus broadcasts",
  "No campus events",
  "No SLA tickets",
  "No enrolled courses",
  "undefined",
  "NaN",
  "[object Object]",
];

async function probeUrl(url, timeoutMs = 2000) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(url, { signal: ctrl.signal });
    const body = await res.text();
    return { reachable: true, status: res.status, ok: res.ok, body };
  } catch (err) {
    return {
      reachable: false,
      status: null,
      ok: false,
      error: err instanceof Error ? err.message : String(err),
    };
  } finally {
    clearTimeout(timer);
  }
}

async function waitReady(url, label, timeoutMs = 45_000) {
  const deadline = Date.now() + timeoutMs;
  let last = null;
  while (Date.now() < deadline) {
    last = await probeUrl(url, 2000);
    if (last.reachable && last.status >= 200 && last.status < 400) {
      return last;
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(
    `${label} did not become ready at ${url}: ${JSON.stringify(last)}`
  );
}

function runPythonStdin(pyCode, args = []) {
  const stdout = execFileSync(PYTHON_EXE, ["-", ...args], {
    cwd: REPO_ROOT,
    input: pyCode,
    encoding: "utf-8",
    maxBuffer: 10 * 1024 * 1024,
  });
  return stdout.trim();
}

function execCmd(cmd, args, cwd = REPO_ROOT) {
  try {
    return execFileSync(cmd, args, {
      cwd,
      encoding: "utf-8",
      stdio: ["ignore", "pipe", "pipe"],
    }).trim();
  } catch (err) {
    const out = err?.stdout ? String(err.stdout) : "";
    const errOut = err?.stderr ? String(err.stderr) : "";
    return `${out}\n${errOut}`.trim() || String(err);
  }
}

function prepareAuditDbState() {
  const py = `
import asyncio, json
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker
from ist_api.core.config import settings
from ist_api.core.db import build_async_engine, rls_transaction
from ist_api.db.seed_pilot import seed_pilot_overlay

CAMPUS_ID = UUID("019b0000-0000-7000-8000-000000000001")
AUDI_ID = UUID("019b0000-0004-7000-8000-000000000001")
BATCH_ID = UUID("019b0000-0006-7000-8000-000000000001")
COURSE_ID = UUID("019b0000-0007-7000-8000-000000000001")
CANONICAL_STUDENT = "student.pne-dypu@ist.edu.in"
AUDIT_TAG = ${JSON.stringify(AUDIT_TAG)}
STU_EMAIL = ${JSON.stringify(ACCOUNTS.student)}
FAC_EMAIL = ${JSON.stringify(ACCOUNTS.faculty)}
DEAN_EMAIL = ${JSON.stringify(ACCOUNTS.dean)}

async def main():
    eng = build_async_engine(settings.database_url)
    factory = async_sessionmaker(eng, expire_on_commit=False)

    async with rls_transaction(campus_id=CAMPUS_ID, session_factory=factory) as s:
        stu_cnt = (await s.execute(
            sa.text("SELECT count(*) FROM identity.users WHERE email = :e"),
            {"e": CANONICAL_STUDENT},
        )).scalar_one()
    if stu_cnt == 0:
        await seed_pilot_overlay(purge_e2e=False)

    stu_id = uuid4()
    fac_id = uuid4()
    dean_id = uuid4()
    created_session_id = uuid4()
    created_event_id = None
    created_ticket_id = None
    created_brief_id = None

    async with rls_transaction(campus_id=CAMPUS_ID, session_factory=factory) as s:
        await s.execute(
            sa.text("""
                INSERT INTO identity.users (
                    id, campus_id, institutional_id, email, full_name, date_of_birth,
                    is_minor, has_lawful_guardian, behavioral_profiling_enabled, base_role
                )
                VALUES
                    (:stu_id, :cid, :stu_inst, :stu_email, 'Ananya Builder (Audit)',
                     :stu_dob, false, false, true, 'STUDENT'),
                    (:fac_id, :cid, :fac_inst, :fac_email, 'Prof. Aarav (Audit)',
                     :fac_dob, false, false, true, 'FACULTY'),
                    (:dean_id, :cid, :dean_inst, :dean_email, 'Dr. Kavita Dean (Audit)',
                     :dean_dob, false, false, true, 'HOD_DEAN')
            """),
            {
                "cid": CAMPUS_ID,
                "stu_id": stu_id,
                "stu_inst": f"AUD-STU-{AUDIT_TAG}",
                "stu_email": STU_EMAIL,
                "stu_dob": date(2005, 8, 20),
                "fac_id": fac_id,
                "fac_inst": f"AUD-FAC-{AUDIT_TAG}",
                "fac_email": FAC_EMAIL,
                "fac_dob": date(1988, 5, 14),
                "dean_id": dean_id,
                "dean_inst": f"AUD-DEAN-{AUDIT_TAG}",
                "dean_email": DEAN_EMAIL,
                "dean_dob": date(1979, 11, 4),
            },
        )

        await s.execute(
            sa.text("""
                INSERT INTO academics.batch_memberships (campus_id, batch_id, student_id)
                VALUES (:cid, :bid, :stu_id)
                ON CONFLICT DO NOTHING
            """),
            {"cid": CAMPUS_ID, "bid": BATCH_ID, "stu_id": stu_id},
        )

        # Mirror canonical student's attendance records onto the ephemeral audit student
        # so the Safe-Bunk Simulator displays identical per-course standings.
        canon_row = (await s.execute(
            sa.text("SELECT id FROM identity.users WHERE email = :e"),
            {"e": CANONICAL_STUDENT},
        )).first()
        if canon_row:
            rec_rows = (await s.execute(
                sa.text("""
                    SELECT session_id, status::text, source
                    FROM attendance.records
                    WHERE student_id = :cid_uid
                """),
                {"cid_uid": canon_row[0]},
            )).all()
            for idx, (sess_id, status_txt, src) in enumerate(rec_rows):
                await s.execute(
                    sa.text("""
                        INSERT INTO attendance.records (
                            campus_id, session_id, student_id, status, source, idempotency_key
                        )
                        VALUES (
                            :cid, :sid, :stu_id, CAST(:status AS attendance.mark_status),
                            :src, :idem
                        )
                        ON CONFLICT DO NOTHING
                    """),
                    {
                        "cid": CAMPUS_ID,
                        "sid": sess_id,
                        "stu_id": stu_id,
                        "status": status_txt,
                        "src": src,
                        "idem": f"audit-{AUDIT_TAG}-{idx}",
                    },
                )

        # Create 1 ephemeral faculty attendance session for QR projection screenshot
        now = datetime.now(UTC)
        await s.execute(
            sa.text("""
                INSERT INTO attendance.sessions (
                    id, campus_id, course_id, batch_id, faculty_id, venue_id,
                    hmac_secret_enc, qr_rotation_sec, grace_window_min,
                    session_weight, opened_at, closed_at, is_locked
                )
                VALUES (
                    :sid, :cid, :course_id, :batch_id, :fac_id, :venue_id,
                    :secret, 5, 10, 1.0, :opened, NULL, false
                )
            """),
            {
                "sid": created_session_id,
                "cid": CAMPUS_ID,
                "course_id": COURSE_ID,
                "batch_id": BATCH_ID,
                "fac_id": fac_id,
                "venue_id": AUDI_ID,
                "secret": b"audit-dev-hmac-secret-32bytes!!",
                "opened": now - timedelta(minutes=5),
            },
        )

        ev_cnt = (await s.execute(sa.text("SELECT count(*) FROM arena_events.events"))).scalar_one()
        if ev_cnt == 0:
            ev_id = uuid4()
            st = now + timedelta(days=3, hours=2)
            en = st + timedelta(hours=2)
            await s.execute(
                sa.text("""
                    INSERT INTO arena_events.events (
                        id, campus_id, organizer_id, title, scope, is_od_eligible,
                        budget_inr, event_window, status
                    )
                    VALUES (
                        :eid, :cid, :org_id,
                        'Systems Architecture Colloquium (Audit Preview)',
                        'ACADEMIC_SEMINAR', true, 4500,
                        tstzrange(:st, :en, '[)'), 'IN_APPROVAL'
                    )
                """),
                {"eid": ev_id, "cid": CAMPUS_ID, "org_id": stu_id, "st": st, "en": en},
            )
            await s.execute(
                sa.text("""
                    INSERT INTO arena_events.venue_bookings (
                        campus_id, venue_id, event_id, booked_by, booking_slot, status
                    )
                    VALUES (
                        :cid, :vid, :eid, :uid, tstzrange(:st, :en, '[)'), 'HELD'
                    )
                """),
                {"cid": CAMPUS_ID, "vid": AUDI_ID, "eid": ev_id, "uid": stu_id, "st": st, "en": en},
            )
            fac_node_id = uuid4()
            await s.execute(
                sa.text("""
                    INSERT INTO arena_events.approval_nodes (
                        id, campus_id, event_id, stage_name, depends_on_node_ids,
                        approver_role, decision
                    )
                    VALUES
                        (:nid1, :cid, :eid, 'Faculty Advisor', ARRAY[]::uuid[], 'FACULTY', 'PENDING'),
                        (:nid2, :cid, :eid, 'Campus Ops', ARRAY[CAST(:nid1 AS uuid)], 'CAMPUS_OPS', 'PENDING')
                """),
                {"nid1": fac_node_id, "nid2": uuid4(), "cid": CAMPUS_ID, "eid": ev_id},
            )
            created_event_id = str(ev_id)

        t_cnt = (await s.execute(sa.text("SELECT count(*) FROM ops_sla.tickets"))).scalar_one()
        if t_cnt == 0:
            tid = uuid4()
            await s.execute(
                sa.text("""
                    INSERT INTO ops_sla.tickets (
                        id, campus_id, reporter_id, category, severity, title,
                        description, venue_id, status, escalation_level, sla_due_at
                    )
                    VALUES (
                        :tid, :cid, :uid, 'LAB_HARDWARE', 'P1_CRITICAL',
                        'AUDI-A Projector HDMI Matrix Intermittency',
                        'Live lecture HDMI port flickering during Systems & Algorithms session.',
                        :vid, 'OPEN', 0, :due
                    )
                """),
                {
                    "tid": tid,
                    "cid": CAMPUS_ID,
                    "uid": stu_id,
                    "vid": AUDI_ID,
                    "due": now + timedelta(minutes=85),
                },
            )
            created_ticket_id = str(tid)

        b_cnt = (await s.execute(sa.text("SELECT count(*) FROM ops_sla.radar_briefs"))).scalar_one()
        if b_cnt == 0:
            bid = uuid4()
            today = now.date()
            pts = [
                "CS101 & AI204 attendance cohorts remain stable; SE202 has 1 borderline condonation-band alert requiring faculty office-hour outreach.",
                "LAB_HARDWARE P1 SLA queue in AUDI-A is within 85m response window with zero overdue escalations.",
                "Venue utilization across AUDI-A and LAB-AI1 is at 68% capacity; Seminar Hall B has open evening slots.",
            ]
            await s.execute(
                sa.text("""
                    INSERT INTO ops_sla.radar_briefs (
                        id, campus_id, brief_date, summary_points, detainment_alerts,
                        sla_anomalies, venue_utilization, anon_pulse_themes,
                        dpdp_minors_excluded, exam_focus_suppressed, model_used
                    )
                    VALUES (
                        :bid, :cid, :bdate, CAST(:pts AS jsonb),
                        '[{"course_code":"SE202","band":"DETAINED_RISK","count":1}]'::jsonb,
                        '[{"category":"LAB_HARDWARE","open":1}]'::jsonb,
                        '[{"venue":"AUDI-A","utilization_pct":68}]'::jsonb,
                        '[]'::jsonb, 1, false, 'gemini-2.5-flash-audit-preview'
                    )
                """),
                {"bid": bid, "cid": CAMPUS_ID, "bdate": today, "pts": json.dumps(pts)},
            )
            created_brief_id = str(bid)

    await eng.dispose()

    mig_eng = build_async_engine(settings.migrator_database_url)
    try:
        async with mig_eng.begin() as conn:
            await conn.execute(sa.text("SELECT set_config('app.campus_id', :cid, true)"), {"cid": str(CAMPUS_ID)})
            await conn.execute(sa.text("SELECT set_config('app.cross_campus', 'true', true)"))
            await conn.execute(sa.text("REFRESH MATERIALIZED VIEW attendance.student_course_standing_mv"))
    finally:
        await mig_eng.dispose()

    print(json.dumps({
        "user_ids": [str(stu_id), str(fac_id), str(dean_id)],
        "created_session_id": str(created_session_id),
        "created_event_id": created_event_id,
        "created_ticket_id": created_ticket_id,
        "created_brief_id": created_brief_id,
    }))

asyncio.run(main())
`;
  const out = runPythonStdin(py);
  const lines = out.split(/\r?\n/);
  return JSON.parse(lines[lines.length - 1]);
}

function cleanupAuditDbState(state) {
  if (!state) return;
  const py = `
import asyncio, json
from uuid import UUID
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker
from ist_api.core.config import settings
from ist_api.core.db import build_async_engine, rls_transaction

state = json.loads(sys.stdin.read())
CAMPUS_ID = UUID("019b0000-0000-7000-8000-000000000001")

async def main():
    eng = build_async_engine(settings.database_url)
    factory = async_sessionmaker(eng, expire_on_commit=False)
    user_ids = [UUID(x) for x in state.get("user_ids", [])]

    async with rls_transaction(campus_id=CAMPUS_ID, session_factory=factory) as s:
        ev_id = state.get("created_event_id")
        if ev_id:
            eid = UUID(ev_id)
            await s.execute(sa.text("DELETE FROM arena_events.approval_nodes WHERE event_id = :eid"), {"eid": eid})
            await s.execute(sa.text("DELETE FROM arena_events.venue_bookings WHERE event_id = :eid"), {"eid": eid})
            await s.execute(sa.text("DELETE FROM arena_events.events WHERE id = :eid"), {"eid": eid})

        tid = state.get("created_ticket_id")
        if tid:
            await s.execute(sa.text("DELETE FROM ops_sla.tickets WHERE id = :tid"), {"tid": UUID(tid)})

        bid = state.get("created_brief_id")
        if bid:
            await s.execute(sa.text("DELETE FROM ops_sla.radar_briefs WHERE id = :bid"), {"bid": UUID(bid)})

        if user_ids:
            await s.execute(sa.text("DELETE FROM attendance.records WHERE student_id = ANY(:uids)"), {"uids": user_ids})
            await s.execute(sa.text("DELETE FROM academics.batch_memberships WHERE student_id = ANY(:uids)"), {"uids": user_ids})
            await s.execute(sa.text("DELETE FROM identity.passkeys WHERE user_id = ANY(:uids)"), {"uids": user_ids})

        sess_id = state.get("created_session_id")
        if sess_id:
            await s.execute(sa.text("DELETE FROM attendance.sessions WHERE id = :sid"), {"sid": UUID(sess_id)})

        if user_ids:
            await s.execute(sa.text("DELETE FROM identity.users WHERE id = ANY(:uids)"), {"uids": user_ids})

    await eng.dispose()

    mig_eng = build_async_engine(settings.migrator_database_url)
    try:
        async with mig_eng.begin() as conn:
            await conn.execute(sa.text("SELECT set_config('app.campus_id', :cid, true)"), {"cid": str(CAMPUS_ID)})
            await conn.execute(sa.text("SELECT set_config('app.cross_campus', 'true', true)"))
            await conn.execute(sa.text("REFRESH MATERIALIZED VIEW attendance.student_course_standing_mv"))
    finally:
        await mig_eng.dispose()

asyncio.run(main())
`;
  execFileSync(PYTHON_EXE, ["-"], {
    cwd: REPO_ROOT,
    input: py.replace(
      "state = json.loads(sys.stdin.read())",
      `state = json.loads(${JSON.stringify(JSON.stringify(state))})`
    ),
    encoding: "utf-8",
  });
}

async function ensureLocalStack() {
  const started = [];
  const logs = {};
  const stop = () => {
    for (const item of started.reverse()) {
      try {
        if (process.platform === "win32" && item.proc.pid) {
          execFileSync("taskkill.exe", ["/PID", String(item.proc.pid), "/T", "/F"], {
            stdio: "ignore",
          });
        } else {
          item.proc.kill("SIGTERM");
        }
      } catch {
        // ignore already-exited process
      }
    }
  };
  const attachLog = (name, proc) => {
    logs[name] = "";
    const append = (chunk) => {
      logs[name] = `${logs[name]}${String(chunk)}`.slice(-4000);
    };
    proc.stdout?.on("data", append);
    proc.stderr?.on("data", append);
  };

  const apiUp = (await probeUrl(`${API_ORIGIN}/healthz`)).reachable;
  const anonUp = (await probeUrl(`${ANON_ORIGIN}/healthz`)).reachable;
  const webUp = (await probeUrl(`${BASE_URL}/login`)).reachable;

  const { privateKey, publicKey } = generateKeyPairSync("rsa", {
    modulusLength: 2048,
    publicKeyEncoding: { type: "spki", format: "pem" },
    privateKeyEncoding: { type: "pkcs8", format: "pem" },
  });

  if (!apiUp) {
    const proc = spawn(
      PYTHON_EXE,
      ["-m", "uvicorn", "ist_api.main:app", "--host", "127.0.0.1", "--port", "8000"],
      {
        cwd: REPO_ROOT,
        env: {
          ...process.env,
          PYTHONUNBUFFERED: "1",
          IST_ANON_RSA_PRIVATE_KEY_PEM: privateKey,
          IST_ANON_RSA_PUBLIC_KEY_PEM: publicKey,
        },
        stdio: ["ignore", "pipe", "pipe"],
      }
    );
    attachLog("ist-api", proc);
    started.push({ name: "ist-api (:8000)", proc });
  }

  if (!anonUp) {
    const proc = spawn(
      PYTHON_EXE,
      ["-m", "uvicorn", "ist_anon_pulse.main:app", "--host", "127.0.0.1", "--port", "8001"],
      {
        cwd: REPO_ROOT,
        env: {
          ...process.env,
          IST_ANON_RSA_PUBLIC_KEY_PEM: publicKey,
          IST_ANON_JITTER_MIN_SEC: "1",
          IST_ANON_JITTER_MAX_SEC: "2",
        },
        stdio: ["ignore", "pipe", "pipe"],
      }
    );
    attachLog("ist-anon-pulse", proc);
    started.push({ name: "ist-anon-pulse (:8001)", proc });
  }

  if (!webUp) {
    const hasBuild = existsSync(path.join(WEB_ROOT, ".next", "BUILD_ID"));
    const nextCmd = hasBuild
      ? ["--filter", "@ist-os/web", "exec", "next", "start", "-p", "3000", "-H", "localhost"]
      : ["--filter", "@ist-os/web", "exec", "next", "dev", "--turbopack", "-p", "3000", "-H", "localhost"];
    const proc =
      process.platform === "win32"
        ? spawn("cmd.exe", ["/c", "pnpm.cmd", ...nextCmd], {
            cwd: REPO_ROOT,
            env: {
              ...process.env,
              IST_API_ORIGIN: API_ORIGIN,
              NEXT_PUBLIC_ANON_PULSE_ORIGIN: "http://localhost:8001",
              NEXT_PUBLIC_WS_ORIGIN: "ws://localhost:8000",
            },
            stdio: ["ignore", "pipe", "pipe"],
          })
        : spawn("pnpm", nextCmd, {
            cwd: REPO_ROOT,
            env: {
              ...process.env,
              IST_API_ORIGIN: API_ORIGIN,
              NEXT_PUBLIC_ANON_PULSE_ORIGIN: "http://localhost:8001",
              NEXT_PUBLIC_WS_ORIGIN: "ws://localhost:8000",
            },
            stdio: ["ignore", "pipe", "pipe"],
          });
    attachLog("ist-web", proc);
    started.push({ name: "ist-web (:3000)", proc });
  }

  try {
    await waitReady(`${API_ORIGIN}/healthz`, "ist-api", 150_000);
    await waitReady(`${ANON_ORIGIN}/healthz`, "ist-anon-pulse", 60_000);
    await waitReady(`${BASE_URL}/login`, "ist-web", 60_000);
  } catch (err) {
    stop();
    const detail = Object.entries(logs)
      .map(([k, v]) => `[${k}]\n${v}`)
      .join("\n");
    throw new Error(`${err instanceof Error ? err.message : String(err)}\n${detail}`);
  }

  return {
    reused: { api: apiUp, anonPulse: anonUp, web: webUp },
    stop,
  };
}

function attachTelemetry(page) {
  const bucket = {
    consoleErrors: [],
    consoleWarnings: [],
    pageErrors: [],
    failedRequests: [],
    failedWebSockets: [],
  };

  page.on("console", (msg) => {
    const type = msg.type();
    const text = msg.text();
    if (type === "error") {
      bucket.consoleErrors.push(text);
    } else if (type === "warning") {
      bucket.consoleWarnings.push(text);
    }
  });

  page.on("pageerror", (err) => {
    bucket.pageErrors.push(err instanceof Error ? err.message : String(err));
  });

  page.on("response", (res) => {
    if (res.status() >= 400) {
      bucket.failedRequests.push({
        kind: "http",
        method: res.request().method(),
        url: res.url(),
        status: res.status(),
      });
    }
  });

  page.on("requestfailed", (req) => {
    const failure = req.failure()?.errorText ?? "FAILED";
    // EventSource connections closed on intentional page navigation emit net::ERR_ABORTED
    if (failure === "net::ERR_ABORTED" && req.url().includes("/sse/")) {
      return;
    }
    bucket.failedRequests.push({
      kind: "requestfailed",
      method: req.method(),
      url: req.url(),
      error: failure,
    });
  });

  page.on("websocket", (ws) => {
    ws.on("socketerror", (err) => {
      bucket.failedWebSockets.push({ url: ws.url(), error: String(err) });
    });
    ws.on("close", () => {
      // tracked via UI WS status pill too
    });
  });

  return {
    reset() {
      bucket.consoleErrors = [];
      bucket.consoleWarnings = [];
      bucket.pageErrors = [];
      bucket.failedRequests = [];
      bucket.failedWebSockets = [];
    },
    snapshot() {
      return {
        consoleErrors: [...bucket.consoleErrors],
        consoleWarnings: [...bucket.consoleWarnings],
        pageErrors: [...bucket.pageErrors],
        failedRequests: [...bucket.failedRequests],
        failedWebSockets: [...bucket.failedWebSockets],
      };
    },
  };
}

async function loginWithVirtualPasskey(context, page, email, campusId = PUNE_CAMPUS_ID) {
  const cdp = await context.newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "internal",
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: true,
    },
  });

  await page.goto(`${BASE_URL}/login`, { waitUntil: "domcontentloaded" });
  await page.getByLabel(/Campus Tenant/i).selectOption(campusId);
  await page.getByLabel(/Institutional Email/i).fill(email);
  await page.getByTestId("oidc-bootstrap-btn").click();
  await page.getByTestId("register-passkey-btn").waitFor({ state: "visible", timeout: 15_000 });

  await page.getByTestId("register-passkey-btn").click();
  await page
    .locator('[data-testid="login-passkey-btn"]:not([disabled])')
    .waitFor({ state: "visible", timeout: 15_000 });

  await page.getByTestId("login-passkey-btn").click();
  await page.waitForURL("**/horizon", { timeout: 15_000 });
}

async function captureScreenAudit({
  page,
  tracker,
  filename,
  role,
  route,
  viewport,
  notes = {},
  skipAxe = false,
}) {
  await page
    .waitForFunction(
      () => {
        const mainDiv = document.querySelector("main > div");
        if (!mainDiv) return true;
        return getComputedStyle(mainDiv).opacity === "1";
      },
      { timeout: 5000 }
    )
    .catch(() => {});
  await page.waitForTimeout(250);

  const domTelemetry = await page.evaluate((patterns) => {
    const bodyText = document.body?.innerText ?? "";
    const matchedFallbacks = patterns.filter((pat) => {
      if (pat === "undefined" || pat === "NaN") {
        return new RegExp(`\\b${pat}\\b`).test(bodyText);
      }
      return bodyText.includes(pat);
    });
    const scrollWidth = document.documentElement.scrollWidth;
    const innerWidth = window.innerWidth;
    const asideCount = document.querySelectorAll("aside, [data-sidebar]").length;
    const aiBubbleCount = document.querySelectorAll("[data-ai-bubble], .ai-chat-bubble").length;
    return {
      url: window.location.href,
      theme: document.documentElement.getAttribute("data-theme"),
      scrollWidth,
      innerWidth,
      horizontalOverflow: scrollWidth > innerWidth + 1,
      asideCount,
      aiBubbleCount,
      matchedFallbacks,
    };
  }, FALLBACK_PATTERNS);

  let axeSummary = {
    totalViolations: 0,
    criticalOrSeriousCount: 0,
    violations: [],
  };
  if (!skipAxe) {
    const axe = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
      .analyze();
    axeSummary = {
      totalViolations: axe.violations.length,
      criticalOrSeriousCount: axe.violations.filter(
        (v) => v.impact === "critical" || v.impact === "serious"
      ).length,
      violations: axe.violations.map((v) => ({
        id: v.id,
        impact: v.impact,
        description: v.description,
        nodes: v.nodes.length,
        targets: v.nodes.slice(0, 3).map((n) => n.target.join(" ")),
      })),
    };
  }

  const outPath = path.join(AUDIT_DIR, filename);
  await page.screenshot({ path: outPath, fullPage: true });
  const events = tracker.snapshot();

  return {
    filename,
    role,
    route,
    viewport,
    ...domTelemetry,
    ...events,
    axe: axeSummary,
    notes,
  };
}

function formatMarkdownReport(systemHealth, screens) {
  const totalConsoleErrors = screens.reduce((a, s) => a + s.consoleErrors.length, 0);
  const totalConsoleWarnings = screens.reduce((a, s) => a + s.consoleWarnings.length, 0);
  const totalPageErrors = screens.reduce((a, s) => a + s.pageErrors.length, 0);
  const totalFailedReqs = screens.reduce((a, s) => a + s.failedRequests.length, 0);
  const totalFailedWs = screens.reduce((a, s) => a + s.failedWebSockets.length, 0);
  const totalOverflows = screens.filter((s) => s.horizontalOverflow).length;
  const totalAxeCrit = screens.reduce((a, s) => a + s.axe.criticalOrSeriousCount, 0);
  const totalAxeAll = screens.reduce((a, s) => a + s.axe.totalViolations, 0);

  const lines = [
    "# IST OS Full-System Visual & Telemetry Audit Report",
    "",
    `Generated: ${systemHealth.generatedAt}`,
    "",
    "## 1. System Health Snapshot",
    "",
    `- **Core API (\`:8000/health\`)**: HTTP ${systemHealth.endpoints.apiHealth.status ?? "UNREACHABLE"} (${systemHealth.endpoints.apiHealth.ok ? "OK" : "NOT FOUND — canonical probe is `/healthz`"})`,
    `- **Core API (\`:8000/healthz\`)**: HTTP ${systemHealth.endpoints.apiHealthz.status ?? "UNREACHABLE"} — \`${systemHealth.endpoints.apiHealthz.body ?? systemHealth.endpoints.apiHealthz.error ?? ""}\``,
    `- **Anon-Pulse (\`:8001/health\`)**: HTTP ${systemHealth.endpoints.anonHealth.status ?? "UNREACHABLE"} (${systemHealth.endpoints.anonHealth.ok ? "OK" : "NOT FOUND — canonical probe is `/healthz`"})`,
    `- **Anon-Pulse (\`:8001/healthz\`)**: HTTP ${systemHealth.endpoints.anonHealthz.status ?? "UNREACHABLE"} — \`${systemHealth.endpoints.anonHealthz.body ?? systemHealth.endpoints.anonHealthz.error ?? ""}\``,
    `- **Web App (\`:3000/login\`)**: HTTP ${systemHealth.endpoints.webLogin.status ?? "UNREACHABLE"}`,
    `- **Alembic Current Revision**: \`${systemHealth.alembicRevision}\``,
    `- **Server Reuse**: API=${systemHealth.serverReused.api}, Anon-Pulse=${systemHealth.serverReused.anonPulse}, Web=${systemHealth.serverReused.web}`,
    "",
    "### Docker Compose Parity (`docker compose -f infra/docker/docker-compose.dev.yml ps`)",
    "```",
    systemHealth.dockerPs,
    "```",
    "",
    "### Git Working Tree (`git status --short`)",
    "```",
    systemHealth.gitStatus || "(clean)",
    "```",
    "",
    "## 2. Aggregate Telemetry Summary",
    "",
    `- **Screens Captured**: ${screens.length} / 16`,
    `- **Console Errors**: ${totalConsoleErrors}`,
    `- **Console Warnings**: ${totalConsoleWarnings}`,
    `- **Uncaught Page Errors**: ${totalPageErrors}`,
    `- **Failed Network Requests (HTTP >= 400 / aborted)**: ${totalFailedReqs}`,
    `- **Failed WebSockets**: ${totalFailedWs}`,
    `- **Horizontal Overflow Pages**: ${totalOverflows}`,
    `- **axe-core WCAG 2.1 AA Violations**: ${totalAxeAll} total (${totalAxeCrit} critical/serious)`,
    "",
    "## 3. Per-Screen Audit Matrix",
    "",
    "| Screenshot | Role | Route | Viewport | Overflow | Console Err/Warn | PageErr | Net >=400 | Fallbacks | Axe (Crit+Ser / All) |",
    "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
  ];

  for (const s of screens) {
    const fb = s.matchedFallbacks.length ? s.matchedFallbacks.join(", ") : "none";
    lines.push(
      `| \`${s.filename}\` | ${s.role} | \`${s.route}\` | ${s.viewport} | ${s.horizontalOverflow ? `YES (${s.scrollWidth}>${s.innerWidth})` : "no"} | ${s.consoleErrors.length}/${s.consoleWarnings.length} | ${s.pageErrors.length} | ${s.failedRequests.length} | ${fb} | ${s.axe.criticalOrSeriousCount}/${s.axe.totalViolations} |`
    );
  }

  lines.push("", "## 4. Detailed Findings per Screen", "");
  for (const s of screens) {
    lines.push(`### \`${s.filename}\` (${s.role} — \`${s.route}\`)`);
    lines.push(`- **Viewport**: ${s.viewport} | **Theme**: \`${s.theme}\` | **Overflow**: ${s.scrollWidth}px / ${s.innerWidth}px`);
    lines.push(`- **Spatial Checks**: asides=${s.asideCount}, aiBubbles=${s.aiBubbleCount}`);
    if (Object.keys(s.notes).length > 0) {
      lines.push(`- **Checks / Notes**: \`${JSON.stringify(s.notes)}\``);
    }
    if (s.consoleErrors.length > 0) {
      lines.push(`- **Console Errors**:`);
      for (const e of s.consoleErrors) lines.push(`  - \`${e}\``);
    }
    if (s.consoleWarnings.length > 0) {
      lines.push(`- **Console Warnings**:`);
      for (const w of s.consoleWarnings) lines.push(`  - \`${w}\``);
    }
    if (s.pageErrors.length > 0) {
      lines.push(`- **Page Errors**:`);
      for (const p of s.pageErrors) lines.push(`  - \`${p}\``);
    }
    if (s.failedRequests.length > 0) {
      lines.push(`- **Failed Network Requests**:`);
      for (const r of s.failedRequests) {
        lines.push(`  - ${r.kind} ${r.method} ${r.url} -> ${r.status ?? r.error}`);
      }
    }
    if (s.failedWebSockets.length > 0) {
      lines.push(`- **Failed WebSockets**: ${JSON.stringify(s.failedWebSockets)}`);
    }
    if (s.matchedFallbacks.length > 0) {
      lines.push(`- **Fallback Strings Visible**: ${s.matchedFallbacks.join(", ")}`);
    }
    if (s.axe.violations.length > 0) {
      lines.push(`- **axe-core WCAG 2.1 AA Violations**:`);
      for (const v of s.axe.violations) {
        lines.push(`  - [${v.impact}] \`${v.id}\` (${v.nodes} nodes): ${v.description} — targets: \`${v.targets.join(", ")}\``);
      }
    } else {
      lines.push(`- **axe-core WCAG 2.1 AA**: 0 violations`);
    }
    lines.push("");
  }

  return lines.join("\n");
}

async function main() {
  mkdirSync(AUDIT_DIR, { recursive: true });

  const stack = await ensureLocalStack();
  const dbState = prepareAuditDbState();
  const screens = [];

  let browser;
  try {
    const systemHealth = {
      generatedAt: new Date().toISOString(),
      serverReused: stack.reused,
      endpoints: {
        apiHealth: await probeUrl(`${API_ORIGIN}/health`),
        apiHealthz: await probeUrl(`${API_ORIGIN}/healthz`),
        anonHealth: await probeUrl(`${ANON_ORIGIN}/health`),
        anonHealthz: await probeUrl(`${ANON_ORIGIN}/healthz`),
        webLogin: await probeUrl(`${BASE_URL}/login`),
      },
      dockerPs: execCmd("docker", ["compose", "-f", "infra/docker/docker-compose.dev.yml", "ps"]),
      alembicRevision: execCmd(
        PYTHON_EXE,
        ["-m", "alembic", "current"],
        path.join(REPO_ROOT, "services", "api")
      ),
      gitStatus: execCmd("git", ["status", "--short"]),
    };

    browser = await chromium.launch({ headless: true });

    // =========================================================================
    // 1. UNAUTHENTICATED LOGIN
    // =========================================================================
    {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await ctx.newPage();
      const tracker = attachTelemetry(page);
      await page.goto(`${BASE_URL}/login`, { waitUntil: "networkidle" });
      await page.getByTestId("oidc-bootstrap-btn").waitFor({ state: "visible" });
      screens.push(
        await captureScreenAudit({
          page,
          tracker,
          filename: "01_login.png",
          role: "UNAUTHENTICATED",
          route: "/login",
          viewport: "1440x900",
        })
      );
      await ctx.close();
    }

    // =========================================================================
    // 2. STUDENT ROLE (Ananya Builder)
    // =========================================================================
    {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await ctx.newPage();
      const tracker = attachTelemetry(page);
      await loginWithVirtualPasskey(ctx, page, ACCOUNTS.student);

      // 02: /horizon DEFAULT lens
      tracker.reset();
      await page.goto(`${BASE_URL}/horizon`, { waitUntil: "networkidle" });
      await page.getByTestId("kinetic-dock").waitFor({ state: "visible" });
      await page.getByTestId("non-academic-pulse-toast").waitFor({ state: "visible" });
      screens.push(
        await captureScreenAudit({
          page,
          tracker,
          filename: "02_student_horizon_default.png",
          role: "STUDENT",
          route: "/horizon",
          viewport: "1440x900",
        })
      );

      // 03: /horizon EXAM_FOCUS lens
      tracker.reset();
      const patchWait = page.waitForResponse(
        (res) =>
          res.url().includes("/api/v1/identity/preferences") &&
          res.request().method() === "PATCH"
      );
      await page.getByTestId("lens-btn-EXAM_FOCUS").click();
      await patchWait;
      await page.getByTestId("exam-focus-modules").waitFor({ state: "visible" });
      screens.push(
        await captureScreenAudit({
          page,
          tracker,
          filename: "03_student_horizon_exam_lens.png",
          role: "STUDENT",
          route: "/horizon (EXAM_FOCUS)",
          viewport: "1440x900",
        })
      );

      // Restore DEFAULT lens immediately for subsequent screens
      const restoreWait = page.waitForResponse(
        (res) =>
          res.url().includes("/api/v1/identity/preferences") &&
          res.request().method() === "PATCH"
      );
      await page.getByTestId("lens-btn-DEFAULT").click();
      await restoreWait;

      // 04: /attendance
      tracker.reset();
      await page.getByTestId("dock-link-attendance").click();
      await page.waitForURL("**/attendance");
      await page.getByTestId("sim-course-CS101").waitFor({ state: "visible", timeout: 15_000 });
      await page.getByTestId("web-qr-scanner-card").waitFor({ state: "visible" });
      await page.getByTestId("medical-ocr-panel").waitFor({ state: "visible" });
      screens.push(
        await captureScreenAudit({
          page,
          tracker,
          filename: "04_student_attendance.png",
          role: "STUDENT",
          route: "/attendance",
          viewport: "1440x900",
        })
      );

      // 05: /arena (read-only DAG badges, zero Approve/Reject buttons)
      tracker.reset();
      await page.getByTestId("dock-link-arena").click();
      await page.waitForURL("**/arena");
      await page.locator('[data-testid^="arena-node-readonly-"]').first().waitFor({
        state: "visible",
        timeout: 15_000,
      });
      const approveBtnCount = await page.getByRole("button", { name: /^Approve$/i }).count();
      const rejectBtnCount = await page.getByRole("button", { name: /^Reject$/i }).count();
      const readonlyBadgeCount = await page.locator('[data-testid^="arena-node-readonly-"]').count();
      screens.push(
        await captureScreenAudit({
          page,
          tracker,
          filename: "05_student_arena.png",
          role: "STUDENT",
          route: "/arena",
          viewport: "1440x900",
          notes: { approveBtnCount, rejectBtnCount, readonlyBadgeCount },
        })
      );

      // 06: /ecosystem (check Forge, Pulse, Live Rooms tabs)
      tracker.reset();
      await page.getByTestId("dock-link-ecosystem").click();
      await page.waitForURL("**/ecosystem");
      await page.getByTestId("ecosystem-phase4a-canvas").waitFor({ state: "visible" });
      await page.getByTestId("ecosystem-tab-FORGE").click();
      await page.getByTestId("forge-panel").waitFor({ state: "visible" });
      await page.getByTestId("ecosystem-tab-ROOMS").click();
      await page.getByTestId("live-rooms-shell").waitFor({ state: "visible" });
      await page.getByTestId("ecosystem-tab-PULSE").click();
      await page.getByTestId("pulse-panel").waitFor({ state: "visible" });
      screens.push(
        await captureScreenAudit({
          page,
          tracker,
          filename: "06_student_ecosystem.png",
          role: "STUDENT",
          route: "/ecosystem",
          viewport: "1440x900",
          notes: { verifiedTabs: ["FORGE", "ROOMS", "PULSE"] },
        })
      );

      // 07: Cmd+K starter chips
      tracker.reset();
      await page.keyboard.press("Control+k");
      await page.getByTestId("omni-command-bar").waitFor({ state: "visible" });
      await page.getByTestId("cmdk-starter-chips").waitFor({ state: "visible" });
      const cmdkOpenMs = await page.evaluate(() => window.__istCmdkOpenMs ?? null);
      screens.push(
        await captureScreenAudit({
          page,
          tracker,
          filename: "07_student_cmdk_chips.png",
          role: "STUDENT",
          route: "/ecosystem (⌘K)",
          viewport: "1440x900",
          notes: { cmdkOpenMs },
        })
      );

      // 08: Cmd+K "what can AI do?"
      tracker.reset();
      await page.getByTestId("cmdk-input").fill("what can AI do?");
      await page.getByTestId("cmdk-ask-ai-btn").click();
      await page.getByTestId("cmdk-read-result").waitFor({ state: "visible", timeout: 15_000 });
      screens.push(
        await captureScreenAudit({
          page,
          tracker,
          filename: "08_student_cmdk_rag_and_help.png",
          role: "STUDENT",
          route: "/ecosystem (⌘K Help)",
          viewport: "1440x900",
        })
      );
      await page.keyboard.press("Escape");
      await page.getByTestId("omni-command-bar").waitFor({ state: "detached" });

      // 09: Anon Pulse modal
      tracker.reset();
      await page.getByTestId("dock-anon-pulse-btn").click();
      await page.getByTestId("anon-pulse-modal").waitFor({ state: "visible" });
      screens.push(
        await captureScreenAudit({
          page,
          tracker,
          filename: "09_student_anon_pulse_modal.png",
          role: "STUDENT",
          route: "/ecosystem (Anon Pulse Modal)",
          viewport: "1440x900",
        })
      );
      await page.keyboard.press("Escape");

      // 16: Light theme check on /horizon (using same student session, then toggle back)
      await page.getByTestId("dock-link-horizon").click();
      await page.waitForURL("**/horizon");
      await page.getByTestId("non-academic-pulse-toast").waitFor({ state: "visible" });
      tracker.reset();
      const themePatch = page.waitForResponse(
        (res) =>
          res.url().includes("/api/v1/identity/preferences") &&
          res.request().method() === "PATCH"
      );
      await page.getByRole("button", { name: /Switch to light theme/i }).click();
      await themePatch;
      await page.waitForFunction(
        () => document.documentElement.getAttribute("data-theme") === "light"
      );
      screens.push(
        await captureScreenAudit({
          page,
          tracker,
          filename: "16_light_theme_horizon.png",
          role: "STUDENT",
          route: "/horizon (Light Theme)",
          viewport: "1440x900",
        })
      );
      // Restore dark theme
      const darkPatch = page.waitForResponse(
        (res) =>
          res.url().includes("/api/v1/identity/preferences") &&
          res.request().method() === "PATCH"
      );
      await page.getByRole("button", { name: /Switch to dark theme/i }).click();
      await darkPatch;

      // 10: Mobile viewport 390x844 on /attendance (same authenticated context!)
      const mobilePage = await ctx.newPage();
      await mobilePage.setViewportSize({ width: 390, height: 844 });
      const mobileTracker = attachTelemetry(mobilePage);
      await mobilePage.goto(`${BASE_URL}/attendance`, { waitUntil: "networkidle" });
      await mobilePage.getByTestId("sim-course-CS101").waitFor({ state: "visible", timeout: 15_000 });
      screens.push(
        await captureScreenAudit({
          page: mobilePage,
          tracker: mobileTracker,
          filename: "10_student_mobile_attendance.png",
          role: "STUDENT",
          route: "/attendance",
          viewport: "390x844",
        })
      );
      await mobilePage.close();
      await ctx.close();
    }

    // =========================================================================
    // 3. FACULTY ROLE
    // =========================================================================
    {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await ctx.newPage();
      const tracker = attachTelemetry(page);
      await loginWithVirtualPasskey(ctx, page, ACCOUNTS.faculty);

      // 11: /attendance with active 5s Rotating QR + WS LIVE + 2-Tap Override dropdown
      tracker.reset();
      await page.getByTestId("dock-link-attendance").click();
      await page.waitForURL("**/attendance");
      await page.getByTestId("override-student-select").waitFor({ state: "visible", timeout: 15_000 });
      const projectBtn = page.getByRole("button", { name: /^Project$/i }).first();
      await projectBtn.waitFor({ state: "visible", timeout: 15_000 });
      await projectBtn.click();
      await page.getByTestId("qr-projector-panel").waitFor({ state: "visible", timeout: 15_000 });
      await page
        .getByTestId("ws-status-pill")
        .filter({ hasText: "WS LIVE" })
        .waitFor({ state: "visible", timeout: 15_000 });
      const overrideOptions = await page
        .locator('[data-testid="override-student-select"] option')
        .count();
      screens.push(
        await captureScreenAudit({
          page,
          tracker,
          filename: "11_faculty_attendance_qr.png",
          role: "FACULTY",
          route: "/attendance (QR Projector)",
          viewport: "1440x900",
          notes: { wsStatus: "WS LIVE", overrideOptions },
        })
      );

      // 12: /arena (venue booking panel + active Approve/Reject DAG controls)
      tracker.reset();
      await page.getByTestId("dock-link-arena").click();
      await page.waitForURL("**/arena");
      await page.getByTestId("arena-venue-select").waitFor({ state: "visible" });
      await page.getByRole("button", { name: /^Approve$/i }).first().waitFor({
        state: "visible",
        timeout: 15_000,
      });
      const facApproveCount = await page.getByRole("button", { name: /^Approve$/i }).count();
      const facRejectCount = await page.getByRole("button", { name: /^Reject$/i }).count();
      screens.push(
        await captureScreenAudit({
          page,
          tracker,
          filename: "12_faculty_arena.png",
          role: "FACULTY",
          route: "/arena",
          viewport: "1440x900",
          notes: { facApproveCount, facRejectCount },
        })
      );

      // 13: /ecosystem
      tracker.reset();
      await page.getByTestId("dock-link-ecosystem").click();
      await page.waitForURL("**/ecosystem");
      await page.getByTestId("ecosystem-phase4a-canvas").waitFor({ state: "visible" });
      await page.getByTestId("pulse-panel").waitFor({ state: "visible" });
      screens.push(
        await captureScreenAudit({
          page,
          tracker,
          filename: "13_faculty_ecosystem.png",
          role: "FACULTY",
          route: "/ecosystem",
          viewport: "1440x900",
        })
      );

      await ctx.close();
    }

    // =========================================================================
    // 4. HOD_DEAN ROLE
    // =========================================================================
    {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await ctx.newPage();
      const tracker = attachTelemetry(page);
      await loginWithVirtualPasskey(ctx, page, ACCOUNTS.dean);
      await page.waitForLoadState("networkidle").catch(() => {});

      // 14: /ops (live SSE SLA countdowns + Predictive Radar 3-Point Executive Brief)
      tracker.reset();
      await page.getByTestId("dock-link-ops").click();
      await page.waitForURL("**/ops");
      await page
        .getByTestId("sse-radar-status")
        .filter({ hasText: "SSE: CONNECTED" })
        .waitFor({ state: "visible", timeout: 15_000 });
      await page.getByTestId("radar-brief-card").waitFor({ state: "visible", timeout: 15_000 });
      screens.push(
        await captureScreenAudit({
          page,
          tracker,
          filename: "14_dean_ops_radar.png",
          role: "HOD_DEAN",
          route: "/ops",
          viewport: "1440x900",
          notes: { sseConnected: true, radarBriefVisible: true },
        })
      );

      // 15: Cmd+K HITL Draft (DO NOT click Confirm)
      tracker.reset();
      await page.keyboard.press("Control+k");
      await page.getByTestId("omni-command-bar").waitFor({ state: "visible" });
      await page
        .getByTestId("cmdk-input")
        .fill("Raise a P1 ticket for projector HDMI fault in AUDI-A");
      await page.getByTestId("cmdk-ask-ai-btn").click();
      await page
        .getByTestId("cmdk-proposed-action-card")
        .waitFor({ state: "visible", timeout: 15_000 });
      screens.push(
        await captureScreenAudit({
          page,
          tracker,
          filename: "15_dean_cmdk_hitl_draft.png",
          role: "HOD_DEAN",
          route: "/ops (⌘K HITL Draft)",
          viewport: "1440x900",
          notes: { hitlConfirmed: false },
        })
      );

      await ctx.close();
    }

    // Reorder screens by filename 01..16 so reports are cleanly ordered
    screens.sort((a, b) => a.filename.localeCompare(b.filename));

    const telemetryPayload = {
      systemHealth,
      screens,
    };
    writeFileSync(
      path.join(AUDIT_DIR, "audit-telemetry.json"),
      JSON.stringify(telemetryPayload, null, 2),
      "utf-8"
    );
    writeFileSync(
      path.join(AUDIT_DIR, "AUDIT_REPORT.md"),
      formatMarkdownReport(systemHealth, screens),
      "utf-8"
    );

    console.log(`AUDIT_COMPLETE dir=${AUDIT_DIR} screens=${screens.length}`);
  } finally {
    if (browser) {
      await browser.close().catch(() => {});
    }
    try {
      cleanupAuditDbState(dbState);
    } catch (err) {
      console.error("Cleanup warning:", err);
    }
    stack.stop();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
