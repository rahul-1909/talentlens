import { defineConfig } from "@playwright/test";

// End-to-end: a real API (fresh database) and a production build of the web app, driven by
// a real browser. Locally, PW_CHANNEL=msedge or chrome reuses an installed browser.
const PY = process.env.TL_PYTHON ?? "python";

export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["github"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: "http://localhost:3100",
    channel: process.env.PW_CHANNEL || undefined,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: [
    {
      command: `"${PY}" scripts/e2e_server.py --port 8100`,
      cwd: "../backend",
      url: "http://127.0.0.1:8100/healthz",
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: "npx next start --port 3100",
      env: { TL_API_URL: "http://127.0.0.1:8100" },
      url: "http://localhost:3100/login",
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
