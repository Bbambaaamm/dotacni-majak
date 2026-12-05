import { describe, expect, it } from "vitest";

import { grantCallIdFromWebPath, normalizePath, resolveRoute, routes } from "./routes";

describe("route foundation", () => {
  it("normalizes duplicate and trailing slashes", () => {
    expect(normalizePath("//projekty///")).toBe("/projekty");
  });

  it("shows only the phase-one search journey in the main navigation", () => {
    expect(routes.map(route => route.id)).toEqual(["home", "search", "how-it-works", "coverage"]);
    for (const id of ["projects", "profile", "compare", "export-summary"]) {
      expect(routes.some(route => route.id === id)).toBe(false);
    }
  });

  it("resolves known route", () => {
    expect(resolveRoute("/hledat")).toMatchObject({ id: "search", label: "Najít podporu" });
    expect(resolveRoute("/profil").id).toBe("profile");
  });

  it("resolves dynamic grant detail route and decodes canonical id", () => {
    const path = "/dotace/grant%3Ansa%3A16-2026";
    expect(resolveRoute(path)).toMatchObject({ id: "grant-detail", label: "Detail podpory" });
    expect(grantCallIdFromWebPath(path)).toBe("grant:nsa:16-2026");
    expect(grantCallIdFromWebPath("/dotace/%E0%A4%A")).toBeNull();
  });

  it("resolves public changelog route", () => {
    expect(resolveRoute("/changelog").id).toBe("changelog");
  });

  it("resolves export route", () => {
    expect(resolveRoute("/export/regiony-2026").id).toBe("export-summary");
  });

  it("resolves only well-shaped read-only share routes", () => {
    expect(resolveRoute("/s/" + "A".repeat(43)).id).toBe("shared-project");
    expect(resolveRoute("/s/tiny").id).toBe("not-found");
  });

  it("does not silently redirect unknown route to home", () => {
    expect(resolveRoute("/neexistuje").id).toBe("not-found");
  });
});
