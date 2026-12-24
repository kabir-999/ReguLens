import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests run against a fully running stack (frontend + API + worker + Postgres/AGE + Qdrant).
 * Start it first (see DEPLOYMENT.md), then either
 *   local dev:      E2E_BASE_URL=http://localhost:3000 E2E_OUTBOX_DIR=../backend/storage/outbox npx playwright test
 *   docker compose: E2E_BASE_URL=https://localhost E2E_MAILPIT_URL=http://127.0.0.1:8025 E2E_IGNORE_HTTPS_ERRORS=1 npx playwright test
 * Verification emails are read from the file outbox (EMAIL_BACKEND=file) or Mailpit. Never point this at production.
 */
export default defineConfig({
  testDir: "./tests/e2e",
  timeout: 300_000,
  expect: { timeout: 30_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL || "http://localhost:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    // Only for the local self-signed certificate created by scripts/dev-cert.sh.
    ignoreHTTPSErrors: process.env.E2E_IGNORE_HTTPS_ERRORS === "1",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
