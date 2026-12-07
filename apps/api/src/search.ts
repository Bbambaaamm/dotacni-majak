import type { D1DatabaseLike } from "./env";
import { expandIntentTerms } from "./ontology";
import { ApiInputError } from "./projectAccess";
import {
  encodeCursor,
  decodeCursor,
  type PaginationDefaults,
} from "./pagination";
import {
  type SortField,
  type SortSpec,
} from "./sort";
import {
  buildFilterClause,
  type FilterField,
  type FilterSpec,
} from "./filter";

const TOKEN_RE = /[\p{L}\p{N}]+/gu;
const ACTIVE_STATUSES = ["OPEN", "PLANNED", "ANNOUNCED"] as const;
const MAX_LIMIT = 50;
const DEFAULT_LIMIT = 20;
const FETCH_EXTRA = 1;

export const SEARCH_PAGINATION_DEFAULTS: PaginationDefaults = {
  defaultLimit: DEFAULT_LIMIT,
  maxLimit: MAX_LIMIT,
};

// ---------------------------------------------------------------------------
// Sort fields — unified convention: sort=+field / sort=-field / sort=field
// ---------------------------------------------------------------------------

export const RELEVANCE_SORT_FIELD: SortField = {
  name: "relevance",
  sql: "r.sort_val",
  defaultDirection: "asc",
};

export const SUBMISSION_CLOSE_SORT_FIELD: SortField = {
  name: "submissionCloseAt",
  sql: "r.sort_val",
  defaultDirection: "asc",
};

export const TITLE_SORT_FIELD: SortField = {
  name: "title",
  sql: "r.sort_val",
  defaultDirection: "asc",
};

export const SEARCH_SORT_FIELDS: readonly SortField[] = [
  RELEVANCE_SORT_FIELD,
  SUBMISSION_CLOSE_SORT_FIELD,
  TITLE_SORT_FIELD,
];

// Default sort: relevance (FTS rank ascending = most relevant first)
export const DEFAULT_SEARCH_SORT: readonly SortSpec[] = [
  { field: RELEVANCE_SORT_FIELD, direction: "asc" },
];

// ---------------------------------------------------------------------------
// Filter fields — unified convention: filter=field:value / filter=field:in:a,b
// ---------------------------------------------------------------------------

export const SEARCH_FILTER_FIELDS: readonly FilterField[] = [
  { name: "status", sql: "d.status", op: "in" },
  { name: "provider", sql: "p.name", op: "eq" },
];

// ---------------------------------------------------------------------------
// Response types
// ---------------------------------------------------------------------------

export interface GrantSearchResult {
  grantCallVersionId: string;
  grantCallId: string;
  title: string;
  summary: string;
  status: string;
  submissionCloseAt: string | null;
  providerName: string;
  officialDetailUrl: string | null;
  matchKind: "DIRECT" | "ONTOLOGY";
}

export interface GrantSearchPage {
  limit: number;
  hasMore: boolean;
  hasPrevious: boolean;
  cursorBefore: string | null;
  cursorAfter: string | null;
}

export interface GrantSearchResponse {
  intent: string;
  results: GrantSearchResult[];
  expandedTerms: string[];
  indexState: "READY" | "EMPTY";
  page: GrantSearchPage;
}

export interface SearchOptions {
  limit: number;
  after: string | null;
  before: string | null;
  sortSpecs: readonly SortSpec[] | null;
  filters: readonly FilterSpec[];
}

interface SearchRow {
  grant_call_version_id: string;
  grant_call_id: string;
  title: string;
  summary: string;
  status: string;
  submission_close_at: string | null;
  provider_name: string;
  official_detail_url: string | null;
  sort_val: string | number;
  match_priority: number;
}

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------

export class SearchInputError extends Error {
  constructor(
    public readonly code: "INTENT_REQUIRED" | "INTENT_TOO_LONG",
    public readonly status: number,
  ) {
    super(code);
  }
}

// ---------------------------------------------------------------------------
// Intent normalisation (unchanged from v1)
// ---------------------------------------------------------------------------

export function normalizeSearchIntent(value: string | null): string {
  const normalized = (value ?? "").trim().replace(/\s+/g, " ");
  if (!normalized) throw new SearchInputError("INTENT_REQUIRED", 400);
  if (normalized.length > 500) throw new SearchInputError("INTENT_TOO_LONG", 400);
  return normalized;
}

function ftsToken(token: string, prefix = true): string {
  const escaped = token.replaceAll('"', '""');
  return `"${escaped}"${prefix && token.length >= 3 ? "*" : ""}`;
}

export function buildDirectFtsQuery(intent: string): string {
  const tokens = Array.from(intent.matchAll(TOKEN_RE), (match) =>
    match[0].toLocaleLowerCase("cs-CZ"),
  );
  return tokens.map((token) => ftsToken(token)).join(" ");
}

export function buildExpandedFtsQuery(terms: readonly string[]): string {
  const clauses: string[] = [];
  for (const term of terms) {
    const tokens = Array.from(term.matchAll(TOKEN_RE), (match) =>
      match[0].toLocaleLowerCase("cs-CZ"),
    );
    if (!tokens.length) continue;
    clauses.push(tokens.map((token) => ftsToken(token)).join(" "));
  }
  return [...new Set(clauses)].slice(0, 16).join(" OR ");
}

// ---------------------------------------------------------------------------
// Cursor helpers — 3-part cursor: (match_priority, sort_val, id)
// ---------------------------------------------------------------------------

/**
 * Cursor is opaque: base64url(match_priority NUL sort_val NUL grant_call_version_id).
 * match_priority: 0 = direct keyword match, 1 = ontology-expanded match.
 * sort_val: value of the active sort field (rank for relevance, column value otherwise).
 * grant_call_version_id: stable tie-breaker.
 */
function encodeSearchCursor(
  matchPriority: number,
  sortValue: string | number,
  grantCallVersionId: string,
): string {
  return encodeCursor([
    String(matchPriority),
    String(sortValue),
    grantCallVersionId,
  ]);
}

function decodeSearchCursor(cursor: string): {
  matchPriority: string;
  sortValue: string;
  grantCallVersionId: string;
} {
  const parts = decodeCursor(cursor, 3);
  return {
    matchPriority: parts[0]!,
    sortValue: parts[1]!,
    grantCallVersionId: parts[2]!,
  };
}

/**
 * SQL expression to compute `sort_val` in the CTE, based on the active sort.
 */
function getSortValSql(specs: readonly SortSpec[]): string {
  if (specs.length === 0) {
    return "bm25(grant_search_fts, 0.0, 4.0, 1.5, 3.0, 1.5, 2.5)";
  }
  const field = specs[0]!.field;
  switch (field.name) {
    case "title":
      return "d.title";
    case "submissionCloseAt":
      return "COALESCE(d.submission_close_at, '')";
    case "relevance":
    default:
      return "bm25(grant_search_fts, 0.0, 4.0, 1.5, 3.0, 1.5, 2.5)";
  }
}

/**
 * Build SQL ORDER BY clause. Tiebreaker is always grant_call_version_id ASC.
 */
function buildSearchOrderBy(specs: readonly SortSpec[], reverse: boolean): string {
  const field = specs.length > 0 ? specs[0]!.field : RELEVANCE_SORT_FIELD;
  const direction = specs.length > 0 ? specs[0]!.direction : "asc";
  let dir: string;
  if (reverse) {
    dir =
      direction === field.defaultDirection
        ? "DESC"
        : direction.toUpperCase() === "ASC"
          ? "DESC"
          : "ASC";
  } else {
    dir = direction === field.defaultDirection ? "ASC" : direction.toUpperCase();
  }
  const idDir = reverse ? "DESC" : "ASC";
  return `ORDER BY sort_val ${dir}, grant_call_version_id ${idDir}`;
}

/**
 * Build cursor filter WHERE clause (expanded row-comparison form, SQLite-safe).
 *
 * Forward (after):  keeps rows AFTER the cursor in ASC order.
 * Backward (before): keeps rows BEFORE the cursor in ASC order.
 */
function buildCursorClause(
  parts: { matchPriority: string; sortValue: string; grantCallVersionId: string },
  direction: "forward" | "backward",
): { clause: string; values: unknown[] } {
  const mp = parts.matchPriority;
  const sv = parts.sortValue;
  const id = parts.grantCallVersionId;

  if (direction === "forward") {
    return {
      clause: `match_priority > ? OR (match_priority = ? AND sort_val > ?) OR (match_priority = ? AND sort_val = ? AND grant_call_version_id > ?)`,
      values: [mp, mp, sv, mp, sv, id],
    };
  } else {
    return {
      clause: `match_priority < ? OR (match_priority = ? AND sort_val < ?) OR (match_priority = ? AND sort_val = ? AND grant_call_version_id < ?)`,
      values: [mp, mp, sv, mp, sv, id],
    };
  }
}

function toResult(row: SearchRow, matchKind: "DIRECT" | "ONTOLOGY"): GrantSearchResult {
  return {
    grantCallVersionId: row.grant_call_version_id,
    grantCallId: row.grant_call_id,
    title: row.title,
    summary: row.summary,
    status: row.status,
    submissionCloseAt: row.submission_close_at,
    providerName: row.provider_name,
    officialDetailUrl: row.official_detail_url,
    matchKind,
  };
}

// ---------------------------------------------------------------------------
// Main search function
// ---------------------------------------------------------------------------

/**
 * Unified search with cursor pagination, sort, and filter.
 *
 * Conventions (see docs/API_CONVENTIONS.md):
 * - Pagination: limit (default 20, max 50), after/before cursors (mutually exclusive)
 * - Sort: sort=field or sort=-field, comma-separated multi-key
 * - Filter: filter=field:value or filter=field:in:a,b
 * - Cursor format: base64url(mp NUL sort_val NUL grant_call_version_id)
 * - Stable ordering with grant_call_version_id tie-breaker
 * - Error responses contain only error codes (no PII/secrets)
 */
export async function searchGrants(
  db: D1DatabaseLike,
  intent: string,
  options: SearchOptions,
): Promise<GrantSearchResponse> {
  const { limit, after, before, sortSpecs, filters } = options;
  const resolvedSort = sortSpecs ?? DEFAULT_SEARCH_SORT;

  const expandedTerms = expandIntentTerms(intent);
  const directQuery = buildDirectFtsQuery(intent);
  const hasExpanded = expandedTerms.length > 0;
  const expandedQuery = hasExpanded
    ? buildExpandedFtsQuery(expandedTerms)
    : "";

  // --- Empty index check ---
  const countRow = await db
    .prepare("SELECT COUNT(*) AS count FROM grant_search_documents")
    .first<{ count: number }>();
  const indexState = (countRow?.count ?? 0) > 0 ? "READY" : "EMPTY";
  if (indexState === "EMPTY") {
    return {
      intent,
      results: [],
      expandedTerms,
      indexState,
      page: {
        limit: 0,
        hasMore: false,
        hasPrevious: false,
        cursorBefore: null,
        cursorAfter: null,
      },
    };
  }

  // --- Build filter clause (same for direct and expanded) ---
  const { clause: filterClause, values: filterValues } = buildFilterClause(filters);

  // --- Build cursor clause ---
  const isForward = after !== null;
  const isBackward = before !== null;
  const direction: "forward" | "backward" | "first" =
    isForward ? "forward" : isBackward ? "backward" : "first";

  let cursorWhere = "";
  let cursorBinds: unknown[] = [];
  if (direction !== "first") {
    const parts = decodeSearchCursor(isForward ? after! : before!);
    const { clause, values } = buildCursorClause(
      parts,
      direction === "forward" ? "forward" : "backward",
    );
    cursorWhere = ` AND (${clause})`;
    cursorBinds = values;
  }

  // --- Build SQL ---
  const limitPlus1 = limit + FETCH_EXTRA;
  const sortValSql = getSortValSql(resolvedSort);
  const orderByClause =
    direction === "backward"
      ? buildSearchOrderBy(resolvedSort, true)
      : buildSearchOrderBy(resolvedSort, false);

  const statusPlaceholders = ACTIVE_STATUSES.map(() => "?").join(", ");

  // The `r` CTE is just the UNION of direct + expanded results (no cursor filter).
  const directPart = `
    SELECT
      d.grant_call_version_id,
      g.id AS grant_call_id,
      d.title,
      d.summary,
      d.status,
      d.submission_close_at,
      p.name AS provider_name,
      v.official_detail_url,
      ${sortValSql} AS sort_val,
      0 AS match_priority
    FROM grant_search_fts
    JOIN grant_search_documents d
      ON d.grant_call_version_id = grant_search_fts.grant_call_version_id
    JOIN grant_call_versions v
      ON v.id = d.grant_call_version_id
    JOIN grant_calls g
      ON g.id = v.grant_call_id
    JOIN programmes pr
      ON pr.id = g.programme_id
    JOIN providers p
      ON p.id = pr.provider_id
    WHERE grant_search_fts MATCH ?
      AND d.status IN (${statusPlaceholders})${filterClause}`;

  const expandedPart = hasExpanded
    ? `
    UNION ALL
    SELECT
      d.grant_call_version_id,
      g.id AS grant_call_id,
      d.title,
      d.summary,
      d.status,
      d.submission_close_at,
      p.name AS provider_name,
      v.official_detail_url,
      ${sortValSql} AS sort_val,
      1 AS match_priority
    FROM grant_search_fts
    JOIN grant_search_documents d
      ON d.grant_call_version_id = grant_search_fts.grant_call_version_id
    JOIN grant_call_versions v
      ON v.id = d.grant_call_version_id
    JOIN grant_calls g
      ON g.id = v.grant_call_id
    JOIN programmes pr
      ON pr.id = g.programme_id
    JOIN providers p
      ON p.id = pr.provider_id
    WHERE grant_search_fts MATCH ?
      AND d.status IN (${statusPlaceholders})${filterClause}`
    : "";

  // Cursor filter is applied AFTER deduplication so the cursor position
  // is relative to the deduplicated result set.
  const cursorFilter = cursorWhere;

  const sql = `
    WITH r AS (
      ${directPart}
      ${expandedPart}
    ),
    deduped AS (
      SELECT *,
        ROW_NUMBER() OVER (
          PARTITION BY grant_call_version_id
          ORDER BY match_priority ASC, sort_val ASC, grant_call_version_id ASC
        ) AS rn
      FROM r
    ),
    filtered AS (
      SELECT
        grant_call_version_id, grant_call_id, title, summary, status,
        submission_close_at, provider_name, official_detail_url,
        sort_val, match_priority
      FROM deduped
      WHERE rn = 1${cursorFilter}
    )
    SELECT * FROM filtered
    ${orderByClause}
    LIMIT ?`;

  // --- Assemble bind values ---
  const activeStatusValues = [...ACTIVE_STATUSES];
  const binds: unknown[] = [];

  // Direct query
  binds.push(directQuery, ...activeStatusValues, ...filterValues);
  // Expanded query
  if (hasExpanded) {
    binds.push(expandedQuery, ...activeStatusValues, ...filterValues);
  }
  // Cursor values (applied in the filtered CTE)
  binds.push(...cursorBinds);
  // Limit
  binds.push(limitPlus1);

  // --- Execute ---
  let rows: SearchRow[];
  try {
    const result = await db.prepare(sql).bind(...binds).all<SearchRow>();
    rows = result.results ?? [];
  } catch (_error) {
    throw new ApiInputError("SEARCH_UNAVAILABLE", 503);
  }

  // --- Build response ---
  const hasExtra = rows.length > limit;
  const pageRows = hasExtra ? rows.slice(0, limit) : rows;

  // For backward direction, reverse to present newest-first
  let items: GrantSearchResult[];
  if (direction === "backward") {
    pageRows.reverse();
    items = pageRows.map((row) =>
      toResult(row, row.match_priority === 0 ? "DIRECT" : "ONTOLOGY"),
    );
  } else {
    items = pageRows.map((row) =>
      toResult(row, row.match_priority === 0 ? "DIRECT" : "ONTOLOGY"),
    );
  }

  // Build cursors from first/last items
  let cursorBefore: string | null = null;
  let cursorAfter: string | null = null;
  if (items.length > 0) {
    const first = pageRows[0]!;
    const last = pageRows[pageRows.length - 1]!;
    cursorBefore = encodeSearchCursor(
      first.match_priority,
      first.sort_val,
      first.grant_call_version_id,
    );
    cursorAfter = encodeSearchCursor(
      last.match_priority,
      last.sort_val,
      last.grant_call_version_id,
    );
  }

  return {
    intent,
    results: items,
    expandedTerms,
    indexState,
    page: {
      limit,
      hasMore: direction === "backward" ? after !== null : hasExtra,
      hasPrevious:
        direction === "backward"
          ? hasExtra
          : direction === "forward"
            ? true
            : false,
      cursorBefore,
      cursorAfter,
    },
  };
}
