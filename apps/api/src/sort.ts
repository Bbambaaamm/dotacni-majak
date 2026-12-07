import { ApiInputError } from "./projectAccess";

// ---------------------------------------------------------------------------
// Sort conventions
// ---------------------------------------------------------------------------

/**
 * Standard error codes for sort parameter validation.
 */
export const SORT_ERROR = {
  INVALID_SORT: "INVALID_SORT",
  INVALID_SORT_FIELD: "INVALID_SORT_FIELD",
} as const;

export type SortDirection = "asc" | "desc";

/**
 * A sortable field on a public endpoint.
 *
 * @property name          Public API field name (camelCase, e.g. "submissionCloseAt").
 * @property sql           SQL column/expression for ORDER BY (e.g. "d.submission_close_at").
 * @property defaultDirection  Direction assumed when the caller writes bare `field`
 *                              without an explicit `+`/`-` prefix.
 */
export interface SortField {
  name: string;
  sql: string;
  defaultDirection: SortDirection;
}

export interface SortSpec {
  field: SortField;
  direction: SortDirection;
}

/**
 * Parse the `sort` query parameter.
 *
 * Syntax (unified across all public endpoints):
 *   sort=+field        ascending (explicit '+')
 *   sort=-field        descending
 *   sort=field         uses field.defaultDirection
 *   sort=-field,+other comma-separated multi-key sort, left-to-right
 *
 * @throws {ApiInputError} INVALID_SORT when a clause is empty or malformed.
 * @throws {ApiInputError} INVALID_SORT_FIELD when a field name is not allowed.
 */
export function parseSortParam(
  raw: string | null,
  allowedFields: readonly SortField[],
  defaultSort: readonly SortSpec[],
): SortSpec[] {
  if (!raw || !raw.trim()) {
    return [...defaultSort];
  }

  const fieldMap = new Map<string, SortField>();
  for (const f of allowedFields) {
    fieldMap.set(f.name, f);
  }

  const result: SortSpec[] = [];

  for (const part of raw.split(",")) {
    const trimmed = part.trim();
    if (!trimmed) {
      throw new ApiInputError(SORT_ERROR.INVALID_SORT, 400);
    }

    let direction: SortDirection = "asc";
    let fieldName: string;

    if (trimmed.startsWith("-")) {
      direction = "desc";
      fieldName = trimmed.slice(1);
    } else if (trimmed.startsWith("+")) {
      direction = "asc";
      fieldName = trimmed.slice(1);
    } else {
      fieldName = trimmed;
    }

    if (!fieldName) {
      throw new ApiInputError(SORT_ERROR.INVALID_SORT, 400);
    }

    const field = fieldMap.get(fieldName);
    if (!field) {
      throw new ApiInputError(SORT_ERROR.INVALID_SORT_FIELD, 400);
    }

    result.push({ field, direction });
  }

  return result;
}

/**
 * Build a SQL ORDER BY clause from parsed SortSpecs.
 *
 * @param specs       Parsed sort specifications.
 * @param tieBreaker  SQL column(s) appended as a deterministic tie-breaker.
 *                    MUST always be the entity's stable primary key so that
 *                    cursor pagination is idempotent.
 */
export function buildOrderByClause(
  specs: readonly SortSpec[],
  tieBreaker: string,
): string {
  const parts: string[] = [];

  for (const { field, direction } of specs) {
    if (direction === field.defaultDirection) {
      parts.push(field.sql);
    } else {
      parts.push(`${field.sql} ${direction.toUpperCase()}`);
    }
  }

  return `ORDER BY ${parts.join(", ")}, ${tieBreaker}`;
}
