import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import path from "node:path";
import { chromium } from "@playwright/test";

const require = createRequire(import.meta.url);
const lighthouse = require("lighthouse").default ?? require("lighthouse");

const REPO_ROOT = path.resolve(process.cwd(), "..", "..");
const PYTHON_EXE = path.join(REPO_ROOT, ".venv", "Scripts", "python.exe");
const SEED_SCRIPT = path.join(process.cwd(), "tests", "e2e", "seed_e2e.py");

async function runSingleAudit(url, options) {
  const result = await lighthouse(url, {
    port: 9222,
    output: "json",
    logLevel: "error",
    onlyCategories: ["performance", "accessibility"],
    ...options,
  });

  const categories = result?.lhr?.categories ?? {};
  const audits = result?.lhr?.audits ?? {};
  const perf = Math.round((categories.performance?.score ?? 0) * 100);
  const a11y = Math.round((categories.accessibility?.score ?? 0) * 100);
  const fcp = audits["first-contentful-paint"]?.displayValue ?? "?";
  const lcp = audits["largest-contentful-paint"]?.displayValue ?? "?";
  const tbt = audits["total-blocking-time"]?.displayValue ?? "?";
  const cls = audits["cumulative-layout-shift"]?.displayValue ?? "?";

  console.log(
    `LIGHTHOUSE ${url} => performance=${perf}, accessibility=${a11y} (FCP=${fcp}, LCP=${lcp}, TBT=${tbt}, CLS=${cls})`
  );

  if (perf < 90 || a11y < 90) {
    throw new Error(
      `Lighthouse threshold failed for ${url}: performance=${perf}, accessibility=${a11y}`
    );
  }
}

async function runLighthouseAudit() {
  const chromePath = chromium.executablePath();
  const userDataDir = mkdtempSync(path.join(tmpdir(), "ist-lh-"));
  const context = await chromium.launchPersistentContext(userDataDir, {
    executablePath: chromePath,
    headless: true,
    args: ["--remote-debugging-port=9222", "--no-sandbox"],
  });

  try {
    // 1. Audit public Passkey Login route
    await runSingleAudit("http://localhost:3000/login", {});

    // 2. Establish a real WebAuthn Virtual Passkey session in this Chrome profile
    // so Lighthouse audits the authenticated /horizon spatial canvas rather than a 401 redirect.
    const seedOut = execFileSync(PYTHON_EXE, [SEED_SCRIPT], {
      cwd: REPO_ROOT,
      encoding: "utf-8",
    });
    const seedLines = seedOut.trim().split(/\r?\n/);
    const fixture = JSON.parse(seedLines[seedLines.length - 1] ?? "{}");

    const page = context.pages()[0] ?? (await context.newPage());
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

    await page.goto("http://localhost:3000/login");
    await page.getByLabel(/Institutional Email/i).fill(fixture.student.email);
    await page.getByTestId("oidc-bootstrap-btn").click();
    await page.getByTestId("register-passkey-btn").waitFor({ state: "visible" });
    await page.getByTestId("register-passkey-btn").click();
    await page
      .locator('[data-testid="login-passkey-btn"]:not([disabled])')
      .waitFor({ state: "visible" });
    await page.getByTestId("login-passkey-btn").click();
    await page.waitForURL("**/horizon", { timeout: 15_000 });
    await page.goto("about:blank");

    // 3. Audit authenticated /horizon spatial room without clearing session storage/cookies
    await runSingleAudit("http://localhost:3000/horizon", {
      disableStorageReset: true,
    });
  } finally {
    await context.close();
    try {
      rmSync(userDataDir, { recursive: true, force: true });
    } catch {
      // Windows may briefly hold Chrome temp profile lock after exit
    }
  }
}

runLighthouseAudit().catch((err) => {
  console.error(err);
  process.exit(1);
});
