import { describe, expect, it } from "vitest";

import { ApiInputError } from "../src/projectAccess";
import { parseSortParam, buildOrderByClause } from "../src/sort";
import type { SortField } from "../src/sort";

const FIELDS: SortField[] = [
  { name: "relevance", sql: "r.sort_val", defaultDirection: "asc" },
  { name: "submissionCloseAt", sql: "d.submission_close_at", defaultDirection: "asc" },
  { name: "title", sql: "d.title", defaultDirection: "asc" },
];

const DEFAULT = [
  { field: FIELDS[0]!, direction: "asc" as const },
];

describe("parseSortParam", () => {
  it("returns default when raw is null", () => {
    expect(parseSortParam(null, FIELDS, DEFAULT)).toEqual(DEFAULT);
  });

  it("returns default when raw is empty string", () => {
    expect(parseSortParam("", FIELDS, DEFAULT)).toEqual(DEFAULT);
  });

  it("returns default when raw is whitespace", () => {
    expect(parseSortParam("   ", FIELDS, DEFAULT)).toEqual(DEFAULT);
  });

  it("parses bare field name (uses default direction)", () => {
    const result = parseSortParam("submissionCloseAt", FIELDS, DEFAULT);
    expect(result).toHaveLength(1);
    expect(result[0]!.field.name).toBe("submissionCloseAt");
    expect(result[0]!.direction).toBe("asc");
  });

  it("parses -field for descending", () => {
    const result = parseSortParam("-submissionCloseAt", FIELDS, DEFAULT);
    expect(result[0]!.direction).toBe("desc");
  });

  it("parses +field for ascending", () => {
    const result = parseSortParam("+title", FIELDS, DEFAULT);
    expect(result[0]!.direction).toBe("asc");
  });

  it("parses multiple comma-separated fields", () => {
    const result = parseSortParam("-submissionCloseAt,title", FIELDS, DEFAULT);
    expect(result).toHaveLength(2);
    expect(result[0]!.field.name).toBe("submissionCloseAt");
    expect(result[0]!.direction).toBe("desc");
    expect(result[1]!.field.name).toBe("title");
    expect(result[1]!.direction).toBe("asc");
  });

  it("trims whitespace around fields", () => {
    const result = parseSortParam(" -submissionCloseAt , title ", FIELDS, DEFAULT);
    expect(result).toHaveLength(2);
    expect(result[0]!.field.name).toBe("submissionCloseAt");
    expect(result[0]!.direction).toBe("desc");
  });

  it("rejects unknown field", () => {
    expect(() => parseSortParam("unknownField", FIELDS, DEFAULT)).toThrow(
      ApiInputError,
    );
    try {
      parseSortParam("unknownField", FIELDS, DEFAULT);
    } catch (e) {
      expect((e as ApiInputError).code).toBe("INVALID_SORT_FIELD");
      expect((e as ApiInputError).status).toBe(400);
    }
  });

  it("rejects empty field name after -", () => {
    expect(() => parseSortParam("-", FIELDS, DEFAULT)).toThrow("INVALID_SORT");
  });

  it("rejects empty field name after +", () => {
    expect(() => parseSortParam("+", FIELDS, DEFAULT)).toThrow("INVALID_SORT");
  });

  it("rejects empty comma-separated segment", () => {
    expect(() =>
      parseSortParam("title,,submissionCloseAt", FIELDS, DEFAULT),
    ).toThrow("INVALID_SORT");
  });

  it("does not mutate the default array", () => {
    const result1 = parseSortParam(null, FIELDS, DEFAULT);
    const result2 = parseSortParam(null, FIELDS, DEFAULT);
    expect(result1).not.toBe(result2); // different array instances
    expect(result1).toEqual(result2);
  });
});

describe("buildOrderByClause", () => {
  it("builds ORDER BY with tie-breaker for ascending", () => {
    const sql = buildOrderByClause(
      [{ field: FIELDS[0]!, direction: "asc" }],
      "id ASC",
    );
    expect(sql).toBe("ORDER BY r.sort_val, id ASC");
  });

  it("builds ORDER BY with DESC for descending", () => {
    const sql = buildOrderByClause(
      [{ field: FIELDS[0]!, direction: "desc" }],
      "id ASC",
    );
    expect(sql).toBe("ORDER BY r.sort_val DESC, id ASC");
  });

  it("builds multi-key ORDER BY", () => {
    const sql = buildOrderByClause(
      [
        { field: FIELDS[0]!, direction: "asc" },
        { field: FIELDS[1]!, direction: "desc" },
      ],
      "id ASC",
    );
    expect(sql).toBe("ORDER BY r.sort_val, d.submission_close_at DESC, id ASC");
  });
});
