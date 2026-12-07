import { describe, expect, it } from "vitest";

import type { Env } from "../src/env";
import {
  securityHeaders,
  withSecurityHeaders,
} from "../src/securityHeaders";
import { handleSecureRequest } from "../src/index";

/**
 * Re-declare the test env factory from index.test.ts to avoid import
 * coupling. Keeps tests self-contained and independent of test ordering.
 */
function testEnv(environment: Env["ENVIRONMENT"] = "local"): Env {
  return {
    ENVIRONMENT: environment,
    DB: {
      prepare(_query: string) {
        const statement = {
          bind(..._values: unknown[]) {
            return statement;
          },
          async first<T = unknown>() {
            return null as T | null;
          },
          async all<T = unknown>() {
            return { success: true, results: [] as T[] };
          },
          async run<T = unknown>() {
            return { success: true, meta: { changes: 1 }, results: [] as T[] };
          },
        };
        return statement;
      },
      async batch(_statements: unknown[]) {
        return [];
      },
    },
    RAW: { async head() { return null; } },
    SEARCH: { async describe() { return {}; } },
  };
}

describe("securityHeaders()", () => {
  it("includes all mandatory browser security headers", () => {
    const headers = securityHeaders(testEnv("local"));

    expect(headers["X-Content-Type-Options"]).toBe("nosniff");
    expect(headers["X-Frame-Options"]).toBe("DENY");
    expect(headers["Referrer-Policy"]).toBe("no-referrer");
    expect(headers["X-XSS-Protection"]).toBe("0");
    expect(headers["Permissions-Policy"]).toBeTruthy();
    expect(headers["Content-Security-Policy"]).toBeTruthy();
    expect(headers["Cross-Origin-Opener-Policy"]).toBe("same-origin");
    expect(headers["Cross-Origin-Resource-Policy"]).toBe("same-origin");
  });

  it("CSP uses default-src 'none' for JSON-only API, blocking script execution", () => {
    const headers = securityHeaders(testEnv("local"));

    const csp = headers["Content-Security-Policy"];
    expect(csp).toContain("default-src 'none'");
    expect(csp).toContain("frame-ancestors 'none'");
    expect(csp).toContain("base-uri 'none'");
    expect(csp).toContain("form-action 'none'");
    // Must NOT allow any inline scripts or eval
    expect(csp).not.toContain("'unsafe-inline'");
    expect(csp).not.toContain("'unsafe-eval'");
  });

  it("Permissions-Policy disables risky browser features", () => {
    const headers = securityHeaders(testEnv("local"));

    const pm = headers["Permissions-Policy"];
    expect(pm).toContain("camera=()");
    expect(pm).toContain("microphone=()");
    expect(pm).toContain("geolocation=()");
    expect(pm).toContain("payment=()");
  });

  it("emits HSTS only for non-local (HTTPS) environments", () => {
    const localHeaders = securityHeaders(testEnv("local"));
    expect(localHeaders["Strict-Transport-Security"]).toBeUndefined();

    const prodHeaders = securityHeaders(testEnv("production"));
    expect(prodHeaders["Strict-Transport-Security"]).toBe(
      "max-age=31536000; includeSubDomains; preload",
    );

    const stagingHeaders = securityHeaders(testEnv("staging"));
    expect(stagingHeaders["Strict-Transport-Security"]).toBeTruthy();
  });
});

describe("withSecurityHeaders()", () => {
  it("applies all security headers to a raw response", async () => {
    const original = new Response("{}", {
      headers: { "content-type": "application/json; charset=utf-8" },
    });
    const response = withSecurityHeaders(original, testEnv("production"));

    expect(response.headers.get("X-Content-Type-Options")).toBe("nosniff");
    expect(response.headers.get("X-Frame-Options")).toBe("DENY");
    expect(response.headers.get("Referrer-Policy")).toBe("no-referrer");
    expect(response.headers.get("Content-Security-Policy")).toBeTruthy();
    expect(response.headers.get("Strict-Transport-Security")).toBeTruthy();
    expect(response.headers.get("Permissions-Policy")).toBeTruthy();
  });

  it("does not clobber existing per-response headers", async () => {
    const original = new Response("{}", {
      headers: {
        "cache-control": "private, no-store",
        "x-robots-tag": "noindex, nofollow",
      },
    });
    const response = withSecurityHeaders(original, testEnv("local"));

    // Security defaults are present
    expect(response.headers.get("X-Content-Type-Options")).toBe("nosniff");
    // Per-response headers are preserved
    expect(response.headers.get("cache-control")).toBe("private, no-store");
    expect(response.headers.get("x-robots-tag")).toBe("noindex, nofollow");
    // referrer-policy from security headers fills the gap
    expect(response.headers.get("referrer-policy")).toBe("no-referrer");
  });

  it("preserves response status and body", async () => {
    const original = new Response(JSON.stringify({ error: "FAIL" }), {
      status: 500,
    });
    const response = withSecurityHeaders(original, testEnv("local"));

    expect(response.status).toBe(500);
    expect(await response.text()).toBe(JSON.stringify({ error: "FAIL" }));
  });

  it("does not set HSTS in local mode", async () => {
    const original = new Response("{}", {});
    const response = withSecurityHeaders(original, testEnv("local"));

    expect(response.headers.get("Strict-Transport-Security")).toBeNull();
  });

  it("sets HSTS in production mode", async () => {
    const original = new Response("{}", {});
    const response = withSecurityHeaders(original, testEnv("production"));

    expect(response.headers.get("Strict-Transport-Security")).toBe(
      "max-age=31536000; includeSubDomains; preload",
    );
  });
});

describe("handleSecureRequest — security headers on API responses", () => {
  it.each([
    ["/health", "GET"],
    ["/ready", "GET"],
    ["/search?intent=test", "GET"],
    ["/grants/grant%3Ansa%3A16-2026", "GET"],
    ["/share/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "GET"],
    ["/nonexistent", "GET"],
  ])("applies security headers to $0 (method $1)", async (path: string, method: string) => {
    const response = await handleSecureRequest(
      new Request(`https://example.test${path}`, { method }),
      testEnv("production"),
    );

    expect(response.headers.get("X-Content-Type-Options")).toBe("nosniff");
    expect(response.headers.get("X-Frame-Options")).toBe("DENY");
    expect(response.headers.get("Referrer-Policy")).toBe("no-referrer");
    expect(response.headers.get("Permissions-Policy")).toBeTruthy();
    expect(response.headers.get("Content-Security-Policy")).toContain(
      "default-src 'none'",
    );
    expect(response.headers.get("Strict-Transport-Security")).toBe(
      "max-age=31536000; includeSubDomains; preload",
    );
  });

  it("does not set HSTS for local environment", async () => {
    const response = await handleSecureRequest(
      new Request("https://example.test/health"),
      testEnv("local"),
    );

    expect(response.headers.get("Strict-Transport-Security")).toBeNull();
    // Other security headers are still present
    expect(response.headers.get("X-Content-Type-Options")).toBe("nosniff");
  });

  it("preserves cache-control and x-robots-tag for share responses", async () => {
    const token = "A".repeat(43);
    const response = await handleSecureRequest(
      new Request(`https://example.test/share/${token}`),
      testEnv("production"),
    );

    expect(response.headers.get("cache-control")).toBe("private, no-store");
    expect(response.headers.get("x-robots-tag")).toBe("noindex, nofollow");
    expect(response.headers.get("X-Content-Type-Options")).toBe("nosniff");
  });

  it("applies security headers to error responses (500)", async () => {
    const response = await handleSecureRequest(
      new Request("https://example.test/projects", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ invalid: true }),
      }),
      testEnv("production"),
    );

    expect(response.headers.get("X-Content-Type-Options")).toBe("nosniff");
    expect(response.headers.get("X-Frame-Options")).toBe("DENY");
    expect(response.headers.get("Content-Security-Policy")).toContain(
      "frame-ancestors 'none'",
    );
  });

  it("allows HEAD requests and still returns security headers", async () => {
    const response = await handleSecureRequest(
      new Request("https://example.test/health", { method: "HEAD" }),
      testEnv("production"),
    );

    expect(response.status).toBe(200);
    expect(response.headers.get("X-Content-Type-Options")).toBe("nosniff");
  });

  it("applies security headers even when an exception is thrown", async () => {
    // A request with method PATCH to /health triggers METHOD_NOT_ALLOWED
    const response = await handleSecureRequest(
      new Request("https://example.test/health", { method: "PATCH" }),
      testEnv("production"),
    );

    expect(response.status).toBe(405);
    expect(response.headers.get("X-Content-Type-Options")).toBe("nosniff");
    expect(response.headers.get("X-Frame-Options")).toBe("DENY");
    expect(response.headers.get("Content-Security-Policy")).toBeTruthy();
  });
});
