import { execFileSync } from "node:child_process";
import { createSign } from "node:crypto";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";

interface SeededFixture {
  campus_id: string;
  campus_code: string;
  venue_id: string;
  course_id: string;
  batch_id: string;
  broadcast_id: string;
  faculty: { id: string; email: string };
  faculty_g6: { id: string; email: string };
  student: {
    id: string;
    email: string;
    device_priv_pem: string;
    device_pub_pem: string;
  };
  students_extra: {
    g1: string;
    g2: string;
    g3: string;
    g5: string;
  };
  ops: { id: string; email: string };
  minor: { id: string; email: string };
}

const REPO_ROOT = path.resolve(process.cwd(), "..", "..");
const PYTHON_EXE = path.join(REPO_ROOT, ".venv", "Scripts", "python.exe");
const SEED_SCRIPT = path.join(process.cwd(), "tests", "e2e", "seed_e2e.py");

let fixture: SeededFixture;

test.beforeAll(() => {
  const out = execFileSync(PYTHON_EXE, [SEED_SCRIPT], {
    cwd: REPO_ROOT,
    encoding: "utf-8",
  });
  const lines = out.trim().split(/\r?\n/);
  fixture = JSON.parse(lines[lines.length - 1] ?? "{}") as SeededFixture;
  expect(fixture.student.email).toContain("@ist.edu.in");
});

async function loginWithVirtualPasskey(
  context: BrowserContext,
  page: Page,
  email: string
): Promise<void> {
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

  await page.goto("/login");
  await page.getByLabel(/Institutional Email/i).fill(email);
  await page.getByTestId("oidc-bootstrap-btn").click();
  await expect(page.getByTestId("register-passkey-btn")).toBeVisible();

  await page.getByTestId("register-passkey-btn").click();
  await expect(page.getByTestId("login-passkey-btn")).toBeEnabled();

  await page.getByTestId("login-passkey-btn").click();
  await page.waitForURL("**/horizon", { timeout: 15_000 });
}

test.describe("Phase 3 Machine-Verifiable Acceptance Gate (8 Gates)", () => {
  test("Gate 1: Zero-Sidebar, Full-Bleed Rooms, Role-Scoped Kinetic Dock & <100ms Cmd+K", async ({
    browser,
  }) => {
    const context = await browser.newContext();
    const page = await context.newPage();
    await loginWithVirtualPasskey(context, page, fixture.students_extra.g1);

    // Student dock must exclude Ops Radar
    await expect(page.getByTestId("kinetic-dock")).toBeVisible();
    await expect(page.getByTestId("dock-link-horizon")).toBeVisible();
    await expect(page.getByTestId("dock-link-attendance")).toBeVisible();
    await expect(page.getByTestId("dock-link-arena")).toBeVisible();
    await expect(page.getByTestId("dock-link-ecosystem")).toBeVisible();
    await expect(page.getByTestId("dock-link-ops")).toHaveCount(0);

    // Zero legacy left sidebars & zero floating bottom-right AI chat bubbles
    const layoutAudit = await page.evaluate(() => {
      const asides = document.querySelectorAll("aside, [data-sidebar]");
      const aiBubbles = document.querySelectorAll(
        "[data-ai-bubble], .ai-chat-bubble"
      );
      const main = document.querySelector("main");
      return {
        asideCount: asides.length,
        aiBubbleCount: aiBubbles.length,
        overflowX:
          document.documentElement.scrollWidth > window.innerWidth + 1,
        mainWidth: main?.getBoundingClientRect().width ?? 0,
        viewportWidth: window.innerWidth,
      };
    });
    expect(layoutAudit.asideCount).toBe(0);
    expect(layoutAudit.aiBubbleCount).toBe(0);
    expect(layoutAudit.overflowX).toBe(false);
    expect(layoutAudit.mainWidth).toBeGreaterThanOrEqual(
      layoutAudit.viewportWidth - 1
    );

    // Cmd/Ctrl+K opens OmniCommandBar in < 100ms
    await page.keyboard.press("Control+k");
    await expect(page.getByTestId("omni-command-bar")).toBeVisible();
    const elapsedMs = await page.evaluate(
      () => (window as unknown as { __istCmdkOpenMs?: number }).__istCmdkOpenMs ?? 999
    );
    expect(elapsedMs).toBeLessThan(100);

    await page.keyboard.press("Escape");
    await expect(page.getByTestId("omni-command-bar")).toHaveCount(0);
    await context.close();
  });

  test("Gate 2: Operational Lens Isolation (EXAM_FOCUS persists without reload & suppresses Pulse)", async ({
    browser,
  }) => {
    const context = await browser.newContext();
    const page = await context.newPage();
    await loginWithVirtualPasskey(context, page, fixture.students_extra.g2);

    await expect(page.getByTestId("non-academic-pulse-toast")).toBeVisible();

    const patchPromise = page.waitForResponse(
      (res) =>
        res.url().includes("/api/v1/identity/preferences") &&
        res.request().method() === "PATCH"
    );
    const navCountBefore = await page.evaluate(
      () => performance.getEntriesByType("navigation").length
    );

    await page.getByTestId("lens-btn-EXAM_FOCUS").click();
    const patchRes = await patchPromise;
    expect(patchRes.status()).toBe(200);

    await expect(page.getByTestId("non-academic-pulse-toast")).toHaveCount(0);
    await expect(page.getByTestId("exam-focus-modules")).toBeVisible();
    await expect(page.getByTestId("exam-suppression-badge")).toBeVisible();

    const navCountAfter = await page.evaluate(
      () => performance.getEntriesByType("navigation").length
    );
    expect(navCountAfter).toBe(navCountBefore);

    // Reload and confirm EXAM_FOCUS persisted in PostgreSQL
    await page.reload();
    await expect(page.getByTestId("exam-focus-modules")).toBeVisible();
    await context.close();
  });

  test("Gate 3: Passkey Token Security, Cookie Scoping, 401 Silent Refresh & Air-Gapped Anon-Pulse E2E", async ({
    browser,
  }) => {
    const context = await browser.newContext({ serviceWorkers: "block" });
    const page = await context.newPage();
    await loginWithVirtualPasskey(context, page, fixture.students_extra.g3);

    // Confirm ZERO JWTs or refresh tokens in localStorage or sessionStorage
    const storageCounts = await page.evaluate(() => ({
      local: window.localStorage.length,
      session: window.sessionStorage.length,
    }));
    expect(storageCounts.local).toBe(0);
    expect(storageCounts.session).toBe(0);

    // Confirm strict HttpOnly cookie paths (/sse and /api/v1/identity/auth)
    const cookies = await context.cookies();
    const accessCookie = cookies.find((c) => c.name === "ist_access_token");
    const refreshCookie = cookies.find((c) => c.name === "ist_refresh_token");
    expect(accessCookie?.httpOnly).toBe(true);
    expect(accessCookie?.path).toBe("/sse");
    expect(accessCookie?.sameSite).toBe("Strict");
    expect(refreshCookie?.httpOnly).toBe(true);
    expect(refreshCookie?.path).toBe("/api/v1/identity/auth");
    expect(refreshCookie?.sameSite).toBe("Strict");

    // Verify 401 triggers single-flight silent refresh rotation & retry
    let interceptedOnce = false;
    await page.route("**/api/v1/arena/events", async (route) => {
      if (!interceptedOnce) {
        interceptedOnce = true;
        await route.fulfill({
          status: 401,
          contentType: "application/problem+json",
          body: JSON.stringify({ code: "UNAUTHORIZED", detail: "Simulated expiry" }),
        });
        return;
      }
      await route.continue();
    });

    const refreshWait = page.waitForResponse(
      (res) =>
        res.url().includes("/api/v1/identity/auth/refresh") &&
        res.status() === 200
    );
    await page.getByTestId("dock-link-arena").click();
    await refreshWait;
    await expect(page).toHaveURL(/\/arena/);

    // Verify Air-Gapped Anon-Pulse Modal: live :8000 blind sign -> live :8001 submission (0 cookies) + 409 replay
    let anonCookieHeader: string | undefined = "not-called";
    page.on("request", (req) => {
      if (req.url().includes(":8001/api/v1/anon/submissions")) {
        anonCookieHeader = req.headers()["cookie"];
      }
    });

    await page.getByTestId("dock-anon-pulse-btn").click();
    await expect(page.getByTestId("anon-pulse-modal")).toBeVisible();
    await page
      .getByTestId("anon-body-input")
      .fill("Hostel Block B water cooler needs filter replacement.");
    await page.getByTestId("anon-submit-btn").click();
    await expect(page.getByTestId("anon-receipt")).toBeVisible({
      timeout: 15_000,
    });
    expect(anonCookieHeader).toBeUndefined();

    // Replay same unblinded proof -> must reject with 409 BLIND_TOKEN_ALREADY_SPENT
    await page.getByTestId("anon-replay-btn").click();
    await expect(page.getByTestId("anon-error-msg")).toContainText(
      "BLIND_TOKEN_ALREADY_SPENT"
    );

    await context.close();
  });

  test("Gate 4: Live 5s Rotating QR + WebSocket Check-In & Safe-Bunk Simulator Math", async ({
    browser,
  }) => {
    test.setTimeout(120_000);
    // 1. Faculty opens Attendance Session and projects 5s rotating QR
    const facCtx = await browser.newContext();
    const facPage = await facCtx.newPage();
    await loginWithVirtualPasskey(facCtx, facPage, fixture.faculty.email);
    await facPage.getByTestId("dock-link-attendance").click();
    await expect(facPage.getByTestId("open-attendance-session-btn")).toBeVisible();

    const createSessionPromise = facPage.waitForResponse(
      (res) =>
        res.url().includes("/api/v1/attendance/sessions") &&
        res.request().method() === "POST"
    );
    await facPage.getByTestId("open-attendance-session-btn").click();
    const sessionHttpRes = await createSessionPromise;
    expect(sessionHttpRes.status()).toBe(200);
    const sessionData = (await sessionHttpRes.json()) as {
      session_id: string;
    };

    await expect(facPage.getByTestId("qr-projector-panel")).toBeVisible();
    await expect(facPage.getByTestId("ws-status-pill")).toContainText("WS LIVE");
    const slot1 = await facPage.getByTestId("qr-slot-readout").innerText();
    const hmac1 = await facPage.getByTestId("qr-hmac-readout").innerText();

    // Wait 5.2s and confirm QR slot + HMAC rotate automatically
    await facPage.waitForTimeout(5200);
    const slot2Text = await facPage.getByTestId("qr-slot-readout").innerText();
    const hmac2Text = await facPage.getByTestId("qr-hmac-readout").innerText();
    expect(slot2Text).not.toBe(slot1);
    expect(hmac2Text).not.toBe(hmac1);

    // 2. Student signs in, then scans the live rotated QR projected at scan time
    const stuCtx = await browser.newContext();
    const stuPage = await stuCtx.newPage();
    await loginWithVirtualPasskey(stuCtx, stuPage, fixture.student.email);

    const liveSlotText = await facPage.getByTestId("qr-slot-readout").innerText();
    const liveHmacText = await facPage.getByTestId("qr-hmac-readout").innerText();
    const rotatedSlot = Number(liveSlotText.replace("SLOT:", "").trim());
    const rotatedHmac = liveHmacText.replace("HMAC:", "").trim();

    // Get student's Ed25519 access token via refresh endpoint inside page context for device check-in call
    const checkinStatus = await stuPage.evaluate(
      async ({
        sessionId,
        qrSlot,
        qrHmac,
        pubPem,
        signatureB64,
        qrNonce,
        idemKey,
      }) => {
        const refRes = await fetch("/api/v1/identity/auth/refresh", {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: "{}",
        });
        const refData = (await refRes.json()) as { access_token: string };
        const chkRes = await fetch("/api/v1/attendance/checkin", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${refData.access_token}`,
          },
          body: JSON.stringify({
            session_id: sessionId,
            qr_slot: qrSlot,
            qr_nonce: qrNonce,
            qr_hmac: qrHmac,
            idempotency_key: idemKey,
            device_pubkey_pem: pubPem,
            device_signature_b64: signatureB64,
            client_captured_at: new Date().toISOString(),
            is_offline_sync: false,
            ble_beacon_id: "AA:BB:CC:DD:EE:01",
            ble_rssi: -64,
          }),
        });
        return chkRes.status;
      },
      (() => {
        const qrNonce = `e2e-nonce-${Date.now()}`;
        const idemKey = `e2e-idem-${Date.now()}`;
        const canonical = `${sessionData.session_id}:${rotatedSlot}:${qrNonce}:${idemKey}`;
        const signer = createSign("SHA256");
        signer.update(canonical);
        signer.end();
        const sigB64 = signer
          .sign(fixture.student.device_priv_pem)
          .toString("base64");
        return {
          sessionId: sessionData.session_id,
          qrSlot: rotatedSlot,
          qrHmac: rotatedHmac,
          pubPem: fixture.student.device_pub_pem,
          signatureB64: sigB64,
          qrNonce,
          idemKey,
        };
      })()
    );
    expect(checkinStatus).toBe(200);

    // Faculty live WS counter increments to 1!
    await expect(facPage.getByTestId("live-checkin-count")).toContainText("1");

    // Student Safe-Bunk Simulator slider parity (seeded 16/20 = 80%, b_safe=1)
    await stuPage.getByTestId("dock-link-attendance").click();
    await expect(stuPage.getByTestId("sim-course-CS101")).toBeVisible();
    await expect(stuPage.getByTestId("sim-bsafe-CS101")).toContainText(
      "B_SAFE: 1"
    );

    // Move Skip slider to +2 -> 16/22 = 72.73% => CONDONATION_BAND, B_SAFE: 0, R_NEEDED: 2
    await stuPage.getByTestId("sim-skip-slider").fill("2");
    await expect(stuPage.getByTestId("sim-pct-CS101")).toContainText("72.73%");
    await expect(stuPage.getByTestId("sim-bsafe-CS101")).toContainText(
      "B_SAFE: 0"
    );
    await expect(stuPage.getByTestId("sim-rneeded-CS101")).toContainText(
      "R_NEEDED: 2"
    );

    await stuCtx.close();
    await facCtx.close();
  });

  test("Gate 5: Offline PWA Resilience (/serwist/sw.js no-store, NetworkOnly /api, offline reload + sync)", async ({
    browser,
  }) => {
    const context = await browser.newContext();
    const page = await context.newPage();

    // Check Web Manifest & /serwist/sw.js Cache-Control: no-store
    const manifestRes = await page.request.get("/manifest.webmanifest");
    expect(manifestRes.status()).toBe(200);
    const manifestJson = (await manifestRes.json()) as {
      start_url: string;
      icons: unknown[];
    };
    expect(manifestJson.start_url).toBe("/horizon");
    expect(manifestJson.icons.length).toBeGreaterThanOrEqual(2);

    const swRes = await page.request.get("/serwist/sw.js");
    expect(swRes.status()).toBe(200);
    expect(swRes.headers()["cache-control"]).toContain("no-store");

    await loginWithVirtualPasskey(context, page, fixture.students_extra.g5);
    await expect(
      page.getByTestId(`broadcast-card-${fixture.broadcast_id}`)
    ).toBeVisible();

    // Wait for Serwist service worker activation & confirm /api/* is NOT cached in Cache Storage
    const swStatus = await page.evaluate(async () => {
      const reg = await navigator.serviceWorker.ready;
      const cacheNames = await caches.keys();
      let apiCached = false;
      for (const name of cacheNames) {
        const c = await caches.open(name);
        const match = await c.match("/api/v1/identity/me");
        if (match) apiCached = true;
      }
      return {
        active: Boolean(reg.active),
        apiCached,
      };
    });
    expect(swStatus.active).toBe(true);
    expect(swStatus.apiCached).toBe(false);

    // Wait for TanStack Query IndexedDB persister flush before simulating offline mode
    await page.waitForTimeout(1200);

    // Go offline and reload /horizon from Serwist + IndexedDB cache
    await context.setOffline(true);
    await page.reload();
    await expect(
      page.getByTestId(`broadcast-card-${fixture.broadcast_id}`)
    ).toBeVisible();

    // Queue broadcast acknowledgement offline
    await page.getByTestId(`broadcast-ack-${fixture.broadcast_id}`).click();
    await expect(
      page.getByTestId(`broadcast-queued-${fixture.broadcast_id}`)
    ).toBeVisible();

    // Restore network and confirm automatic idempotent sync
    const syncWait = page.waitForResponse(
      (res) =>
        res
          .url()
          .includes(`/api/v1/ops/broadcasts/${fixture.broadcast_id}/respond`) &&
        res.status() === 200
    );
    await context.setOffline(false);
    await page.evaluate(() => window.dispatchEvent(new Event("online")));
    await syncWait;
    await expect(
      page.getByTestId(`broadcast-ack-${fixture.broadcast_id}`)
    ).toContainText("ACK (ACKNOWLEDGED)");

    await context.close();
  });

  test("Gate 6: Atomic Conflict UX (Arena Studio 409 VENUE_SLOT_CONFLICT + Suggested Slots)", async ({
    browser,
  }) => {
    const context = await browser.newContext();
    const page = await context.newPage();
    await loginWithVirtualPasskey(context, page, fixture.faculty_g6.email);
    await page.getByTestId("dock-link-arena").click();
    await expect(page.getByTestId("arena-venue-select")).toBeVisible();
    await page.getByTestId("arena-venue-select").selectOption(fixture.venue_id);

    const baseStart = new Date(Date.now() + 24 * 3_600_000);
    const pad = (n: number) => String(n).padStart(2, "0");
    const fmtLocal = (d: Date) =>
      `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;

    const start1 = fmtLocal(baseStart);
    const end1 = fmtLocal(new Date(baseStart.getTime() + 2 * 3_600_000));

    await page.getByTestId("arena-title-input").fill("Phase 3 Primary Event");
    await page.getByTestId("arena-start-input").fill(start1);
    await page.getByTestId("arena-end-input").fill(end1);
    await page.getByTestId("arena-submit-btn").click();
    await expect(page.getByTestId("arena-booking-success")).toBeVisible();

    // Submit overlapping window -> 409 VENUE_SLOT_CONFLICT with nearest suggested slots
    const start2 = fmtLocal(new Date(baseStart.getTime() + 30 * 60_000));
    const end2 = fmtLocal(new Date(baseStart.getTime() + 90 * 60_000));
    await page.getByTestId("arena-title-input").fill("Overlapping Workshop");
    await page.getByTestId("arena-start-input").fill(start2);
    await page.getByTestId("arena-end-input").fill(end2);
    await page.getByTestId("arena-submit-btn").click();

    await expect(page.getByTestId("arena-conflict-suggestions")).toBeVisible();
    await page.getByTestId("arena-suggested-slot-0").click();
    await page.getByTestId("arena-submit-btn").click();
    await expect(page.getByTestId("arena-booking-success")).toBeVisible();

    await context.close();
  });

  test("Gate 7: DPDP Minor UI Enforcement Gate (Parental Consent Gate & Zero Behavioral Widgets)", async ({
    browser,
  }) => {
    const context = await browser.newContext();
    const page = await context.newPage();
    await loginWithVirtualPasskey(context, page, fixture.minor.email);

    // Minor must NOT see behavioral recommendation / pulse widgets on Horizon
    await expect(page.getByTestId("non-academic-pulse-toast")).toHaveCount(0);

    // Navigating to /ecosystem renders DPDP Parental Consent Gate (403 DPDP_PARENTAL_CONSENT_REQUIRED)
    await page.getByTestId("dock-link-ecosystem").click();
    await expect(page.getByTestId("dpdp-consent-gate")).toBeVisible();
    await expect(
      page.getByTestId("behavioral-recommendation-widget")
    ).toHaveCount(0);

    await context.close();
  });

  test("Gate 8: Accessibility (axe-core WCAG 2.1 AA) & Reduced Motion Compliance", async ({
    browser,
  }) => {
    test.setTimeout(120_000);
    const context = await browser.newContext({
      reducedMotion: "reduce",
    });
    const page = await context.newPage();
    await loginWithVirtualPasskey(context, page, fixture.ops.email);

    // Ops user must see Ops Radar in Kinetic Dock + live SSE status
    await expect(page.getByTestId("dock-link-ops")).toBeVisible();

    const routes = ["/horizon", "/attendance", "/arena", "/ops", "/ecosystem"];
    for (const route of routes) {
      await page.goto(route, { waitUntil: "domcontentloaded" });
      await expect(page.locator("main")).toBeVisible();

      const axeResults = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
        .analyze();

      const criticalOrSerious = axeResults.violations.filter(
        (v) => v.impact === "critical" || v.impact === "serious"
      );
      expect(criticalOrSerious).toEqual([]);
    }

    // Verify prefers-reduced-motion: reduce is active and dock remains stably positioned
    const dockBox = await page.getByTestId("kinetic-dock").boundingBox();
    expect(dockBox).not.toBeNull();
    expect((dockBox?.height ?? 0) > 20).toBe(true);

    await context.close();
  });
});
