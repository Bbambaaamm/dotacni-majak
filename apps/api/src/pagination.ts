import { ApiInputError } from "./projectAccess";

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const NUL = "\u0000";

/**
 * Standard error codes returned by the shared pagination/sort/filter modules.
 * These are stable string codes (never exception messages) so clients can
 * branch on them and error responses never leak PII or internal state.
 */
export const PAGE_ERROR = {
  INVALID_CURSOR: "INVALID_CURSOR",
  INVALID_LIMIT: "INVALID_LIMIT",
  MUTUALLY_EXCLUSIVE_CURSORS: "MUTUALLY_EXCLUSIVE_CURSORS",
} as const;

// ---------------------------------------------------------------------------
// Cursor format
// ---------------------------------------------------------------------------

/**
 * Cursor encoding convention (unified across all public endpoints):
 *
 *   cursor = base64url( value₁ NUL value₂ NUL … NUL valueₙ )
 *
 * Each value is the string representation of one ORDER BY column for the
 * *current* sort order.  At least one value (the tie-breaker, typically the
 * primary key) MUST always be present.
 *
 * The cursor is opaque — clients MUST NOT attempt to decode it.  The server
 * decodes it to recover the exact sort-key tuple of the last (or first) item
 * in the previous page, then uses that tuple for a stable range-scan.
 */
export function encodeCursor(values: (string | number)[]): string {
  const raw = values.map((v) => String(v)).join(NUL);
  return base64UrlEncode(raw);
}

/**
 * Decode and validate a cursor string.
 *
 * @param cursor         Raw cursor from the query string.
 * @param expectedParts  How many NUL-separated values the cursor must contain.
 * @returns Array of decoded string parts.
 * @throws {ApiInputError} with code INVALID_CURSOR (400) when the cursor is
 *         malformed, has the wrong number of parts, or contains empty values.
 */
export function decodeCursor(
  cursor: string,
  expectedParts: number,
): string[] {
  if (expectedParts < 1) {
    throw new ApiInputError(PAGE_ERROR.INVALID_CURSOR, 400);
  }
  const decoded = base64UrlDecode(cursor);
  const parts = decoded.split(NUL);
  if (parts.length !== expectedParts || parts.some((p) => p === "")) {
    throw new ApiInputError(PAGE_ERROR.INVALID_CURSOR, 400);
  }
  return parts;
}

function base64UrlEncode(raw: string): string {
  return btoa(raw).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function base64UrlDecode(cursor: string): string {
  const base64 = cursor.replace(/-/g, "+").replace(/_/g, "/");
  const pad = (4 - (base64.length % 4)) % 4;
  try {
    return atob(base64 + "=".repeat(pad));
  } catch {
    throw new ApiInputError(PAGE_ERROR.INVALID_CURSOR, 400);
  }
}

// Convenience helper for the common 2-column case (value + tie-breaker).
export function encodeCursor2(value: string | number, tieBreaker: string): string {
  return encodeCursor([value, tieBreaker]);
}

export function decodeCursor2(
  cursor: string,
): [string, string] {
  const parts = decodeCursor(cursor, 2);
  return [parts[0]!, parts[1]!];
}

// ---------------------------------------------------------------------------
// Input parsing
// ---------------------------------------------------------------------------

export interface PaginationInput {
  limit: number;
  after: string | null;
  before: string | null;
}

export interface PaginationDefaults {
  /** Default page size when `limit` is not provided. */
  defaultLimit: number;
  /** Maximum page size; client-supplied limits are clamped to this value. */
  maxLimit: number;
}

/**
 * Parse the standard pagination query parameters (`limit`, `after`, `before`)
 * from a request URL.
 *
 * Rules:
 * - `limit` defaults to `defaults.defaultLimit`, clamped to [1, `maxLimit`].
 * - Non-integer or non-positive `limit` → INVALID_LIMIT (400).
 * - `after` and `before` are mutually exclusive → MUTUALLY_EXCLUSIVE_CURSORS (400).
 * - Cursor validity is checked by `decodeCursor` when the caller uses it.
 */
export function parsePaginationInput(
  url: URL,
  defaults: PaginationDefaults,
): PaginationInput {
  const limitRaw = url.searchParams.get("limit");
  let limit = defaults.defaultLimit;
  if (limitRaw !== null) {
    const parsed = Number.parseInt(limitRaw, 10);
    if (!Number.isFinite(parsed) || parsed < 1) {
      throw new ApiInputError(PAGE_ERROR.INVALID_LIMIT, 400);
    }
    limit = Math.min(parsed, defaults.maxLimit);
  }

  const after = url.searchParams.get("after");
  const before = url.searchParams.get("before");

  if (after && before) {
    throw new ApiInputError(PAGE_ERROR.MUTUALLY_EXCLUSIVE_CURSORS, 400);
  }

  return { limit, after, before };
}

// ---------------------------------------------------------------------------
// Response envelope
// ---------------------------------------------------------------------------

export interface PageInfo {
  limit: number;
  hasMore: boolean;
  hasPrevious: boolean;
  cursorBefore: string | null;
  cursorAfter: string | null;
}

export interface PaginatedResponse<T> {
  items: T[];
  page: PageInfo;
}

/**
 * Build the PageInfo envelope from the items returned by a single DB fetch
 * of `limit + 1` rows.
 *
 * @param items       The first `limit` items actually returned (already sliced).
 * @param totalFetched Raw row count before slicing (i.e. `limit + 1` or fewer).
 * @param direction   "forward" when fetching after a cursor, "backward" when
 *                    fetching before a cursor, "first" for the initial page.
 */
export function buildPageInfo(
  items: unknown[],
  totalFetched: number,
  direction: "forward" | "backward" | "first",
  cursorEncoder: (item: unknown) => string,
): PageInfo {
  const hasExtra = totalFetched > items.length;

  let hasMore: boolean;
  let hasPrevious: boolean;
  if (direction === "first") {
    hasMore = hasExtra;
    hasPrevious = false;
  } else if (direction === "forward") {
    hasMore = hasExtra;
    hasPrevious = true;
  } else {
    // backward
    hasMore = true;
    hasPrevious = hasExtra;
  }

  const cursorBefore =
    items.length > 0 ? cursorEncoder(items[0]!) : null;
  const cursorAfter =
    items.length > 0 ? cursorEncoder(items[items.length - 1]!) : null;

  return {
    limit: items.length,
    hasMore,
    hasPrevious,
    cursorBefore,
    cursorAfter,
  };
}

// Re-export for convenience
export { ApiInputError };
