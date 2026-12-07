/**
 * Client-side sync bridge: local applicant profile → server.
 *
 * Bridges LocalApplicantProfileStore (#296) to the server CRUD API (#543)
 * after the user has authenticated and received an owner capability token.
 *
 * Design principles (mirrors projectWatch.ts):
 *  - UNKNOWN != FAIL: fetch errors are categorized, not generic crashes.
 *  - Bearer token auth, same pattern as projectWatch/share/watchAccess.
 *  - Injectable fetcher for testability (no real network in unit tests).
 *  - No PII in error messages or logs.
 *  - Zero additional dependencies.
 */

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

/** Response from GET /applicant-profile — mirrors server ApplicantProfileResponse. */
export interface SyncedProfile {
  id: string;
  applicantType: string;
  ico: string | null;
  organisationName: string | null;
  legalFormCode: string | null;
  municipalityCode: string | null;
  municipalityName: string | null;
  regionCode: string | null;
  municipalityPopulation: number | null;
  municipalityPopulationAsOf: string | null;
  vatStatus: string | null;
  organisationSize: string | null;
  publicPrivateStatus: string | null;
  nonprofitStatus: string | null;
  czNaceCodes: readonly string[];
  lastResolvedAt: string | null;
  createdAt: string;
  updatedAt: string;
}

/** Server response envelope shapes (what the API actually returns). */
export interface ProfileEnvelope {
  profile: SyncedProfile | null;
}

export interface LastResolvedEnvelope {
  lastResolvedAt: string | null;
}

/** Possible outcomes of a sync attempt. */
export type SyncResult =
  | { status: "synced"; serverUpdatedAt: string }
  | { status: "no_local_profile"; reason: "local_store_empty" }
  | { status: "server_unavailable"; reason: "network" | "server_error" | "unauthorized" }
  | { status: "conflict"; reason: "server_fresher" | "schema_mismatch" };

/** Outcome of a staleness check (read-only, uses /last-resolved). */
export type StalenessCheckResult =
  | { stale: false; lastResolvedAt: string }
  | { stale: true; lastResolvedAt: null }
  | { error: "network" | "server_error" | "unauthorized" };

// ---------------------------------------------------------------------------
// Validation (mirrors server-side validation, client-side pre-check)
// ---------------------------------------------------------------------------

/** Minimal client-side validation before sending to server.
 *  Catches obviously bad payloads early so the server doesn't need
 *  to reject them with 400 — but the server validation is the authority. */
export function validateProfileForSync(
  profile: unknown,
): profile is Record<string, unknown> & { applicantType: string } {
  if (!profile || typeof profile !== "object" || Array.isArray(profile)) {
    return false;
  }
  const p = profile as Record<string, unknown>;
  if (typeof p.applicantType !== "string") return false;
  // applicantType must be a known enum value — mirrors server APPLICANT_TYPE_RE
  if (!/^[A-Z][A-Z0-9_]*$/.test(p.applicantType)) return false;
  return true;
}

// ---------------------------------------------------------------------------
// Sync API
// ---------------------------------------------------------------------------

const TOKEN_RE = /^[A-Za-z0-9_-]{40,128}$/;

export function assertOwnerToken(token: string): void {
  if (!TOKEN_RE.test(token)) {
    throw new Error("OWNER_CAPABILITY_INVALID");
  }
}

export interface SyncOptions {
  /** Base URL for the API (e.g. "https://api.dotacni-majak.cz" or "http://localhost:8787"). */
  baseUrl: string;
  /** Injectable fetch implementation. Defaults to global fetch. */
  fetcher?: typeof fetch;
  /** Optional field to track the local profile's last sync attempt
   *  (for UI indicators / optimistic update bookkeeping). */
  onSyncStart?: () => void;
  onSyncSuccess?: (serverUpdatedAt: string) => void;
  onSyncFailure?: (error: string) => void;
}

/** Push the local profile to the server.
 *
 *  Flow:
 *   1. Read local profile (caller-provided — this module does NOT touch the store).
 *   2. Validate shape client-side (early reject).
 *   3. PUT /applicant-profile with Bearer token.
 *   4. On success: return { status: "synced", serverUpdatedAt }.
 *   5. On failure: categorize and return error result (never throw).
 *
 *  UNKNOWN != FAIL: the local profile not existing is reported as
 *  `no_local_profile`, not an exception. Server errors are categorized
 *  (network / server_error / unauthorized) so the UI can show specific recovery.
 */
export async function syncProfileToServer(
  localProfile: unknown,
  ownerToken: string,
  options: SyncOptions,
): Promise<SyncResult> {
  assertOwnerToken(ownerToken);

  // 1. Check if there's anything to sync.
  if (!validateProfileForSync(localProfile)) {
    return { status: "no_local_profile", reason: "local_store_empty" };
  }

  const fetcher = options.fetcher ?? fetch;
  const baseUrl = options.baseUrl.trim();
  if (!baseUrl) {
    // No API configured — treat as no-op rather than crash.
    return { status: "server_unavailable", reason: "network" };
  }

  options.onSyncStart?.();

  const url = apiUrl("/applicant-profile", baseUrl);
  let response: Response;
  try {
    response = await fetcher(url, {
      method: "PUT",
      headers: {
        accept: "application/json",
        "content-type": "application/json",
        authorization: `Bearer ${ownerToken}`,
      },
      body: JSON.stringify(localProfile),
      credentials: "omit",
      cache: "no-store",
      referrerPolicy: "no-referrer",
    });
  } catch (err) {
    options.onSyncFailure?.("network_error");
    return { status: "server_unavailable", reason: "network" };
  }

  // 200 = upsert succeeded.
  if (response.status === 200) {
    let payload: unknown;
    try {
      payload = await response.json();
    } catch {
      options.onSyncFailure?.("invalid_response");
      return { status: "server_unavailable", reason: "server_error" };
    }
    const envelope = payload as ProfileEnvelope;
    if (!envelope || typeof envelope.profile !== "object" || Array.isArray(envelope.profile)) {
      options.onSyncFailure?.("invalid_response");
      return { status: "server_unavailable", reason: "server_error" };
    }
    const profile = envelope.profile as SyncedProfile;
    if (!profile || typeof profile.updatedAt !== "string") {
      options.onSyncFailure?.("invalid_response");
      return { status: "server_unavailable", reason: "server_error" };
    }
    options.onSyncSuccess?.(profile.updatedAt);
    return { status: "synced", serverUpdatedAt: profile.updatedAt };
  }

  // 404 with OWNER_CAPABILITY_INVALID → bad/missing token.
  if (response.status === 404) {
    let payload: unknown;
    try {
      payload = await response.json();
    } catch {
      return { status: "server_unavailable", reason: "unauthorized" };
    }
    const body = payload as Record<string, unknown>;
    if (body.error === "OWNER_CAPABILITY_INVALID") {
      options.onSyncFailure?.("unauthorized");
      return { status: "server_unavailable", reason: "unauthorized" };
    }
    // 404 with profile:null means no profile yet — upsert should have created it.
    // Treat as server error.
    options.onSyncFailure?.("server_error");
    return { status: "server_unavailable", reason: "server_error" };
  }

  // 400 = validation error (client should fix, not retry blindly).
  if (response.status === 400) {
    let payload: unknown;
    try {
      payload = await response.json();
    } catch {
      return { status: "server_unavailable", reason: "server_error" };
    }
    const body = payload as Record<string, unknown>;
    // Don't leak server error details; just report the category.
    options.onSyncFailure?.(`validation:${body.error ?? "unknown"}`);
    return { status: "server_unavailable", reason: "server_error" };
  }

  // 413 / other 4xx → client payload issue.
  if (response.status === 413 || (response.status >= 400 && response.status < 500)) {
    options.onSyncFailure?.("payload_too_large");
    return { status: "server_unavailable", reason: "server_error" };
  }

  // 5xx → server is unhealthy; don't retry without backoff.
  if (response.status >= 500) {
    options.onSyncFailure?.("server_unavailable");
    return { status: "server_unavailable", reason: "server_error" };
  }

  // Fallback: unexpected status.
  options.onSyncFailure?.("unexpected_response");
  return { status: "server_unavailable", reason: "server_error" };
}

/** Read-only staleness check via GET /applicant-profile/last-resolved.
 *
 *  Returns whether the server-side profile is stale (null lastResolvedAt)
 *  — meaning no official-source facts have been resolved yet, so an
 *  ARES/ČSÚ refresh is due (future slice).
 *
 *  UNKNOWN != FAIL: network/server errors are reported, not thrown.
 */
export async function checkProfileStaleness(
  ownerToken: string,
  options: SyncOptions,
): Promise<StalenessCheckResult> {
  assertOwnerToken(ownerToken);

  const fetcher = options.fetcher ?? fetch;
  const baseUrl = options.baseUrl.trim();
  if (!baseUrl) {
    return { error: "network" };
  }

  const url = apiUrl("/applicant-profile/last-resolved", baseUrl);
  let response: Response;
  try {
    response = await fetcher(url, {
      method: "GET",
      headers: {
        accept: "application/json",
        authorization: `Bearer ${ownerToken}`,
      },
      credentials: "omit",
      cache: "no-store",
      referrerPolicy: "no-referrer",
    });
  } catch {
    return { error: "network" };
  }

  if (response.status !== 200) {
    if (response.status === 404) {
      let payload: unknown;
      try {
        payload = await response.json();
      } catch {
        return { error: "unauthorized" };
      }
      const body = payload as Record<string, unknown>;
      if (body.error === "OWNER_CAPABILITY_INVALID") {
        return { error: "unauthorized" };
      }
    }
    return { error: "server_error" };
  }

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    return { error: "server_error" };
  }

  const envelope = payload as LastResolvedEnvelope;
  if (!envelope || typeof envelope.lastResolvedAt !== "string" && envelope.lastResolvedAt !== null) {
    return { error: "server_error" };
  }

  if (envelope.lastResolvedAt === null) {
    return { stale: true, lastResolvedAt: null };
  }
  return { stale: false, lastResolvedAt: envelope.lastResolvedAt };
}

/** Build a URL for an API path, mirroring sharedProject.ts apiUrl.
 *  Kept local to this module to avoid importing from the shared project module
 *  (different concern — project sharing vs. profile sync). */
function apiUrl(path: string, base: string): string {
  if (!path.startsWith("/")) {
    throw new Error("API path must be absolute");
  }
  const trimmed = base.trim();
  if (!trimmed) return path;

  const root = new URL(trimmed.endsWith("/") ? trimmed : trimmed + "/");
  const local = root.hostname === "localhost" || root.hostname === "127.0.0.1";
  if (root.protocol !== "https:" && !(local && root.protocol === "http:")) {
    throw new Error("API base URL must use HTTPS outside local development");
  }
  return new URL(path.slice(1), root).toString();
}
