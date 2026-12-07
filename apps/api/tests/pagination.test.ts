import { describe, expect, it } from "vitest";

import { ApiInputError } from "../src/projectAccess";
import {
  encodeCursor,
  decodeCursor,
  parsePaginationInput,
} from "../src/pagination";

describe("encodeCursor / decodeCursor", () => {
  it("round-trips two-part values", () => {
    const cursor = encodeCursor(["2026-09-20T10:00:00Z", "row-1"]);
    const [a, b] = decodeCursor(cursor, 2);
    expect(a).toBe("2026-09-20T10:00:00Z");
    expect(b).toBe("row-1");
  });

  it("round-trips three-part values", () => {
    const cursor = encodeCursor(["0", "-2.5", "v-swim"]);
    const parts = decodeCursor(cursor, 3);
    expect(parts).toEqual(["0", "-2.5", "v-swim"]);
  });

  it("round-trips numeric values", () => {
    const cursor = encodeCursor([42, "abc"]);
    const parts = decodeCursor(cursor, 2);
    expect(parts).toEqual(["42", "abc"]);
  });

  it("throws INVALID_CURSOR for wrong part count", () => {
    const cursor = encodeCursor(["a", "b"]);
    expect(() => decodeCursor(cursor, 3)).toThrow(ApiInputError);
    try {
      decodeCursor(cursor, 3);
    } catch (e) {
      expect((e as ApiInputError).code).toBe("INVALID_CURSOR");
      expect((e as ApiInputError).status).toBe(400);
    }
  });

  it("throws INVALID_CURSOR for empty parts", () => {
    const cursor = encodeCursor(["a", ""]);
    expect(() => decodeCursor(cursor, 2)).toThrow("INVALID_CURSOR");
  });

  it("throws INVALID_CURSOR for invalid base64", () => {
    expect(() => decodeCursor("!!!not-base64!!!", 2)).toThrow("INVALID_CURSOR");
  });

  it("throws INVALID_CURSOR for expectedParts < 1", () => {
    expect(() => decodeCursor("abc", 0)).toThrow("INVALID_CURSOR");
  });

  it("produces opaque cursor strings", () => {
    const cursor = encodeCursor(["0", "-2.5", "v-swim"]);
    // The cursor must not contain raw values
    expect(cursor).not.toContain("v-swim");
    expect(cursor).not.toContain("-2.5");
    // Should be valid base64url (only base64url chars)
    expect(cursor).toMatch(/^[A-Za-z0-9_-]+$/);
  });
});

describe("parsePaginationInput", () => {
  const defaults = { defaultLimit: 20, maxLimit: 50 };

  it("applies defaults when no params", () => {
    const input = parsePaginationInput(
      new URL("https://example.test/x"),
      defaults,
    );
    expect(input.limit).toBe(20);
    expect(input.after).toBeNull();
    expect(input.before).toBeNull();
  });

  it("parses limit and after cursor", () => {
    const input = parsePaginationInput(
      new URL("https://example.test/x?limit=10&after=abc"),
      defaults,
    );
    expect(input.limit).toBe(10);
    expect(input.after).toBe("abc");
  });

  it("parses before cursor", () => {
    const input = parsePaginationInput(
      new URL("https://example.test/x?before=abc"),
      defaults,
    );
    expect(input.after).toBeNull();
    expect(input.before).toBe("abc");
  });

  it("clamps limit to maxLimit", () => {
    const input = parsePaginationInput(
      new URL("https://example.test/x?limit=999"),
      defaults,
    );
    expect(input.limit).toBe(50);
  });

  it("clamps limit above maxLimit to maxLimit", () => {
    const input = parsePaginationInput(
      new URL("https://example.test/x?limit=100&limit=200"),
      defaults,
    );
    expect(input.limit).toBe(50);
  });

  it("rejects limit of 0", () => {
    expect(() =>
      parsePaginationInput(new URL("https://example.test/x?limit=0"), defaults),
    ).toThrow(ApiInputError);
    try {
      parsePaginationInput(
        new URL("https://example.test/x?limit=0"),
        defaults,
      );
    } catch (e) {
      expect((e as ApiInputError).code).toBe("INVALID_LIMIT");
      expect((e as ApiInputError).status).toBe(400);
    }
  });

  it("rejects negative limit", () => {
    expect(() =>
      parsePaginationInput(new URL("https://example.test/x?limit=-1"), defaults),
    ).toThrow("INVALID_LIMIT");
  });

  it("rejects non-numeric limit", () => {
    expect(() =>
      parsePaginationInput(
        new URL("https://example.test/x?limit=abc"),
        defaults,
      ),
    ).toThrow("INVALID_LIMIT");
  });

  it("rejects mutually exclusive after and before", () => {
    expect(() =>
      parsePaginationInput(
        new URL("https://example.test/x?after=a&before=b"),
        defaults,
      ),
    ).toThrow(ApiInputError);
    try {
      parsePaginationInput(
        new URL("https://example.test/x?after=a&before=b"),
        defaults,
      );
    } catch (e) {
      expect((e as ApiInputError).code).toBe("MUTUALLY_EXCLUSIVE_CURSORS");
      expect((e as ApiInputError).status).toBe(400);
    }
  });
});
