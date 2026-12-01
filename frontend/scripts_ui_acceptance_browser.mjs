/**
 * ShelfWise UI acceptance — Playwright browser journeys + screenshots.
 * Base: http://127.0.0.1:3010  API via Next rewrite → :8000
 */
import { chromium } from "playwright";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import crypto from "crypto";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "artifacts/ui-acceptance");
const BASE = process.env.UI_BASE_URL || "http://127.0.0.1:3010";
const API = process.env.UI_API_URL || "http://127.0.0.1:8000";

const TABS = [
  ["dashboard", "overview"],
  ["upload", "data-sources"],
  ["catalog", "product-catalog"],
  ["audit", "catalog-audit"],
  ["seo", "seo-intelligence"],
  ["optimize", "ai-optimization"],
  ["review", "review"],
  ["publishing", "publishing"],
  ["knowledge", "product-knowledge"],
  ["policies", "brand-policies"],
  ["monitoring", "monitoring"],
  ["impact", "impact-analytics"],
  ["shopify", "integrations"],
  ["settings", "settings"],
  ["competitors", "competitor-intelligence"],
  ["visual", "visual-intelligence"],
  ["revenue", "revenue-intelligence"],
  ["opportunities", "opportunity-intelligence"],
  ["jobs", "job-center"],
  ["reports", "export-reports"],
];

function ensureDirs() {
  for (const d of ["baseline", "after", "responsive", "oauth"]) {
    fs.mkdirSync(path.join(OUT, d), { recursive: true });
  }
}

async function apiRegister() {
  const email = `ui-accept-${crypto.randomBytes(4).toString("hex")}@example.com`;
  const res = await fetch(`${API}/v1/auth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      email,
      password: "Password123!",
      full_name: "UI Acceptance",
      org_name: "UI Acceptance Org",
    }),
  });
  const body = await res.json();
  if (!res.ok) throw new Error(`register ${res.status} ${JSON.stringify(body)}`);
  const seed = await fetch(`${API}/v1/products/seed-blueprint-fixtures`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${body.access_token}`,
      "Content-Type": "application/json",
    },
    body: "{}",
  });
  const seedBody = await seed.json();
  return {
    email,
    password: "Password123!",
    token: body.access_token,
    orgId: body.org_id,
    seeded: seed.status,
    productIds: seedBody.product_ids || [],
  };
}

async function shot(page, dir, name) {
  const file = path.join(OUT, dir, `${name}.png`);
  await page.screenshot({ path: file, fullPage: true });
  return file;
}

async function openTab(page, tabId) {
  const btn = page.locator(`aside button, nav button`).filter({ hasText: new RegExp(".") }).first();
  // Prefer exact sidebar button by data or text from known labels
  const byRole = page.getByRole("button", { name: new RegExp(tabLabel(tabId), "i") });
  if ((await byRole.count()) > 0) {
    await byRole.first().click({ timeout: 5000 });
  } else {
    await page.evaluate((id) => {
      const buttons = [...document.querySelectorAll("button")];
      const match = buttons.find((b) => b.textContent && b.onclick);
      // Fallback: dispatch custom via React props not available — click by id map text
      const map = {
        dashboard: "Overview",
        upload: "Data Sources",
        catalog: "Product Catalog",
        audit: "Catalog Audit",
        seo: "SEO Intelligence",
        optimize: "AI Optimization",
        review: "Review",
        publishing: "Publishing",
        knowledge: "Product Knowledge",
        policies: "Brand Policies",
        monitoring: "Monitoring",
        impact: "Impact Analytics",
        shopify: "Integrations",
        settings: "Settings",
        competitors: "Competitor Intelligence",
        visual: "Visual Intelligence",
        revenue: "Revenue Intelligence",
        opportunities: "Opportunity Intelligence",
        jobs: "Job Center",
        reports: "Export & Reports",
      };
      const label = map[id];
      const el = buttons.find((b) => (b.textContent || "").includes(label));
      if (el) el.click();
    }, tabId);
  }
  await page.waitForTimeout(700);
}

function tabLabel(id) {
  const map = Object.fromEntries(
    TABS.map(([tid, slug]) => {
      const labels = {
        dashboard: "Overview",
        upload: "Data Sources",
        catalog: "Product Catalog",
        audit: "Catalog Audit",
        seo: "SEO Intelligence",
        optimize: "AI Optimization",
        review: "Review",
        publishing: "Publishing",
        knowledge: "Product Knowledge",
        policies: "Brand Policies",
        monitoring: "Monitoring",
        impact: "Impact Analytics",
        shopify: "Integrations",
        settings: "Settings",
        competitors: "Competitor Intelligence",
        visual: "Visual Intelligence",
        revenue: "Revenue Intelligence",
        opportunities: "Opportunity Intelligence",
        jobs: "Job Center",
        reports: "Export & Reports",
      };
      return [tid, labels[tid]];
    })
  );
  return map[id] || id;
}

async function loginViaUi(page, email, password) {
  // Open auth modal
  const loginBtn = page.getByRole("button", { name: /login|sign in/i }).first();
  if (await loginBtn.count()) {
    await loginBtn.click();
  } else {
    // Maybe already showing auth
  }
  await page.waitForTimeout(400);
  // Switch to register then fill — or login
  const registerTab = page.getByRole("button", { name: /^register$/i });
  if (await registerTab.count()) {
    // Prefer login path with pre-registered account
    const loginTab = page.getByRole("button", { name: /^login$/i });
    if (await loginTab.count()) await loginTab.click();
  }
  await page.locator('input[type="email"], input[name="email"]').first().fill(email);
  await page.locator('input[type="password"], input[name="password"]').first().fill(password);
  await page.getByRole("button", { name: /sign in|log in|login|continue/i }).last().click();
  await page.waitForTimeout(1500);
}

async function injectSession(page, token, meta) {
  await page.addInitScript(
    ({ token, meta }) => {
      localStorage.setItem("shelfwise_access_token", token);
      localStorage.setItem("shelfwise_auth_meta", JSON.stringify(meta));
    },
    {
      token,
      meta: {
        email: meta.email,
        org_id: meta.orgId,
        org_name: "UI Acceptance Org",
        role: "owner",
      },
    }
  );
}

async function main() {
  ensureDirs();
  const findings = [];
  const consoleErrors = [];
  const failedRequests = [];
  const workspaceResults = [];

  const account = await apiRegister();
  findings.push({
    level: "info",
    msg: `Registered ${account.email}; seed=${account.seeded}; products=${account.productIds.length}`,
  });

  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 1,
  });
  const page = await context.newPage();
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => consoleErrors.push(String(err)));
  page.on("response", (res) => {
    if (res.status() >= 400 && res.url().includes("/api/")) {
      failedRequests.push({ url: res.url(), status: res.status() });
    }
  });

  // --- Login screen (cleared storage) ---
  await page.goto(BASE, { waitUntil: "networkidle" });
  await shot(page, "baseline", "00-login-or-landing");
  // Capture empty/unauth if modal available
  const loginHeader = page.getByRole("button", { name: /login/i });
  if (await loginHeader.count()) {
    await loginHeader.first().click();
    await page.waitForTimeout(400);
    await shot(page, "baseline", "01-login-modal");
    // Close if possible
    const close = page.getByRole("button", { name: /close|cancel|×/i });
    if (await close.count()) await close.first().click().catch(() => {});
  }

  // Authenticated session via localStorage
  await context.close();
  const authed = await browser.newContext({
    viewport: { width: 1440, height: 900 },
  });
  const ap = await authed.newPage();
  const aErrors = [];
  const aFailed = [];
  ap.on("console", (m) => m.type() === "error" && aErrors.push(m.text()));
  ap.on("pageerror", (e) => aErrors.push(String(e)));
  ap.on("response", (r) => {
    if (r.status() >= 400 && r.url().includes("/api/")) aFailed.push({ url: r.url(), status: r.status() });
  });
  await injectSession(ap, account.token, account);
  await ap.goto(BASE, { waitUntil: "networkidle" });
  await ap.waitForTimeout(1000);
  await shot(ap, "baseline", "02-overview-authenticated");

  // Sidebar scroll / all workspaces
  for (const [tabId, slug] of TABS) {
    try {
      const label = tabLabel(tabId);
      const btn = ap.getByRole("button", { name: new RegExp(label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "i") });
      if ((await btn.count()) === 0) {
        findings.push({ level: "P0", msg: `Nav missing: ${label}` });
        workspaceResults.push({ tab: label, opened: false, error: "nav_missing" });
        continue;
      }
      // Scroll into view in sidebar
      await btn.first().scrollIntoViewIfNeeded();
      await btn.first().click();
      await ap.waitForTimeout(900);
      const bodyText = await ap.locator("main, [role='main'], .flex-1").first().innerText().catch(() => "");
      const blank = !bodyText || bodyText.trim().length < 20;
      if (blank) findings.push({ level: "P1", msg: `Possibly blank workspace: ${label}` });
      await shot(ap, "baseline", `ws-${slug}`);
      workspaceResults.push({
        tab: label,
        opened: true,
        blank,
        textSample: bodyText.slice(0, 160).replace(/\s+/g, " "),
      });
    } catch (e) {
      findings.push({ level: "P0", msg: `Workspace open failed ${tabId}: ${e}` });
      workspaceResults.push({ tab: tabId, opened: false, error: String(e) });
    }
  }

  // Product detail if catalog has rows
  await ap.getByRole("button", { name: /Product Catalog/i }).first().click();
  await ap.waitForTimeout(800);
  const row = ap.locator("table tbody tr, [data-testid='product-row']").first();
  if (await row.count()) {
    await row.click();
    await ap.waitForTimeout(800);
    await shot(ap, "baseline", "product-details");
  } else {
    findings.push({ level: "P1", msg: "No product rows visible after seed" });
  }

  // Claude connector on settings/integrations
  await ap.getByRole("button", { name: /Settings/i }).first().click();
  await ap.waitForTimeout(600);
  await shot(ap, "baseline", "claude-connector-panel");
  const claudeHeading = ap.getByText(/Claude MCP connector/i);
  if ((await claudeHeading.count()) === 0) {
    await ap.getByRole("button", { name: /Integrations/i }).first().click();
    await ap.waitForTimeout(600);
    await shot(ap, "baseline", "claude-connector-panel");
  }

  // Responsive views
  for (const [w, h, name] of [
    [1280, 800, "laptop-1280"],
    [768, 1024, "tablet-768"],
    [390, 844, "mobile-390"],
  ]) {
    await ap.setViewportSize({ width: w, height: h });
    await ap.getByRole("button", { name: /Overview/i }).first().click().catch(async () => {
      // mobile menu
      const menu = ap.getByRole("button", { name: /menu|open navigation/i });
      if (await menu.count()) await menu.first().click();
    });
    await ap.waitForTimeout(500);
    // Check horizontal overflow
    const overflow = await ap.evaluate(() => {
      const el = document.documentElement;
      return el.scrollWidth > el.clientWidth + 2;
    });
    if (overflow) findings.push({ level: "P1", msg: `Horizontal overflow at ${w}x${h}` });
    await shot(ap, "responsive", `${name}-overview`);
    // Catalog on mobile
    const menuBtn = ap.getByRole("button", { name: /menu|open/i });
    if (w <= 768 && (await menuBtn.count())) {
      await menuBtn.first().click().catch(() => {});
      await ap.waitForTimeout(300);
    }
    await ap.getByRole("button", { name: /Product Catalog/i }).first().click().catch(() => {});
    await ap.waitForTimeout(500);
    await shot(ap, "responsive", `${name}-catalog`);
  }

  await authed.close();

  // OAuth consent page (API-hosted)
  const dcr = await fetch(`${API}/oauth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      client_name: "UI Acceptance Claude",
      redirect_uris: ["http://127.0.0.1/callback"],
      token_endpoint_auth_method: "none",
    }),
  }).then((r) => r.json());
  const verifier = "ui-accept-verifier-abcdefghijklmnopqrstuvwxyz0123";
  const challenge = crypto.createHash("sha256").update(verifier).digest("base64url");
  const oauthUrl = new URL(`${API}/oauth/authorize`);
  oauthUrl.searchParams.set("response_type", "code");
  oauthUrl.searchParams.set("client_id", dcr.client_id);
  oauthUrl.searchParams.set("redirect_uri", "http://127.0.0.1/callback");
  oauthUrl.searchParams.set("scope", "shelfwise:catalog.read shelfwise:intelligence.read");
  oauthUrl.searchParams.set("state", "ui");
  oauthUrl.searchParams.set("code_challenge", challenge);
  oauthUrl.searchParams.set("code_challenge_method", "S256");
  oauthUrl.searchParams.set("resource", `${API}/mcp`);

  const oauthCtx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const op = await oauthCtx.newPage();
  await op.goto(oauthUrl.toString(), { waitUntil: "networkidle" });
  await shot(op, "oauth", "consent-screen");
  const consentText = await op.locator("body").innerText();
  if (!/approve|deny|shelfwise|access/i.test(consentText)) {
    findings.push({ level: "P1", msg: "OAuth consent screen missing approve/deny or branding cues" });
  }
  // Check for raw unescaped HTML injection vectors in query reflection
  if (consentText.includes("<script>") || (await op.locator("script[src*='evil']").count())) {
    findings.push({ level: "P0", msg: "Possible script injection on consent page" });
  }
  await oauthCtx.close();
  await browser.close();

  const report = {
    base: BASE,
    account: { email: account.email, orgId: account.orgId, products: account.productIds.length },
    workspaceResults,
    findings,
    consoleErrors: [...new Set([...consoleErrors, ...aErrors])].slice(0, 40),
    failedRequests: [...failedRequests, ...aFailed].slice(0, 40),
    screenshots: fs.readdirSync(path.join(OUT, "baseline")).length,
  };
  fs.writeFileSync(path.join(OUT, "browser-run.json"), JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report, null, 2));
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
