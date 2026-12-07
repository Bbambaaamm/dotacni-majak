import { defineConfig, devices } from "@playwright/test";

/**
 * M17 · Cross-browser/device test matrix (issue #483)
 *
 * Dated: 2026-09-30
 * Reproducible: node_modules/.bin/playwright test --config playwright.crossbrowser.config.ts
 *
 * Matrix derived from issue #483 scope: Chrome/Edge/Firefox/Safari, Android/iOS/PWA.
 * Chromium is the baseline (used by CI). Firefox and WebKit add coverage.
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
  webServer: {
    command:
      "npm run web:build && npm --workspace @dotacni-majak/web exec vite -- preview --host 127.0.0.1 --port 4173",
    url: "http://127.0.0.1:4173",
    reuseExistingServer: false,
    timeout: 120_000,
  },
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
