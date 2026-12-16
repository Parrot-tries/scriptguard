/**
 * Capture the documentation screenshots from the live product.
 *
 * Requires the API and the production web build to be built already
 * (`pip install -e ".[dev]"`, `npm run build`). The script starts both
 * processes against a disposable data directory, performs real uploads
 * from fixtures/, and saves PNGs into docs/screenshots/.
 *
 * Usage:
 *   node scripts/capture_screenshots.mjs
 *   PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=... node scripts/capture_screenshots.mjs
 */
import { spawn, spawnSync } from "node:child_process";
import { mkdir, rm } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const OUT_DIR = path.join(ROOT, "docs", "screenshots");
const DATA_DIR = path.join(ROOT, ".screenshot-data");
const FIXTURES = path.join(ROOT, "fixtures");
const PYTHON = process.platform === "win32" ? ".venv\\Scripts\\python.exe" : ".venv/bin/python";
const API_URL = "http://127.0.0.1:8901";
const WEB_URL = "http://127.0.0.1:3200";

const children = [];

function launch(command, args, options) {
  const child = spawn(command, args, { cwd: ROOT, stdio: "pipe", ...options });
  child.stdout.on("data", (chunk) => process.stdout.write(`[child] ${chunk}`));
  child.stderr.on("data", (chunk) => process.stderr.write(`[child] ${chunk}`));
  children.push(child);
  return child;
}

async function waitFor(url, timeoutMs = 120_000) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    try {
      const response = await fetch(url);
      if (response.ok) return;
    } catch {
      // not up yet
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error(`Timed out waiting for ${url}`);
}

async function choose(page, label, relativePath) {
  await page
    .locator("label", { hasText: label })
    .locator('input[type="file"]')
    .setInputFiles(path.join(FIXTURES, relativePath));
}

async function runAnalysis(page, primary, renderedPdf) {
  await page.goto(`${WEB_URL}/upload`);
  await choose(page, "Primary document", primary);
  if (renderedPdf) await choose(page, "Exported PDF", renderedPdf);
  await page.getByRole("button", { name: "Start inspection" }).click();
  await page.waitForURL(/\/analyses\/an_/, { timeout: 30_000 });
}

async function main() {
  await mkdir(OUT_DIR, { recursive: true });
  await rm(DATA_DIR, { recursive: true, force: true });

  launch(PYTHON, ["scripts/e2e_server.py"], {
    env: {
      ...process.env,
      PYTHONUTF8: "1",
      SCRIPTGUARD_E2E_DATA_DIR: DATA_DIR,
      SCRIPTGUARD_FONT_DIR: path.join(FIXTURES, "fonts"),
      SCRIPTGUARD_MAX_UPLOAD_MB: "20",
    },
  });
  launch("npm", ["run", "start", "-w", "@scriptguard/web"], {
    env: { ...process.env, SCRIPTGUARD_API_URL: API_URL },
    shell: process.platform === "win32",
  });

  await waitFor(`${API_URL}/api/health`);
  await waitFor(WEB_URL);

  const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
  const browser = await chromium.launch(executablePath ? { executablePath } : {});
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 });
  console.log("servers ready, browser open");

  await page.goto(WEB_URL);
  await page.getByRole("heading", { level: 1 }).waitFor();
  await page.waitForTimeout(400);
  await page.screenshot({ path: path.join(OUT_DIR, "landing.png") });
  console.log("landing captured");

  await runAnalysis(page, "text/nepali_clean.txt", "pdf/clean_noto.pdf");
  await page.getByText("All required checks ran").first().waitFor({ timeout: 45_000 });
  await page.waitForTimeout(400);
  await page.screenshot({ path: path.join(OUT_DIR, "report-clean.png") });
  console.log("clean report captured");

  await runAnalysis(page, "text/nepali_clean.txt", "pdf/nepali_altered.pdf");
  await page.getByText("extracted-text-mismatch").first().waitFor({ timeout: 45_000 });
  await page.waitForTimeout(400);
  await page.screenshot({ path: path.join(OUT_DIR, "report-altered.png") });
  console.log("altered report captured");

  await browser.close();
  console.log(`Screenshots written to ${OUT_DIR}`);
}

main()
  .catch((error) => {
    console.error(error);
    process.exitCode = 1;
  })
  .finally(async () => {
    for (const child of children.reverse()) {
      if (process.platform === "win32" && child.pid) {
        spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], { stdio: "ignore" });
      } else {
        child.kill("SIGTERM");
      }
    }
    await rm(DATA_DIR, { recursive: true, force: true });
    process.exit(process.exitCode ?? 0);
  });
