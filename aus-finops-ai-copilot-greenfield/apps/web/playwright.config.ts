import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "../../tests/e2e/web/browser",
  timeout: 15_000,
  expect: { timeout: 5_000 },
  fullyParallel: true,
  reporter: [["list"], ["junit", { outputFile: process.env.PLAYWRIGHT_JUNIT_OUTPUT || "artifacts/private/web-browser-junit.xml" }]],
  use: {
    baseURL: "http://127.0.0.1:3001",
    // Keep bundled Chromium as the default; CI or a developer may explicitly opt into
    // an installed Chromium-compatible channel without changing the test suite.
    channel: process.env.PLAYWRIGHT_CHANNEL || undefined,
    trace: "retain-on-failure",
    video: "off",
  },
  projects: [
    { name: "desktop-chromium", use: { ...devices["Desktop Chrome"] } },
    { name: "mobile-chromium", use: { ...devices["Pixel 5"] } },
  ],
  webServer: {
    command: "pnpm exec next dev --hostname 127.0.0.1 --port 3001",
    url: "http://127.0.0.1:3001/cases",
    reuseExistingServer: true,
    timeout: 60_000,
  },
});
