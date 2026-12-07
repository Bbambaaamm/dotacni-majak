import { defineConfig, devices } from "@playwright/test";

/**
 * M17 · Cross-browser/device test matrix (issue #483)
 *
 * Dated: 2026-09-30
 * Reproducible: node_modules/.bin/playwright test --config playwright.crossbrowser-fullstack.config.ts
 *
 * Matrix derived from issue #483 scope: Chrome/Edge/Firefox/Safari, Android/iOS.
 * Chromium is the baseline (used by CI). Firefox and WebKit add coverage.
 * Starts both API (with D1 local DB) and web dev servers for full-stack e2e.
 *
 * Environment note: Firefox and WebKit browsers were installed but fail to launch
 * in this environment due to missing system libraries (no sudo access to install
 * libgtk-3, libnss3, libasound2, etc.). This is a CI environment finding —
 * see support matrix report for details.
 */
export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  retries: 0,
  timeout: 30_000,
  use: {
    baseURL: "http://127.0.0.1:4173",
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command:
        "node scripts/e2e_prepare.mjs && npm --workspace @dotacni-majak/api run dev:e2e",
      url: "http://127.0.0.1:8787/ready",
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: "npm --workspace @dotacni-majak/web run dev:e2e",
      url: "http://127.0.0.1:4173",
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
  projects: [
    // --- Desktop browsers ---
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
    { name: "firefox", use: { ...devices["Desktop Firefox"] } },
    { name: "webkit", use: { ...devices["Desktop Safari"] } },
    // --- Mobile devices ---
    { name: "mobile-chrome", use: { ...devices["Pixel 5"] } },
    { name: "mobile-safari", use: { ...devices["iPhone 12"] } },
  ],
});
