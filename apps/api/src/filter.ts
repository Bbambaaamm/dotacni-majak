import { ApiInputError } from "./projectAccess";

// ---------------------------------------------------------------------------
// Filter conventions
// ---------------------------------------------------------------------------

/**
 * Standard error codes for filter parameter validation.
 */
export const FILTER_ERROR = {
  INVALID_FILTER: "INVALID_FILTER",
  INVALID_FILTER_FIELD: "INVALID_FILTER_FIELD",
} as const;

/**
 * A filterable field on a public endpoint.
 *
 * @property name  Public API field name (camelCase, e.g. "status").
 * @property sql   SQL column expression for the WHERE clause.
 * @property op    Default operator when none is specified explicitly.
 */
export interface FilterField {
  name: string;
  sql: string;
  op: "eq" | "ne" | "in" | "not_in";
}

export type FilterOperator = "eq" | "ne" | "in" | "not_in";

export interface FilterSpec {
  field: FilterField;
  op: FilterOperator;
  values: string[];
}

/**
 * Parse filter query parameters.
 *
 * Syntax (unified across all public endpoints):
 *   filter=field:value              equality: column = ?
 *   filter=field:ne:value           inequality: column != ?
 *   filter=field:in:a,b,c           membership: column IN (?, ?, ?)
 *   filter=field:not_in:a,b,c       exclusion: column NOT IN (?, ?, ?)
 *
 * Multiple `filter` params are AND-joined.  Multiple comma-separated values
 * in a single filter are IN-joined within the same clause.
 *
 * @throws {ApiInputError} INVALID_FILTER when syntax is malformed.
 * @throws {ApiInputError} INVALID_FILTER_FIELD when the field or operator is unknown.
 */
export function parseFilters(
  url: URL,
  allowedFields: readonly FilterField[],
): FilterSpec[] {
  const fieldMap = new Map<string, FilterField>();
  for (const f of allowedFields) {
    fieldMap.set(f.name, f);
  }

  const rawFilters = url.searchParams.getAll("filter");
  const result: FilterSpec[] = [];

  for (const raw of rawFilters) {
    const spec = parseSingleFilter(raw, fieldMap);
    if (spec) {
      result.push(spec);
    }
  }

  return result;
}

/** Known operator prefixes, longest first for correct matching. */
const OPERATOR_PREFIXES: ReadonlyArray<{ prefix: string; op: FilterOperator }> = [
  { prefix: "in:", op: "in" },
  { prefix: "not_in:", op: "not_in" },
  { prefix: "ne:", op: "ne" },
  { prefix: "eq:", op: "eq" },
];

function parseSingleFilter(
  raw: string,
  fieldMap: Map<string, FilterField>,
): FilterSpec | null {
  if (!raw || !raw.trim()) {
    throw new ApiInputError(FILTER_ERROR.INVALID_FILTER, 400);
  }

  // Match: field:operator:value  or  field:value
  const colonIdx = raw.indexOf(":");
  if (colonIdx === -1) {
    throw new ApiInputError(FILTER_ERROR.INVALID_FILTER, 400);
  }

  const fieldName = raw.slice(0, colonIdx).trim();
  const rest = raw.slice(colonIdx + 1);

  if (!fieldName) {
    throw new ApiInputError(FILTER_ERROR.INVALID_FILTER, 400);
  }

  const field = fieldMap.get(fieldName);
  if (!field) {
    throw new ApiInputError(FILTER_ERROR.INVALID_FILTER_FIELD, 400);
  }

  // Check for explicit operator prefix on the value side.
  let op: FilterOperator;
  let valuePart: string;

  const explicitOp = OPERATOR_PREFIXES.find((o) => rest.startsWith(o.prefix));
  if (explicitOp) {
    op = explicitOp.op;
    valuePart = rest.slice(explicitOp.prefix.length);
  } else {
    // No explicit operator — use the field's default.
    op = field.op;
    valuePart = rest;
  }

  const values = valuePart
    .split(",")
    .map((v) => v.trim())
    .filter((v) => v !== "");

  if (values.length === 0) {
    throw new ApiInputError(FILTER_ERROR.INVALID_FILTER, 400);
  }

  return { field, op, values };
}

/**
 * Build a SQL WHERE expression from parsed filter specs.
 *
 * Returns a string suitable for appending to an existing WHERE clause
 * (e.g. `" AND col IN (?, ?)"`) and a flat array of bind values.
 */
export function buildFilterClause(
  specs: readonly FilterSpec[],
  prefix: string = " AND ",
): { clause: string; values: unknown[] } {
  if (specs.length === 0) {
    return { clause: "", values: [] };
  }

  const clauses: string[] = [];
  const values: unknown[] = [];

  for (const { field, op, values: filterValues } of specs) {
    const placeholders = filterValues.map(() => "?").join(", ");
    switch (op) {
      case "eq":
        clauses.push(`${field.sql} = ?`);
        values.push(...filterValues);
        break;
      case "ne":
        clauses.push(`${field.sql} != ?`);
        values.push(...filterValues);
        break;
      case "in":
        clauses.push(`${field.sql} IN (${placeholders})`);
        values.push(...filterValues);
        break;
      case "not_in":
        clauses.push(`${field.sql} NOT IN (${placeholders})`);
        values.push(...filterValues);
        break;
    }
  }

  return {
    clause: prefix + clauses.join(prefix),
    values,
  };
}
