import path from "node:path";
import { defineConfig } from "@playwright/test";

const ROOT = __dirname;
const PYTHON = process.platform === "win32" ? ".venv\\Scripts\\python.exe" : ".venv/bin/python";
const CHROMIUM = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;

export default defineConfig({
  testDir: path.join(ROOT, "tests", "e2e"),
  outputDir: path.join(ROOT, "test-results"),
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 20_000 },
  reporter: [["list"]],
  use: {
    baseURL: "http://127.0.0.1:3200",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    viewport: { width: 1440, height: 1000 },
    launchOptions: CHROMIUM ? { executablePath: CHROMIUM } : {},
  },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
  webServer: [
    {
      command: `${PYTHON} scripts/e2e_server.py`,
      url: "http://127.0.0.1:8901/api/health",
      timeout: 120_000,
      reuseExistingServer: false,
      env: {
        PYTHONUTF8: "1",
        SCRIPTGUARD_FONT_DIR: path.join(ROOT, "fixtures", "fonts"),
      },
    },
    {
      command: "npm run start -w @scriptguard/web",
      url: "http://127.0.0.1:3200",
      timeout: 120_000,
      reuseExistingServer: false,
      env: { SCRIPTGUARD_API_URL: "http://127.0.0.1:8901" },
    },
  ],
});
