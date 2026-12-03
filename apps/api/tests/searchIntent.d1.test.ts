import { expect, it } from "vitest";
import { Miniflare, convertV4MiniflareOptions } from "miniflare";
import { handleRequest } from "../src/index";
import type { D1DatabaseLike, Env } from "../src/env";
import { searchGrants } from "../src/search";

it("requires both the project subject and the action for a compound ontology match", async () => {
  const mf = new Miniflare(convertV4MiniflareOptions({
    name: "search-intent-test", modules: true,
    script: "export default { fetch() { return new Response('ok'); } }",
    d1Databases: { DB: "search-intent-test" },
  }));
  try {
    const db = await mf.getD1Database("DB");
    for (const sql of [
      "CREATE TABLE grant_search_documents (grant_call_version_id TEXT PRIMARY KEY, title TEXT, summary TEXT, status TEXT, submission_close_at TEXT)",
      "CREATE TABLE grant_call_versions (id TEXT PRIMARY KEY, grant_call_id TEXT, official_detail_url TEXT, captured_at TEXT DEFAULT '2026-01-01T00:00:00Z', verification_status TEXT DEFAULT 'VERIFIED')",
      "CREATE TABLE grant_calls (id TEXT PRIMARY KEY, programme_id TEXT, current_version_id TEXT)",
      "CREATE TABLE programmes (id TEXT PRIMARY KEY, provider_id TEXT)",
      "CREATE TABLE providers (id TEXT PRIMARY KEY, name TEXT)",
      "CREATE VIRTUAL TABLE grant_search_fts USING fts5(grant_call_version_id UNINDEXED, title, summary, supported_activities, eligible_costs, keywords)",
      "INSERT INTO providers VALUES ('p', 'Test')",
      "INSERT INTO programmes VALUES ('pr', 'p')",
    ]) await db.prepare(sql).run();

    for (const [id, title, summary] of [
      ["pool", "Obnova plaveckých areálů", "Obnova koupaliště"],
      ["school", "Modernizace školního vybavení", "Vzdělávání a vybavení"],
      ["mining", "Obnova území po těžbě", ""],
      ["gas", "Obnovitelné zdroje energie – výroba biometanu", ""],
      ["flood", "Přírodě blízká protipovodňová opatření", ""],
      ["cycle", "Infrastruktura pro cyklistickou dopravu", ""],
      ["road", "Silniční doprava a infrastruktura dobíjení nákladních vozidel", "Obec chce postavit stanici"],
      ["factory", "Modernizovat vybavení továrny", "Výroba stavebních hmot"],
      ["training", "Školení interkulturních dovedností", "Mezi žadatele patří vysoké školy"],
    ]) {
      await db.prepare("INSERT INTO grant_calls VALUES (?, 'pr', ?)").bind(id, id).run();
      await db.prepare("INSERT INTO grant_call_versions (id, grant_call_id) VALUES (?, ?)").bind(id, id).run();
      await db.prepare("INSERT INTO grant_search_documents VALUES (?, ?, ?, 'OPEN', NULL)").bind(id, title, summary).run();
      await db.prepare("INSERT INTO grant_search_fts(grant_call_version_id,title,summary) VALUES (?, ?, ?)").bind(id, title, summary).run();
    }
    const catalog = db as unknown as D1DatabaseLike;
    for (const sort of [null, "DEADLINE", "DEADLINE_LATEST"]) {
      for (const [intent, id] of [
        ["Obec chce obnovit koupaliště", "pool"],
        ["Škola chce modernizovat vybavení", "school"],
      ]) {
        const response = await searchGrants(catalog, intent, 20, null, null, null, null, null, sort);
        expect(response.intent).toBe(intent);
        expect(response.results.map((r) => [r.grantCallId, r.matchKind])).toEqual([[id, "ONTOLOGY"]]);
        expect(response.facets?.status.OPEN).toBe(1);
        expect(response.results[0].matchedExcerpt).toMatch(id === "pool" ? /obnova/i : /vybavení/i);
      }
    }
    // A funding-request introduction need not occur verbatim on the grant record.
    const request = await searchGrants(catalog, "Hledám podporu na biometan");
    expect(request.results[0].matchedExcerpt).toBe("Obnovitelné zdroje energie – výroba biometanu");
    expect(request.intent).toBe("Hledám podporu na biometan");
    expect(request.results.map((r) => [r.grantCallId, r.matchKind])).toEqual([["gas", "DIRECT"]]);

    const env: Env = { DB: catalog, ENVIRONMENT: "local", RAW: { head: async () => null }, SEARCH: { describe: async () => ({}) } };
    for (const [intent, ids] of [
      ["Obec chce vybudovat protipovodňová opatření", ["flood"]],
      ["Jsme obec a chceme vybudovat protipovodňová opatření", ["flood"]],
      ["Naše obec plánuje vybudovat protipovodňová opatření", ["flood"]],
      ["Firma chce vyrábět biometan", ["gas"]],
      ["Škola chce vyrábět biometan", ["gas"]],
      ["Firma chce vyrábět papír", []],
      ["Obec chce postavit cyklostezku", ["cycle"]],
      ["cyklistická doprava", ["cycle"]],
      ["Spolek chce rekonstruovat tenisové kurty", []],
      ["Obec chce obnovit koupaliště", ["pool"]],
      ["Škola chce modernizovat vybavení", ["school"]],
      ["Firma hledá podporu na energetické úspory", []],
      ["Občan hledá podporu na rekonstrukci bydlení", []],
    ] as const) {
      const http = await handleRequest(new Request("https://example.test/search?" + new URLSearchParams({ intent })), env);
      expect(http.status).toBe(200);
      const body = await http.json() as { intent: string; results: Array<{ grantCallId: string }> };
      expect(body.intent).toBe(intent);
      expect(body.results.map((r) => r.grantCallId), intent).toEqual(ids);
    }

    // A user can still search solely by activity.
    const action = await searchGrants(catalog, "obnova");
    expect(action.results.some((result) => result.grantCallId === "mining")).toBe(true);
  } finally {
    await mf.dispose();
  }
});
