import { afterEach, expect, it } from "vitest";
import { Miniflare, convertV4MiniflareOptions } from "miniflare";
import type { Env } from "../src/env";
import { handleRequest } from "../src/index";

let mf: Miniflare | undefined;
afterEach(async () => { await mf?.dispose(); });

it("reports real registry, current call counts and distinct publication and health observations", async () => {
  mf = new Miniflare(convertV4MiniflareOptions({
    name: "coverage-test", modules: true, script: "export default { fetch() { return new Response('ok'); } }",
    d1Databases: { DB: "coverage-test" },
  }));
  const db = await mf.getD1Database("DB");
  const env = { DB: db } as unknown as Env;
  const read = () => handleRequest(new Request("https://example.test/coverage"), env);
  expect((await read()).status).toBe(503);
  expect((await handleRequest(new Request("https://example.test/coverage", { method: "POST" }), env)).status).toBe(405);
  for (const sql of [
    "CREATE TABLE source_registry (id TEXT PRIMARY KEY, code TEXT, name TEXT, base_url TEXT, enabled INTEGER, authority TEXT)",
    "CREATE TABLE source_runs (id TEXT PRIMARY KEY, source_id TEXT, finished_at TEXT, status TEXT)",
    "CREATE TABLE source_collection_failures (code TEXT PRIMARY KEY, name TEXT, base_url TEXT, observed_at TEXT)",
    "CREATE TABLE source_run_coverage (run_id TEXT PRIMARY KEY, scope TEXT, record_limit INTEGER, records_published INTEGER)",
    "CREATE TABLE source_health (source_id TEXT, last_checked_at TEXT, status TEXT)",
    "CREATE TABLE source_records (source_id TEXT, grant_call_id TEXT, record_type TEXT)",
    "CREATE TABLE grant_calls (id TEXT PRIMARY KEY, current_version_id TEXT)",
    "CREATE TABLE grant_call_versions (id TEXT PRIMARY KEY, grant_call_id TEXT)",
    "CREATE TABLE grant_search_documents (grant_call_version_id TEXT PRIMARY KEY, status TEXT)",
  ]) await db.prepare(sql).run();
  expect(await (await read()).json()).toEqual({ sources: [] });
  for (const sql of [
    "INSERT INTO source_registry VALUES ('a','A','First','https://example.test/',1,'OFFICIAL'),('b','B','Other','https://other.test/',0,'OFFICIAL_OPEN_DATA'),('c','C','Secondary','https://secondary.test/',1,'SECONDARY')",
    "INSERT INTO grant_calls VALUES ('call','new'),('closed','archived'),('corrupt','new')",
    "INSERT INTO grant_call_versions VALUES ('new','call'),('old','call'),('archived','closed')",
    "INSERT INTO grant_search_documents VALUES ('old','OPEN'),('new','PLANNED'),('archived','CLOSED')",
    "INSERT INTO source_records VALUES ('a','call','GRANT_CALL'),('a','call','GRANT_CALL'),('a','closed','GRANT_CALL'),('a','corrupt','GRANT_CALL'),('b','call','HISTORICAL_AWARD')",
    "INSERT INTO source_runs VALUES ('p','a','2026-10-10T09:30:00+02:00','COMPLETED'),('f','a','2026-10-10T08:01:00Z','FAILED'),('l','a','2026-10-11T00:00:00Z','LOCKED')",
    "INSERT INTO source_run_coverage VALUES ('p','PUBLIC_LISTING',5,2)",
    "INSERT INTO source_health VALUES ('a','2026-10-09T08:00:00Z','HEALTHY')",
  ]) await db.prepare(sql).run();
  const response = await read();
  expect(response.status).toBe(200);
  expect(await response.json()).toMatchObject({ sources: [
    { code: "A", indexed: 2, searchable: 1, runStatus: "FAILED", runAt: "2026-10-10T08:01:00Z", checkedAt: "2026-10-09T08:00:00Z", health: "HEALTHY", scope: "PUBLIC_LISTING", recordLimit: 5, published: 2 },
    { code: "B", indexed: 0, searchable: 0, runStatus: null, runAt: null, checkedAt: null, health: null, scope: null, published: null },
  ] });
  await db.prepare("INSERT INTO source_collection_failures VALUES ('N','Unavailable','https://unavailable.test/','2026-10-11T00:00:00Z'),('A','First','https://example.test/','2026-10-11T10:00:00Z')").run();
  expect(await (await read()).json()).toMatchObject({sources: [
    { code: "A", indexed: 2, scope: "PUBLIC_LISTING", runStatus: "COLLECTION_FAILED", registered: 1 },
    { code: "B", indexed: 0 },
    { code: "N", indexed: 0, published: null, runStatus: "COLLECTION_FAILED", registered: 0, health: null },
  ]});
  // An import without scope evidence must not inherit an older limit.
  await db.prepare("INSERT INTO source_runs VALUES ('legacy','a','2026-10-12T08:01:00Z','COMPLETED')").run();
  expect(await (await read()).json()).toMatchObject({sources: [
    { code: "A", scope: null, recordLimit: null, published: null },
    { code: "B", scope: null },
    { code: "N", scope: null },
  ]});
});
