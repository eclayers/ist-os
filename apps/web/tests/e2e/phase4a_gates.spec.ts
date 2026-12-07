import { execFileSync } from "node:child_process";
import path from "node:path";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";

interface Phase4AFixture {
  run_tag: string;
  pune_g3: { id: string; email: string };
  pune_g6: { id: string; email: string };
  pune_g7: { id: string; email: string };
  pune_g8: { id: string; email: string };
  pune_g8b: { id: string; email: string };
  blr_g3: { id: string; email: string };
  blr_g6: { id: string; email: string };
  blr_g7: { id: string; email: string };
  minor_unconsented: { id: string; email: string };
  minor_consented: { id: string; email: string };
}

const REPO_ROOT = path.resolve(process.cwd(), "..", "..");
const PYTHON_EXE = path.join(REPO_ROOT, ".venv", "Scripts", "python.exe");
const SEED_SCRIPT = path.join(
  process.cwd(),
  "tests",
  "e2e",
  "seed_phase4a_e2e.py"
);

let fixture: Phase4AFixture;

test.beforeAll(() => {
  const out = execFileSync(PYTHON_EXE, [SEED_SCRIPT], {
    cwd: REPO_ROOT,
    encoding: "utf-8",
  });
  const lines = out.trim().split(/\r?\n/);
  fixture = JSON.parse(lines[lines.length - 1] ?? "{}") as Phase4AFixture;
  expect(fixture.pune_g3.email).toContain("@ist.edu.in");
});

async function loginWithVirtualPasskey(
  context: BrowserContext,
  page: Page,
  email: string,
  campusId = "019b0000-0000-7000-8000-000000000001"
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
  await page.getByLabel(/Campus Tenant/i).selectOption(campusId);
  await page.getByLabel(/Institutional Email/i).fill(email);
  await page.getByTestId("oidc-bootstrap-btn").click();
  await expect(page.getByTestId("register-passkey-btn")).toBeVisible();

  await page.getByTestId("register-passkey-btn").click();
  await expect(page.getByTestId("login-passkey-btn")).toBeEnabled();

  await page.getByTestId("login-passkey-btn").click();
  await page.waitForURL("**/horizon", { timeout: 15_000 });
}

test.describe("Phase 4A Machine-Verifiable Ecosystem E2E Gates (Gates 3-8)", () => {
  test("Gate 3 & 4 UI: DPDP Minor Lock, Exam Focus Mute, Forge Sandbox & Cross-Campus LFB Feed", async ({
    browser,
  }) => {
    test.setTimeout(180_000);

    // 1. Unconsented minor is locked out of /ecosystem with 403 DPDP gate
    const minUnCtx = await browser.newContext();
    const minUnPage = await minUnCtx.newPage();
    await loginWithVirtualPasskey(
      minUnCtx,
      minUnPage,
      fixture.minor_unconsented.email
    );
    await minUnPage.getByTestId("dock-link-ecosystem").click();
    await expect(minUnPage.getByTestId("dpdp-consent-gate")).toBeVisible();
    await minUnCtx.close();

    // 2. Pune adult provisions repo, runs sandbox grade, publishes LFB + non-academic post
    const pneCtx = await browser.newContext();
    const pnePage = await pneCtx.newPage();
    await loginWithVirtualPasskey(pneCtx, pnePage, fixture.pune_g3.email);
    await pnePage.getByTestId("dock-link-ecosystem").click();

    await pnePage.getByTestId("ecosystem-tab-FORGE").click();
    const repoSlug = `e2e-repo-${fixture.run_tag}`;
    await pnePage.getByTestId("forge-repo-name-input").fill(repoSlug);
    await pnePage.getByTestId("forge-provision-btn").click();
    await expect(pnePage.getByText(new RegExp(repoSlug)).first()).toBeVisible({
      timeout: 15_000,
    });

    await pnePage.getByTestId("forge-run-sandbox-btn").click();
    await expect(pnePage.getByTestId("forge-sandbox-result")).toContainText(
      "PASSED",
      { timeout: 20_000 }
    );

    await pnePage.getByTestId("ecosystem-tab-PULSE").click();
    const lfbTitle = `E2E LFB Rust+WebRTC ${fixture.run_tag}`;
    await pnePage
      .getByTestId("pulse-post-type-select")
      .selectOption("LOOKING_FOR_BUILDERS");
    await pnePage.getByTestId("pulse-title-input").fill(lfbTitle);
    await pnePage
      .getByTestId("pulse-body-input")
      .fill("Need BLR/HYD co-builders for live CRDT workspace.");
    await pnePage.getByTestId("pulse-academic-safe-checkbox").check();
    await pnePage.getByTestId("pulse-submit-btn").click();
    await expect(
      pnePage.getByRole("heading", { name: lfbTitle })
    ).toBeVisible();

    const socialTitle = `Hostel Acoustic Jam ${fixture.run_tag}`;
    await pnePage
      .getByTestId("pulse-post-type-select")
      .selectOption("CAMPUS_CULTURE");
    await pnePage.getByTestId("pulse-title-input").fill(socialTitle);
    await pnePage
      .getByTestId("pulse-body-input")
      .fill("Unplugged acoustic session tonight.");
    await pnePage.getByTestId("pulse-academic-safe-checkbox").uncheck();
    await pnePage.getByTestId("pulse-submit-btn").click();
    await expect(
      pnePage.getByRole("heading", { name: socialTitle })
    ).toBeVisible();
    await pneCtx.close();

    // 3. Bengaluru builder sees Pune LFB post; Consented Minor stays chronological + Exam Focus mutes social
    const blrCtx = await browser.newContext();
    const blrPage = await blrCtx.newPage();
    await loginWithVirtualPasskey(
      blrCtx,
      blrPage,
      fixture.blr_g3.email,
      "019b0000-0000-7000-8000-000000000002"
    );
    await blrPage.getByTestId("dock-link-ecosystem").click();
    await blrPage.getByTestId("pulse-campus-filter-PNE-DYPU").click();
    await expect(
      blrPage.getByRole("heading", { name: lfbTitle })
    ).toBeVisible();
    await expect(
      blrPage.getByTestId("behavioral-recommendation-widget")
    ).toBeVisible();
    await blrCtx.close();

    const minConCtx = await browser.newContext();
    const minConPage = await minConCtx.newPage();
    await loginWithVirtualPasskey(
      minConCtx,
      minConPage,
      fixture.minor_consented.email
    );
    await minConPage.getByTestId("dock-link-ecosystem").click();
    await expect(
      minConPage.getByTestId("pulse-minor-chronological-banner")
    ).toBeVisible();
    await expect(
      minConPage.getByTestId("behavioral-recommendation-widget")
    ).toHaveCount(0);

    await minConPage.getByTestId("lens-btn-EXAM_FOCUS").click();
    await expect(
      minConPage.getByTestId("pulse-exam-muted-banner")
    ).toBeVisible();
    await expect(
      minConPage.getByRole("heading", { name: lfbTitle })
    ).toBeVisible();
    await expect(
      minConPage.getByRole("heading", { name: socialTitle })
    ).toHaveCount(0);
    await minConCtx.close();
  });

  test("Gate 5 & 6: LiveKit Mode Switch, Multi-Node Hocuspocus 4.9.0 CRDT & Snapshot Persistence Across Restart", async ({
    browser,
  }) => {
    test.setTimeout(150_000);

    // 1. Client A (Pune) creates room on Replica 1 (:1234)
    const ctxA = await browser.newContext();
    const pageA = await ctxA.newPage();
    await loginWithVirtualPasskey(ctxA, pageA, fixture.pune_g6.email);
    await pageA.getByTestId("dock-link-ecosystem").click();
    await pageA.getByTestId("ecosystem-tab-ROOMS").click();

    const createResPromise = pageA.waitForResponse(
      (res) =>
        res.url().endsWith("/api/v1/rooms") &&
        res.request().method() === "POST"
    );
    await pageA
      .getByTestId("rooms-title-input")
      .fill(`CRDT Gate 6 Room ${fixture.run_tag}`);
    await pageA.getByTestId("rooms-create-btn").click();
    const createRes = await createResPromise;
    expect(createRes.status()).toBe(200);
    const createdRoom = (await createRes.json()) as {
      room: { id: string };
    };
    const roomId = createdRoom.room.id;

    await expect(pageA.getByTestId("build-crdt-status")).toContainText(
      "synced",
      { timeout: 15_000 }
    );

    // 2. Client B (Bengaluru) joins SAME room on Replica 2 (:1236)
    const ctxB = await browser.newContext();
    const pageB = await ctxB.newPage();
    await loginWithVirtualPasskey(
      ctxB,
      pageB,
      fixture.blr_g6.email,
      "019b0000-0000-7000-8000-000000000002"
    );
    await pageB.goto(`/ecosystem?tab=ROOMS&roomId=${roomId}&replica=1`);
    await expect(pageB.getByTestId("build-crdt-status")).toContainText(
      "synced",
      { timeout: 15_000 }
    );

    // Simultaneous edits across Replica 1 & Replica 2 (Monaco CRDT text + Excalidraw canvas node)
    const codeLineA = `const istSync_${fixture.run_tag} = "replica-1-ok";`;
    await pageA.getByTestId("build-monaco-sync-input").fill(codeLineA);
    await pageA.getByTestId("build-monaco-append-btn").click();
    await pageB.getByTestId("build-excalidraw-add-node-btn").click();

    // Verify cross-replica convergence via Valkey Pub/Sub
    await expect(pageB.getByTestId("build-monaco-synced-text")).toContainText(
      codeLineA,
      { timeout: 10_000 }
    );
    await expect(pageA.getByTestId("build-excalidraw-count")).toContainText(
      "ELEMENTS: 1",
      { timeout: 10_000 }
    );

    // Test Gate 5 Room Mode Switch (BUILD -> KARAOKE_JAM -> BUILD)
    await pageA.getByTestId("room-mode-btn-KARAOKE_JAM").click();
    await expect(pageB.getByTestId("room-active-mode-badge")).toContainText(
      "KARAOKE_JAM",
      { timeout: 5_000 }
    );
    await pageA.getByTestId("room-mode-btn-BUILD").click();
    await expect(pageB.getByTestId("room-active-mode-badge")).toContainText(
      "BUILD",
      { timeout: 5_000 }
    );

    // Disconnect all clients (flushes Yjs snapshot to PostgreSQL live_rooms.yjs_snapshots)
    await ctxA.close();
    await ctxB.close();

    // Restart BOTH Hocuspocus containers and wait for health
    execFileSync(
      "docker",
      [
        "compose",
        "-f",
        "infra/docker/docker-compose.dev.yml",
        "restart",
        "yjs-sync",
        "yjs-sync-2",
      ],
      { cwd: REPO_ROOT }
    );

    for (let attempt = 0; attempt < 25; attempt += 1) {
      try {
        const r1 = await fetch("http://127.0.0.1:1235/health");
        const r2 = await fetch("http://127.0.0.1:1237/health");
        if (r1.ok && r2.ok) break;
      } catch {
        // retry
      }
      await new Promise((r) => setTimeout(r, 500));
    }

    // 3. Client C reloads room after Hocuspocus restart -> 100% hydrated from live_rooms.yjs_snapshots
    const ctxC = await browser.newContext();
    const pageC = await ctxC.newPage();
    await loginWithVirtualPasskey(ctxC, pageC, fixture.pune_g8.email);
    await pageC.goto(`/ecosystem?tab=ROOMS&roomId=${roomId}&replica=0`);
    await expect(pageC.getByTestId("build-crdt-status")).toContainText(
      "synced",
      { timeout: 15_000 }
    );
    await expect(pageC.getByTestId("build-monaco-synced-text")).toContainText(
      codeLineA
    );
    await expect(pageC.getByTestId("build-excalidraw-count")).toContainText(
      "ELEMENTS: 1"
    );
    await ctxC.close();
  });

  test("Gate 7 & 8: Karaoke Master-Clock <50ms Drift (120ms RTT) & Media Degraded Fallback", async ({
    browser,
  }) => {
    test.setTimeout(120_000);

    // 1. Host creates KARAOKE_JAM room and starts Valkey Master Clock
    const ctxFast = await browser.newContext();
    const pageFast = await ctxFast.newPage();
    await loginWithVirtualPasskey(ctxFast, pageFast, fixture.pune_g7.email);
    await pageFast.getByTestId("dock-link-ecosystem").click();
    await pageFast.getByTestId("ecosystem-tab-ROOMS").click();

    const createResPromise = pageFast.waitForResponse(
      (res) =>
        res.url().endsWith("/api/v1/rooms") &&
        res.request().method() === "POST"
    );
    await pageFast
      .getByTestId("rooms-title-input")
      .fill(`Clock & Fallback ${fixture.run_tag}`);
    await pageFast.getByTestId("rooms-create-btn").click();
    const createRes = await createResPromise;
    const roomId = ((await createRes.json()) as { room: { id: string } }).room
      .id;

    await pageFast.getByTestId("room-mode-btn-KARAOKE_JAM").click();
    await expect(pageFast.getByTestId("karaoke-start-clock-btn")).toBeVisible();
    await pageFast.getByTestId("karaoke-start-clock-btn").click();
    await expect(pageFast.getByTestId("karaoke-stage-badge")).toContainText(
      "STAGE_PERFORMER"
    );

    // 2. Second client with 120ms synthetic RTT latency joins as Audience
    const ctxSlow = await browser.newContext();
    const pageSlow = await ctxSlow.newPage();
    await loginWithVirtualPasskey(
      ctxSlow,
      pageSlow,
      fixture.blr_g7.email,
      "019b0000-0000-7000-8000-000000000002"
    );

    await pageSlow.route("**/api/v1/rooms/*/clock", async (route) => {
      await new Promise((r) => setTimeout(r, 60));
      const response = await route.fetch();
      const body = await response.text();
      await new Promise((r) => setTimeout(r, 60));
      await route.fulfill({ response, body });
    });

    await pageSlow.goto(`/ecosystem?tab=ROOMS&roomId=${roomId}&replica=1`);
    await expect(pageSlow.getByTestId("karaoke-stage-badge")).toContainText(
      "AUDIENCE (canPublish=false)",
      { timeout: 15_000 }
    );
    await expect(pageSlow.getByTestId("karaoke-resync-btn")).toBeVisible();
    await expect(pageSlow.getByTestId("karaoke-clock-skew-ms")).not.toHaveAttribute(
      "data-sync-count",
      "0"
    );
    await expect(pageFast.getByTestId("karaoke-clock-skew-ms")).not.toHaveAttribute(
      "data-sync-count",
      "0"
    );

    const beforeFastSync = Number.parseInt(
      (await pageFast
        .getByTestId("karaoke-clock-skew-ms")
        .getAttribute("data-sync-count")) ?? "0",
      10
    );
    const beforeSlowSync = Number.parseInt(
      (await pageSlow
        .getByTestId("karaoke-clock-skew-ms")
        .getAttribute("data-sync-count")) ?? "0",
      10
    );

    await Promise.all([
      pageFast.getByTestId("karaoke-resync-btn").click(),
      pageSlow.getByTestId("karaoke-resync-btn").click(),
    ]);
    await expect(pageFast.getByTestId("karaoke-clock-skew-ms")).toHaveAttribute(
      "data-sync-count",
      String(beforeFastSync + 1),
      { timeout: 10_000 }
    );
    await expect(pageSlow.getByTestId("karaoke-clock-skew-ms")).toHaveAttribute(
      "data-sync-count",
      String(beforeSlowSync + 1),
      { timeout: 10_000 }
    );

    const [pFastStr, pSlowStr, skewFastStr, skewSlowStr] = await Promise.all([
      pageFast.getByTestId("karaoke-playhead-ms").innerText(),
      pageSlow.getByTestId("karaoke-playhead-ms").innerText(),
      pageFast.getByTestId("karaoke-clock-skew-ms").innerText(),
      pageSlow.getByTestId("karaoke-clock-skew-ms").innerText(),
    ]);
    const pFast = Number.parseInt(pFastStr.replace(/[^0-9]/g, ""), 10);
    const pSlow = Number.parseInt(pSlowStr.replace(/[^0-9]/g, ""), 10);
    const offsetFast = Number.parseInt(
      (skewFastStr.split("/")[1] ?? "0").replace(/[^0-9-]/g, ""),
      10
    );
    const offsetSlow = Number.parseInt(
      (skewSlowStr.split("/")[1] ?? "0").replace(/[^0-9-]/g, ""),
      10
    );
    expect(Math.abs(offsetFast - offsetSlow)).toBeLessThan(50);
    expect(Math.abs(pFast - pSlow)).toBeLessThan(120);
    await ctxSlow.close();
    await ctxFast.close();

    // 3. Gate 8: Block LiveKit WebRTC signaling/media -> non-blocking banner + Yjs CRDT stays 100% functional
    const ctxBlocked = await browser.newContext();
    const pageBlocked = await ctxBlocked.newPage();
    await pageBlocked.routeWebSocket(/7880/, (ws) => {
      ws.close();
    });
    await loginWithVirtualPasskey(ctxBlocked, pageBlocked, fixture.pune_g8b.email);
    await pageBlocked.getByTestId("dock-link-ecosystem").click();
    await pageBlocked.getByTestId("ecosystem-tab-ROOMS").click();
    await pageBlocked
      .getByTestId("rooms-title-input")
      .fill(`Degraded Fallback ${fixture.run_tag}`);
    await pageBlocked.getByTestId("rooms-create-btn").click();

    await expect(pageBlocked.getByTestId("media-degraded-banner")).toBeVisible({
      timeout: 15_000,
    });
    await expect(pageBlocked.getByTestId("build-crdt-status")).toContainText(
      "synced",
      { timeout: 15_000 }
    );
    await pageBlocked
      .getByTestId("build-monaco-sync-input")
      .fill("const crdtWorksWithoutWebRTC = true;");
    await pageBlocked.getByTestId("build-monaco-append-btn").click();
    await expect(
      pageBlocked.getByTestId("build-monaco-synced-text")
    ).toContainText("crdtWorksWithoutWebRTC");
    await ctxBlocked.close();
  });
});
