import { describe, expect, it, vi } from "vitest";

import {
  assertOwnerToken,
  checkProfileStaleness,
  syncProfileToServer,
  type SyncResult,
  type StalenessCheckResult,
  validateProfileForSync,
} from "./applicantProfileSync";

// ---------------------------------------------------------------------------
// Fixtures
// ---------------------------------------------------------------------------

const OWNER_TOKEN = "A".repeat(43);
const BASE_URL = "https://api.test.example";

const VALID_LOCAL_PROFILE = {
  schemaVersion: "1.0.0",
  id: "prof_abc123",
  applicantType: "BUSINESS",
  applicantTypeId: null,
  ico: "12345678",
  organisationName: "Test Organizace",
  legalFormCode: "706",
  municipalityCode: "123456",
  municipalityName: "Testov",
  regionCode: "CZ032",
  municipalityPopulation: 3200,
  municipalityPopulationAsOf: "2026-01-01",
  vatStatus: "NON_PAYER",
  organisationSize: "SMALL",
  publicPrivateStatus: "PRIVATE",
  nonprofitStatus: "NONPROFIT",
  czNaceCodes: ["93.12", "94.99"],
  fieldSources: {
    ico: {
      sourceKind: "ARES",
      sourceReference: "https://ares.gov.cz/ekonomicke-subjekty/12345678",
      observedAt: "2026-09-25T12:00:00Z",
      verifiedAt: "2026-09-25T12:00:00Z",
      verificationStatus: "VERIFIED",
      evidenceId: null,
    },
  },
  createdAt: "2026-09-25T10:00:00Z",
  updatedAt: "2026-09-25T12:00:00Z",
};

function makeJsonResponse(
  status: number,
  body: unknown,
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function makeEmptyResponse(status: number): Response {
  return new Response(null, { status });
}

// ---------------------------------------------------------------------------
// Validation
// ---------------------------------------------------------------------------

describe("validateProfileForSync", () => {
  it("accepts a valid profile with known applicantType", () => {
    expect(validateProfileForSync(VALID_LOCAL_PROFILE)).toBe(true);
  });

  it("accepts UNKNOWN applicantType", () => {
    expect(
      validateProfileForSync({
        applicantType: "UNKNOWN",
        id: "x",
        createdAt: "2026-01-01T00:00:00Z",
        updatedAt: "2026-01-01T00:00:00Z",
      }),
    ).toBe(true);
  });

  it("rejects null", () => {
    expect(validateProfileForSync(null)).toBe(false);
  });

  it("rejects undefined", () => {
    expect(validateProfileForSync(undefined)).toBe(false);
  });

  it("rejects an array", () => {
    expect(validateProfileForSync([1, 2, 3])).toBe(false);
  });

  it("rejects an object missing applicantType", () => {
    expect(
      validateProfileForSync({
        id: "x",
      }),
    ).toBe(false);
  });

  it("rejects a profile with non-string applicantType", () => {
    expect(
      validateProfileForSync({
        applicantType: 123,
        id: "x",
      }),
    ).toBe(false);
  });

  it("rejects a profile with malformed applicantType", () => {
    expect(
      validateProfileForSync({
        applicantType: "business!", // lowercase + special char
        id: "x",
      }),
    ).toBe(false);
  });
});

// ---------------------------------------------------------------------------
// Token assertion
// ---------------------------------------------------------------------------

describe("assertOwnerToken", () => {
  it("accepts a valid 43-char token", () => {
    expect(() => assertOwnerToken(OWNER_TOKEN)).not.toThrow();
  });

  it("accepts a 40-char token", () => {
    expect(() => assertOwnerToken("a".repeat(40))).not.toThrow();
  });

  it("rejects a too-short token", () => {
    expect(() => assertOwnerToken("abc")).toThrow("OWNER_CAPABILITY_INVALID");
  });

  it("rejects an empty token", () => {
    expect(() => assertOwnerToken("")).toThrow("OWNER_CAPABILITY_INVALID");
  });
});

// ---------------------------------------------------------------------------
// syncProfileToServer — success path
// ---------------------------------------------------------------------------

describe("syncProfileToServer — success", () => {
  it("PUTs the profile and returns synced with serverUpdatedAt", async () => {
    const calls: Array<{ url: string; method: string; bearer: string | null }> = [];
    const fetcher = vi
      .fn<typeof fetch>()
      .mockImplementation(async (url, init) => {
        const request = new Request(url as string, init as RequestInit);
        calls.push({
          url: request.url,
          method: request.method,
          bearer: request.headers.get("authorization"),
        });
        return makeJsonResponse(200, {
          profile: {
            ...VALID_LOCAL_PROFILE,
            updatedAt: "2026-09-25T13:00:00Z",
            lastResolvedAt: "2026-09-25T12:00:00Z",
          },
        });
      });

    const result = await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({
      status: "synced",
      serverUpdatedAt: "2026-09-25T13:00:00Z",
    });
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe("https://api.test.example/applicant-profile");
    expect(calls[0].method).toBe("PUT");
    expect(calls[0].bearer).toBe(`Bearer ${OWNER_TOKEN}`);
  });

  it("serializes the profile body as JSON", async () => {
    const captured: string[] = [];
    const captureFetcher = vi
      .fn<typeof fetch>()
      .mockImplementation(async (url, init) => {
        const request = new Request(url as string, init as RequestInit);
        if (init?.body) {
          captured.push(init.body as string);
        }
        return makeJsonResponse(200, { profile: { ...VALID_LOCAL_PROFILE } });
      });

    await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher: captureFetcher },
    );

    expect(captured).toHaveLength(1);
    const body = JSON.parse(captured[0]);
    expect(body.applicantType).toBe("BUSINESS");
    expect(body.ico).toBe("12345678");
  });
});

// ---------------------------------------------------------------------------
// syncProfileToServer — no local profile
// ---------------------------------------------------------------------------

describe("syncProfileToServer — no local profile", () => {
  it("returns no_local_profile when profile is null", async () => {
    const fetcher = vi.fn<typeof fetch>();
    const result = await syncProfileToServer(
      null,
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );
    expect(result).toEqual({
      status: "no_local_profile",
      reason: "local_store_empty",
    });
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("returns no_local_profile when profile is undefined-like object", async () => {
    const fetcher = vi.fn<typeof fetch>();
    const result = await syncProfileToServer(
      {},
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );
    expect(result.status).toBe("no_local_profile");
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("returns no_local_profile when profile is an array", async () => {
    const fetcher = vi.fn<typeof fetch>();
    const result = await syncProfileToServer(
      [],
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );
    expect(result.status).toBe("no_local_profile");
    expect(fetcher).not.toHaveBeenCalled();
  });
});

// ---------------------------------------------------------------------------
// syncProfileToServer — network error
// ---------------------------------------------------------------------------

describe("syncProfileToServer — network error", () => {
  it("returns server_unavailable:network when fetch throws", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockRejectedValueOnce(new TypeError("fetch failed"));

    const result = await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({
      status: "server_unavailable",
      reason: "network",
    });
  });

  it("returns server_unavailable:network when baseUrl is empty", async () => {
    const result = await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      { baseUrl: "" },
    );
    expect(result).toEqual({
      status: "server_unavailable",
      reason: "network",
    });
  });

  it("returns server_unavailable:network when baseUrl is whitespace only", async () => {
    const result = await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      { baseUrl: "   " },
    );
    expect(result).toEqual({
      status: "server_unavailable",
      reason: "network",
    });
  });
});

// ---------------------------------------------------------------------------
// syncProfileToServer — HTTP error responses
// ---------------------------------------------------------------------------

describe("syncProfileToServer — HTTP errors", () => {
  it("returns server_unavailable:unauthorized on 404 OWNER_CAPABILITY_INVALID", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        makeJsonResponse(404, { error: "OWNER_CAPABILITY_INVALID" }),
      );

    const result = await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({
      status: "server_unavailable",
      reason: "unauthorized",
    });
  });

  it("returns server_unavailable:server_error on 400 INVALID_APPLICANT_TYPE", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        makeJsonResponse(400, { error: "INVALID_APPLICANT_TYPE" }),
      );

    const result = await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({
      status: "server_unavailable",
      reason: "server_error",
    });
  });

  it("returns server_unavailable:server_error on 413 REQUEST_TOO_LARGE", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(makeEmptyResponse(413));

    const result = await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({
      status: "server_unavailable",
      reason: "server_error",
    });
  });

  it("returns server_unavailable:server_error on 503 PROFILE_UNAVAILABLE", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        makeJsonResponse(503, { error: "PROFILE_UNAVAILABLE" }),
      );

    const result = await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({
      status: "server_unavailable",
      reason: "server_error",
    });
  });

  it("returns server_unavailable:server_error on 500 INTERNAL_ERROR", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(makeEmptyResponse(500));

    const result = await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({
      status: "server_unavailable",
      reason: "server_error",
    });
  });

  it("returns server_unavailable:server_error on non-JSON 200 response", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response("not json", {
          status: 200,
          headers: { "content-type": "text/plain" },
        }),
      );

    const result = await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({
      status: "server_unavailable",
      reason: "server_error",
    });
  });

  it("returns server_unavailable:server_error when 200 envelope has no profile object", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(makeJsonResponse(200, { notProfile: true }));

    const result = await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({
      status: "server_unavailable",
      reason: "server_error",
    });
  });
});

// ---------------------------------------------------------------------------
// syncProfileToServer — callbacks
// ---------------------------------------------------------------------------

describe("syncProfileToServer — lifecycle callbacks", () => {
  it("calls onSyncStart before the request, onSyncSuccess on 200, onSyncFailure on error", async () => {
    const startCalls: string[] = [];
    const successCalls: string[] = [];
    const failureCalls: string[] = [];

    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        makeJsonResponse(200, {
          profile: { ...VALID_LOCAL_PROFILE, updatedAt: "2026-09-25T14:00:00Z" },
        }),
      );

    await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      {
        baseUrl: BASE_URL,
        fetcher,
        onSyncStart: () => startCalls.push("start"),
        onSyncSuccess: (at) => successCalls.push(at),
        onSyncFailure: (err) => failureCalls.push(err),
      },
    );

    expect(startCalls).toEqual(["start"]);
    expect(successCalls).toEqual(["2026-09-25T14:00:00Z"]);
    expect(failureCalls).toHaveLength(0);
  });

  it("calls onSyncFailure with categorized error on 404", async () => {
    const failureCalls: string[] = [];
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        makeJsonResponse(404, { error: "OWNER_CAPABILITY_INVALID" }),
      );

    await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      {
        baseUrl: BASE_URL,
        fetcher,
        onSyncFailure: (err) => failureCalls.push(err),
      },
    );

    expect(failureCalls).toContain("unauthorized");
  });

  it("calls onSyncFailure on network error", async () => {
    const failureCalls: string[] = [];
    const fetcher = vi
      .fn<typeof fetch>()
      .mockRejectedValueOnce(new TypeError("fetch failed"));

    await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      {
        baseUrl: BASE_URL,
        fetcher,
        onSyncFailure: (err) => failureCalls.push(err),
      },
    );

    expect(failureCalls).toContain("network_error");
  });
});

// ---------------------------------------------------------------------------
// checkProfileStaleness
// ---------------------------------------------------------------------------

describe("checkProfileStaleness", () => {
  it("returns stale:false with lastResolvedAt when server has resolved data", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        makeJsonResponse(200, { lastResolvedAt: "2026-09-25T12:00:00Z" }),
      );

    const result = await checkProfileStaleness(
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({
      stale: false,
      lastResolvedAt: "2026-09-25T12:00:00Z",
    });
  });

  it("returns stale:true with null when server has no resolved data", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        makeJsonResponse(200, { lastResolvedAt: null }),
      );

    const result = await checkProfileStaleness(
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({ stale: true, lastResolvedAt: null });
  });

  it("returns error:network when fetch throws", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockRejectedValueOnce(new TypeError("fetch failed"));

    const result = await checkProfileStaleness(
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({ error: "network" });
  });

  it("returns error:unauthorized on 404 OWNER_CAPABILITY_INVALID", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        makeJsonResponse(404, { error: "OWNER_CAPABILITY_INVALID" }),
      );

    const result = await checkProfileStaleness(
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({ error: "unauthorized" });
  });

  it("returns error:server_error on 503", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        makeJsonResponse(503, { error: "PROFILE_UNAVAILABLE" }),
      );

    const result = await checkProfileStaleness(
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({ error: "server_error" });
  });

  it("returns error:server_error on non-JSON 200", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response("not json", {
          status: 200,
          headers: { "content-type": "text/plain" },
        }),
      );

    const result = await checkProfileStaleness(
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({ error: "server_error" });
  });

  it("returns error:server_error when 200 envelope is malformed", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(makeJsonResponse(200, { notLastResolvedAt: true }));

    const result = await checkProfileStaleness(
      OWNER_TOKEN,
      { baseUrl: BASE_URL, fetcher },
    );

    expect(result).toEqual({ error: "server_error" });
  });

  it("returns error:network when baseUrl is empty", async () => {
    const result = await checkProfileStaleness(
      OWNER_TOKEN,
      { baseUrl: "" },
    );
    expect(result).toEqual({ error: "network" });
  });
});

// ---------------------------------------------------------------------------
// Observability / privacy invariants
// ---------------------------------------------------------------------------

describe("privacy invariants", () => {
  it("error callbacks receive machine-readable codes, not PII", async () => {
    const failureCalls: string[] = [];
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        makeJsonResponse(404, { error: "OWNER_CAPABILITY_INVALID" }),
      );

    await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      {
        baseUrl: BASE_URL,
        fetcher,
        onSyncFailure: (err) => failureCalls.push(err),
      },
    );

    // The callback receives a category, not the raw token or profile data.
    expect(failureCalls[0]).toBe("unauthorized");
    expect(failureCalls[0]).not.toContain(OWNER_TOKEN);
    expect(failureCalls[0]).not.toContain("12345678");
  });

  it("network error does not leak the profile payload", async () => {
    const failureCalls: string[] = [];
    const fetcher = vi
      .fn<typeof fetch>()
      .mockRejectedValueOnce(new TypeError("fetch failed"));

    await syncProfileToServer(
      VALID_LOCAL_PROFILE,
      OWNER_TOKEN,
      {
        baseUrl: BASE_URL,
        fetcher,
        onSyncFailure: (err) => failureCalls.push(err),
      },
    );

    expect(failureCalls[0]).toBe("network_error");
    // No profile data in the error string.
    for (const call of failureCalls) {
      expect(call).not.toContain("Test Organizace");
      expect(call).not.toContain("12345678");
    }
  });
});
