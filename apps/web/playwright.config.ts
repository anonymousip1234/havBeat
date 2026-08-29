import { defineConfig, devices } from "@playwright/test";

const baseURL = process.env.E2E_BASE_URL ?? "http://localhost:3000";

/**
 * E2E runs against a **real** stack: this app plus the FastAPI backend it talks to.
 *
 * Nothing about the API is stubbed — the register/login/create-goal journey writes real rows.
 * The one place we do intercept is the AI briefing route, in the degradation spec, because
 * forcing the assistant to fail closed on demand is not something a client can ask for.
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  // HTML report only in CI (.github/workflows/e2e-ci.yml uploads
  // playwright-report/ as an artifact on failure) — the list reporter alone
  // leaves nothing to actually open when a run fails away from a terminal.
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : [["list"]],
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: process.env.E2E_NO_SERVER
    ? undefined
    : {
        command: "npm run dev",
        url: baseURL,
        reuseExistingServer: true,
        timeout: 120_000,
      },
});
