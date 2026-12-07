import type { Env } from "./env";

/**
 * Security response headers for the Dotační maják API Worker.
 *
 * The API Worker serves JSON responses only — no HTML, inline scripts,
 * or rendered content. The Content-Security-Policy is therefore maximally
 * restrictive (default-src 'none') while remaining sufficient for the API's
 * needs (JSON responses, CORS preflight, health probes).
 *
 * HSTS (Strict-Transport-Security) is only emitted when the environment
 * indicates an HTTPS-capable production deployment. Emitting HSTS on plain
 * HTTP would be harmful, so local/development remains without it.
 */
export function securityHeaders(env: Env): Record<string, string> {
  const headers: Record<string, string> = {
    // Prevent MIME-type sniffing on JSON/error responses.
    "X-Content-Type-Options": "nosniff",

    // Defense-in-depth against clickjacking (reinforces CSP frame-ancestors).
    "X-Frame-Options": "DENY",

    // The API never needs to know where the request came from.
    "Referrer-Policy": "no-referrer",

    // Disable browser features the API does not use.
    "Permissions-Policy":
      "accelerometer=(), camera=(), geolocation=(), gyroscope=(), microphone=(), payment=(), usb=()",

    // Strict CSP: the API serves JSON only. No scripts, styles, frames,
    // or form actions are ever needed from API responses.
    "Content-Security-Policy":
      "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",

    // Isolate the API origin from other cross-origin contexts.
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",

    // Disable legacy browser XSS auditor (relies on CSP instead).
    "X-XSS-Protection": "0",
  };

  // HSTS only over HTTPS. Local/dev is HTTP; production and staging are HTTPS.
  if (env.ENVIRONMENT !== "local") {
    headers["Strict-Transport-Security"] =
      "max-age=31536000; includeSubDomains; preload";
  }

  return headers;
}

/**
 * Apply the security headers to a Response, without clobbering headers
 * that the caller already set (e.g. cache-control, x-robots-tag).
 *
 * The caller's per-response headers always take precedence over the
 * security-header defaults.
 */
export function withSecurityHeaders(
  response: Response,
  env: Env,
): Response {
  const headers = new Headers(response.headers);
  const defaults = securityHeaders(env);

  for (const [key, value] of Object.entries(defaults)) {
    if (!headers.has(key)) {
      headers.set(key, value);
    }
  }

  return new Response(response.body, {
    status: response.status,
    statusText: response.statusText,
    headers,
  });
}

/**
 * Convenience: build a JSON response that already includes base security
 * headers. Per-response headers passed by the caller take precedence.
 */
export function secureJson(
  body: unknown,
  env: Env,
  init: ResponseInit = {},
): Response {
  const headers = new Headers(init.headers);
  headers.set("content-type", "application/json; charset=utf-8");
  if (!headers.has("cache-control")) {
    headers.set("cache-control", "no-store");
  }
  const defaults = securityHeaders(env);
  for (const [key, value] of Object.entries(defaults)) {
    if (!headers.has(key)) {
      headers.set(key, value);
    }
  }
  return new Response(JSON.stringify(body), {
    status: init.status ?? 200,
    statusText: init.statusText,
    headers,
  });
}
