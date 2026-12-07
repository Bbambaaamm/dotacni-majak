import type { Env } from "./env";
import { readCoverage } from "./coverage";
import { readBoundedBody } from "./boundedBody";
import { BODY_LIMIT_BYTES } from "./bodyPolicy";
import {
  ApiInputError,
  bearerToken,
  createAnonymousProject,
  createProjectShare,
  parseProjectInput,
  parseShareOptions,
  revokeOwnerCapability,
  revokeProjectShare,
  rotateOwnerCapability,
} from "./projectAccess";
import { resolvePublicProjectShare } from "./share";
import { getGrantDetail, grantCallIdFromPath } from "./grantDetail";
import {
  deleteApplicantProfile,
  getApplicantProfile,
  isApplicantProfileRefreshRoute,
  isApplicantProfileRoute,
  parseApplicantProfileInput,
  upsertApplicantProfile,
} from "./applicantProfile";
import {
  deleteProjectWatch,
  enableProjectWatch,
  getProjectWatch,
  parseWatchEnabled,
  projectWatchPath,
  setProjectWatchEnabled,
} from "./watchAccess";
import { SearchInputError, searchGrants } from "./search";
import { notificationsProjectId, projectNotifications } from "./notifications";
import { authorizeProjectWorkspace, createWorkspace, listWorkspaces, readWorkspace, updateWorkspaceTask, workspacePath } from "./workspaceAccess";
import { eligibilityPath, evaluateGrant } from "./eligibility";

const MAX_SEARCH_QUERY_LENGTH = 16 * 1024;

function json(body: unknown, init: ResponseInit = {}): Response {
  const headers = new Headers(init.headers);
  headers.set("content-type", "application/json; charset=utf-8");
  if (!headers.has("cache-control")) {
    headers.set("cache-control", "no-store");
  }
  return new Response(JSON.stringify(body), { ...init, headers });
}

function sharedProjectToken(pathname: string): string | null {
  const match = pathname.match(/^\/share\/([^/]+)$/);
  return match?.[1] ? decodeURIComponent(match[1]) : null;
}

function projectSharePath(pathname: string): { projectId: string; shareId?: string } | null {
  const match = pathname.match(/^\/projects\/(prj_[a-f0-9]{32})\/shares(?:\/(shr_[a-f0-9]{32}))?$/);
  return match ? { projectId: match[1], shareId: match[2] } : null;
}

function projectOwnerPath(pathname: string): { projectId: string; action: "rotate" | "revoke" } | null {
  const match = pathname.match(/^\/projects\/(prj_[a-f0-9]{32})\/owner\/(rotate|revoke)$/);
  return match ? { projectId: match[1], action: match[2] as "rotate" | "revoke" } : null;
}

async function workspaceBody(request: Request): Promise<Record<string, unknown>> {
  const text = await readBoundedBody(request, BODY_LIMIT_BYTES.workspace,
    () => new ApiInputError("REQUEST_TOO_LARGE", 413),
    () => new ApiInputError("REQUEST_TIMEOUT", 408));
  let body: unknown;
  try { body = JSON.parse(text); } catch { throw new ApiInputError("INVALID_JSON"); }
  if (!body || typeof body !== "object" || Array.isArray(body)) throw new ApiInputError("INVALID_WORKSPACE_INPUT");
  return body as Record<string, unknown>;
}

// Module scope is one Worker isolate, not a shared or distributed limit.
const MAX_IN_FLIGHT_REQUESTS = 16;
const MAX_IN_FLIGHT_READY_REQUESTS = 2;
let inFlightRequests = 0;
let inFlightReadyRequests = 0;
const OVERLOAD_LOG_INTERVAL_MS = 60_000;
type AdmissionLane = "ordinary" | "ready";
const overloadLogState: Record<AdmissionLane, { lastAttemptAt: number | null; rejectedSinceLast: number }> = {
  ordinary: { lastAttemptAt: null, rejectedSinceLast: 0 },
  ready: { lastAttemptAt: null, rejectedSinceLast: 0 },
};

function overloadedResponse(): Response {
  return json({ error: "API_OVERLOADED" }, {
    status: 503,
    headers: { "retry-after": "1" },
  });
}

function observeOverload(lane: AdmissionLane, occupancy: number, cap: number): void {
  const state = overloadLogState[lane];
  state.rejectedSinceLast = Math.min(Number.MAX_SAFE_INTEGER, state.rejectedSinceLast + 1);
  try {
    const now = Date.now();
    if (!Number.isFinite(now)) return;
    if (state.lastAttemptAt !== null && now < state.lastAttemptAt) {
      state.lastAttemptAt = now;
      return;
    }
    if (state.lastAttemptAt !== null && now - state.lastAttemptAt < OVERLOAD_LOG_INTERVAL_MS) return;
    const rejectedSinceLast = state.rejectedSinceLast;
    state.lastAttemptAt = now;
    console.warn({ event: "api_admission_overload", lane, occupancy, cap, rejectedSinceLast });
    state.rejectedSinceLast = 0;
  } catch {
    // Keep the count for a later attempt; logging must not change admission responses or slots.
  }
}

export async function handleRequest(request: Request, env: Env): Promise<Response> {
  const pathname = new URL(request.url).pathname;
  if (request.method === "GET" || request.method === "HEAD") {
    if (pathname === "/health") return routeRequest(request, env);
    if (pathname === "/ready") {
      if (inFlightReadyRequests >= MAX_IN_FLIGHT_READY_REQUESTS) {
        observeOverload("ready", inFlightReadyRequests, MAX_IN_FLIGHT_READY_REQUESTS);
        return overloadedResponse();
      }
      inFlightReadyRequests += 1;
      try {
        return await routeRequest(request, env);
      } finally {
        inFlightReadyRequests -= 1;
      }
    }
  }

  if (inFlightRequests >= MAX_IN_FLIGHT_REQUESTS) {
    observeOverload("ordinary", inFlightRequests, MAX_IN_FLIGHT_REQUESTS);
    return overloadedResponse();
  }

  inFlightRequests += 1;
  try {
    return await routeRequest(request, env);
  } finally {
    inFlightRequests -= 1;
  }
}

async function routeRequest(request: Request, env: Env): Promise<Response> {
  const url = new URL(request.url);

  try {
    if (
      ["/health", "/ready", "/search", "/coverage"].includes(url.pathname)
      && request.method !== "GET"
      && request.method !== "HEAD"
    ) {
      return json(
        { error: "METHOD_NOT_ALLOWED" },
        { status: 405, headers: { allow: "GET, HEAD" } },
      );
    }

    if ((request.method === "GET" || request.method === "HEAD") && url.pathname === "/health") {
      return json({
        status: "ok",
        service: "dotacni-majak-api",
        environment: env.ENVIRONMENT,
        release: env.RELEASE_SHA ?? "unknown",
      });
    }

    if ((request.method === "GET" || request.method === "HEAD") && url.pathname === "/ready") {
      try {
        const row = await env.DB.prepare("SELECT 1 AS ok").first<{ ok: number }>();
        if (row?.ok !== 1) {
          return json({ status: "not_ready", reason: "D1_CHECK_FAILED" }, { status: 503 });
        }
        return json({ status: "ready" });
      } catch {
        return json({ status: "not_ready", reason: "D1_UNAVAILABLE" }, { status: 503 });
      }
    }

    if (url.pathname === "/coverage") {
      try {
        const body = await readCoverage(env.DB);
        return request.method === "HEAD" ? new Response(null, { headers: json(null).headers }) : json(body);
      } catch {
        return json({ error: "COVERAGE_UNAVAILABLE" }, { status: 503 });
      }
    }

    if ((request.method === "GET" || request.method === "HEAD") && url.pathname === "/search") {
      try {
        if (url.search.length > 0 && url.search.length - 1 > MAX_SEARCH_QUERY_LENGTH) {
          throw new SearchInputError("QUERY_TOO_LONG", 400);
        }
        if (url.searchParams.getAll("intent").length > 1) throw new SearchInputError("INVALID_INTENT", 400);
        if (url.searchParams.getAll("limit").length > 1) throw new SearchInputError("INVALID_LIMIT", 400);
        if (url.searchParams.getAll("cursor").length > 1) throw new SearchInputError("INVALID_CURSOR", 400);
        if (url.searchParams.getAll("status").length > 1) throw new SearchInputError("INVALID_STATUS", 400);
        if (url.searchParams.getAll("deadline").length > 1) throw new SearchInputError("INVALID_DEADLINE", 400);
        if (url.searchParams.getAll("provider").length > 1) throw new SearchInputError("INVALID_PROVIDER", 400);
        if (url.searchParams.getAll("closesBy").length > 1) throw new SearchInputError("INVALID_CLOSES_BY", 400);
        if (url.searchParams.getAll("closesFrom").length > 1) throw new SearchInputError("INVALID_CLOSES_FROM", 400);
        if (url.searchParams.getAll("sort").length > 1) throw new SearchInputError("INVALID_SORT", 400);
        if (url.searchParams.getAll("instrument").length > 1) throw new SearchInputError("INVALID_INSTRUMENT", 400);
        if (url.searchParams.getAll("projectBudgetCzk").length > 1) throw new SearchInputError("INVALID_PROJECT_BUDGET", 400);
        const limitRaw = url.searchParams.get("limit");
        const limit = limitRaw === null ? 20 : Number(limitRaw);
        const result = await searchGrants(
          env.DB,
          url.searchParams.get("intent"),
          limit,
          url.searchParams.get("cursor"),
          url.searchParams.get("status"),
          url.searchParams.get("deadline"),
          url.searchParams.get("provider"),
          url.searchParams.get("closesBy"),
          url.searchParams.get("sort"),
          url.searchParams.get("closesFrom"),
          url.searchParams.get("instrument"),
          url.searchParams.get("projectBudgetCzk"),
        );
        return json(result, { status: 200 });
      } catch (error) {
        if (error instanceof SearchInputError) {
          return json({ error: error.code }, { status: error.status });
        }
        return json(
          { error: "SEARCH_UNAVAILABLE" },
          { status: 503 },
        );
      }
    }

    const eligibilityGrantId = eligibilityPath(url.pathname);
    if (eligibilityGrantId !== null && (request.method === "GET" || request.method === "HEAD")) {
      const token = bearerToken(request);
      if (!token) return json({ error: "OWNER_CAPABILITY_INVALID" }, { status: 404 });
      const result = await evaluateGrant(env, token, eligibilityGrantId);
      if (!result) return json({ error: "GRANT_NOT_FOUND" }, { status: 404 });
      return json(result, { headers: { "cache-control": "private, no-store", "x-robots-tag": "noindex, nofollow" } });
    }

    const grantCallId = grantCallIdFromPath(url.pathname);
    if ((request.method === "GET" || request.method === "HEAD") && grantCallId !== null) {
      const detail = await getGrantDetail(env.DB, grantCallId);
      if (!detail) {
        return json({ error: "GRANT_NOT_FOUND" }, { status: 404 });
      }
      return json(detail, {
        status: 200,
        headers: { "cache-control": "public, max-age=60, stale-while-revalidate=300" },
      });
    }

    const shareToken = sharedProjectToken(url.pathname);
    if ((request.method === "GET" || request.method === "HEAD") && shareToken !== null) {
      const project = await resolvePublicProjectShare(shareToken, env);
      const headers = {
        "cache-control": "private, no-store",
        "x-robots-tag": "noindex, nofollow",
        "referrer-policy": "no-referrer",
      };
      if (!project) {
        return json({ error: "SHARE_NOT_FOUND" }, { status: 404, headers });
      }
      return json({ project }, { status: 200, headers });
    }

    if (request.method === "POST" && url.pathname === "/projects") {
      const input = await parseProjectInput(request);
      const issued = await createAnonymousProject(input, env);
      return json(
        {
          projectId: issued.projectId,
          ownerCapability: issued.ownerCapability,
          warning: "Owner capability is shown once. Losing it may make an anonymous project unmanageable.",
        },
        { status: 201 },
      );
    }

    const workspaceRoute = workspacePath(url.pathname);
    if (workspaceRoute) {
      const token = bearerToken(request);
      if (!token) return json({ error: "OWNER_CAPABILITY_INVALID" }, { status: 404 });
      const { projectId, workspaceId, taskId } = workspaceRoute;
      if (!workspaceId && request.method === "POST") {
        await authorizeProjectWorkspace(projectId, token, env);
        const body = await workspaceBody(request);
        if (typeof body.grantCallId !== "string") throw new ApiInputError("INVALID_GRANT_CALL");
        return json(await createWorkspace(projectId, token, body.grantCallId, env), { status: 201 });
      }
      if (!workspaceId && (request.method === "GET" || request.method === "HEAD")) {
        return json(await listWorkspaces(projectId, token, env));
      }
      if (workspaceId && !taskId && (request.method === "GET" || request.method === "HEAD")) {
        return json(await readWorkspace(projectId, token, workspaceId, env));
      }
      if (workspaceId && taskId && request.method === "PATCH") {
        await authorizeProjectWorkspace(projectId, token, env);
        const body = await workspaceBody(request);
        if (typeof body.status !== "string") throw new ApiInputError("INVALID_TASK_STATUS");
        return json(await updateWorkspaceTask(projectId, token, workspaceId, taskId, body.status, env));
      }
      return json({ error: "METHOD_NOT_ALLOWED" }, { status: 405 });
    }

    const watchProjectId = projectWatchPath(url.pathname);
    const notificationProjectId = notificationsProjectId(url.pathname);
    if (notificationProjectId && (request.method === "GET" || request.method === "HEAD")) {
      const owner = bearerToken(request);
      if (!owner) return json({ error: "OWNER_CAPABILITY_INVALID" }, { status: 404 });
      return json(await projectNotifications(notificationProjectId, owner, env));
    }
    if (watchProjectId) {
      const owner = bearerToken(request);
      if (!owner) {
        return json({ error: "OWNER_CAPABILITY_INVALID" }, { status: 404 });
      }

      if (request.method === "GET" || request.method === "HEAD") {
        const watch = await getProjectWatch(watchProjectId, owner, env);
        return json({ watch }, { status: 200 });
      }

      if (request.method === "POST") {
        const watch = await enableProjectWatch(watchProjectId, owner, env);
        return json({ watch }, { status: 200 });
      }

      if (request.method === "PATCH") {
        const enabled = await parseWatchEnabled(request);
        const watch = await setProjectWatchEnabled(
          watchProjectId,
          owner,
          enabled,
          env,
        );
        return json({ watch }, { status: 200 });
      }

      if (request.method === "DELETE") {
        await deleteProjectWatch(watchProjectId, owner, env);
        return new Response(null, {
          status: 204,
          headers: { "cache-control": "no-store" },
        });
      }
    }

    const sharePath = projectSharePath(url.pathname);
    if (sharePath && request.method === "POST" && !sharePath.shareId) {
      const owner = bearerToken(request);
      if (!owner) return json({ error: "OWNER_CAPABILITY_INVALID" }, { status: 404 });
      const expiresInDays = await parseShareOptions(request);
      const issued = await createProjectShare(
        sharePath.projectId,
        owner,
        env,
        { expiresInDays },
      );
      return json(
        {
          shareId: issued.shareId,
          token: issued.token,
          sharePath: `/s/${issued.token}`,
          expiresAt: issued.expiresAt,
        },
        { status: 201 },
      );
    }

    if (sharePath?.shareId && request.method === "DELETE") {
      const owner = bearerToken(request);
      if (owner) {
        await revokeProjectShare(
          sharePath.projectId,
          sharePath.shareId,
          owner,
          env,
        );
      }
      return new Response(null, {
        status: 204,
        headers: { "cache-control": "no-store" },
      });
    }

    const ownerPath = projectOwnerPath(url.pathname);
    if (ownerPath && request.method === "POST" && ownerPath.action === "rotate") {
      const owner = bearerToken(request);
      if (!owner) return json({ error: "OWNER_CAPABILITY_INVALID" }, { status: 404 });
      const next = await rotateOwnerCapability(ownerPath.projectId, owner, env);
      return json({ ownerCapability: next }, { status: 200 });
    }

    if (ownerPath && request.method === "DELETE" && ownerPath.action === "revoke") {
      const owner = bearerToken(request);
      if (owner) await revokeOwnerCapability(ownerPath.projectId, owner, env);
      return new Response(null, {
        status: 204,
        headers: { "cache-control": "no-store" },
      });
    }

    // --- Applicant Profile CRUD (local-first local→server sync) ---
    if (isApplicantProfileRefreshRoute(url.pathname)) {
      // Read-only endpoint: returns lastResolvedAt for the caller's profile.
      // Anonymous access is safe — it only exposes a timestamp, not PII.
      if (request.method === "GET" || request.method === "HEAD") {
        const token = bearerToken(request);
        if (!token) {
          return json({ error: "OWNER_CAPABILITY_INVALID" }, { status: 404 });
        }
        try {
          const profile = await getApplicantProfile(env, token);
          return json(
            { lastResolvedAt: profile?.lastResolvedAt ?? null },
            { status: 200, headers: { "cache-control": "private, no-store" } },
          );
        } catch (error) {
          if (error instanceof ApiInputError) return json({ error: error.code }, { status: error.status });
          return json({ error: "PROFILE_UNAVAILABLE" }, { status: 503 });
        }
      }
    }
    if (isApplicantProfileRoute(url.pathname)) {
      const token = bearerToken(request);
      if (!token) {
        return json({ error: "OWNER_CAPABILITY_INVALID" }, { status: 404 });
      }
      if (request.method === "GET" || request.method === "HEAD") {
        try {
          const profile = await getApplicantProfile(env, token);
          if (!profile) {
            return json({ profile: null }, { status: 404 });
          }
          return json({ profile }, { status: 200, headers: { "cache-control": "private, no-store" } });
        } catch (error) {
          if (error instanceof ApiInputError) return json({ error: error.code }, { status: error.status });
          return json({ error: "PROFILE_UNAVAILABLE" }, { status: 503 });
        }
      }
      if (request.method === "PUT" || request.method === "POST") {
        try {
          const input = await parseApplicantProfileInput(request);
          const profile = await upsertApplicantProfile(input, env, token);
          return json({ profile }, { status: 200 });
        } catch (error) {
          if (error instanceof ApiInputError) {
            return json({ error: error.code }, { status: error.status });
          }
          return json({ error: "PROFILE_UNAVAILABLE" }, { status: 503 });
        }
      }
      if (request.method === "DELETE") {
        try {
          await deleteApplicantProfile(env, token);
          return json({ deleted: true }, { status: 200 });
        } catch (error) {
          if (error instanceof ApiInputError) return json({ error: error.code }, { status: error.status });
          return json({ error: "PROFILE_UNAVAILABLE" }, { status: 503 });
        }
      }
    }

    if (["GET", "HEAD", "POST", "PATCH", "DELETE"].includes(request.method)) {
      return json({ error: "NOT_FOUND" }, { status: 404 });
    }
    return json(
      { error: "METHOD_NOT_ALLOWED" },
      { status: 405, headers: { allow: "GET, HEAD, POST, PATCH, DELETE" } },
    );
  } catch (error) {
    if (error instanceof ApiInputError) {
      return json({ error: error.code }, { status: error.status });
    }
    return json({ error: "INTERNAL_ERROR" }, { status: 500 });
  }
}

export default {
  fetch(request: Request, env: Env): Promise<Response> {
    return handleRequest(request, env);
  },
};
