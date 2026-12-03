// @ts-nocheck -- Miniflare D1 fixture follows the existing API integration-test convention.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { Miniflare, convertV4MiniflareOptions } from "miniflare";

import type { D1DatabaseLike, Env } from "../src/env";
import { getGrantDetail } from "../src/grantDetail";
import { handleRequest } from "../src/index";

let mf: Miniflare | undefined;
afterEach(async () => { await mf?.dispose(); mf = undefined; });

async function fixture() {
  mf = new Miniflare(convertV4MiniflareOptions({
    name: "grant-detail-identity-test", modules: true,
    script: "export default { fetch() { return new Response('ok'); } }",
    d1Databases: { DB: "grant-detail-identity-test" },
  }));
  const db = await mf.getD1Database("DB");
  const migrations = resolve(import.meta.dirname, "../../../migrations");
  for (const file of ["0001_core_identity.sql", "0002_documents_provenance.sql",
    "0003_funding_projects_changes.sql", "0006_eligibility_rules.sql", "0007_applicant_profiles.sql",
    "0014_funding_instrument_type.sql", "0023_geography_applicant_rules.sql"]) {
    const sql = readFileSync(resolve(migrations, file), "utf8")
      .replace(/^\s*--[^\n]*$/gm, "").replace(/^PRAGMA foreign_keys = ON;\s*/gm, "").replace(/\r?\n/g, " ");
    for (const part of sql.split(";").map((value) => value.trim()).filter(Boolean)) {
      await db.prepare(part).run();
    }
  }
  for (const statement of [
    "INSERT INTO providers(id,name,provider_type) VALUES ('provider','Provider','NATIONAL')",
    "INSERT INTO programmes(id,provider_id,name,funding_origin) VALUES ('programme','provider','Programme','CZ_NATIONAL')",
    "INSERT INTO grant_calls(id,programme_id,canonical_slug,current_status,current_title,first_seen_at,created_at,updated_at) VALUES ('call-a','programme','call-a','OPEN','A','2026','2026','2026')",
    "INSERT INTO grant_calls(id,programme_id,canonical_slug,current_status,current_title,first_seen_at,created_at,updated_at) VALUES ('call-b','programme','call-b','OPEN','B','2026','2026','2026')",
    "INSERT INTO grant_call_versions(id,grant_call_id,version_number,captured_at,title,status,verification_status,created_at) VALUES ('version-a','call-a',1,'2026','A','OPEN','VERIFIED','2026')",
    "INSERT INTO grant_call_versions(id,grant_call_id,version_number,captured_at,title,status,verification_status,created_at) VALUES ('version-b','call-b',1,'2026','B','OPEN','VERIFIED','2026')",
    "UPDATE grant_calls SET current_version_id='version-a' WHERE id='call-a'",
    "UPDATE grant_calls SET current_version_id='version-b' WHERE id='call-b'",
  ]) await db.prepare(statement).run();
  const database = db as unknown as D1DatabaseLike;
  const env: Env = { DB: database, ENVIRONMENT: "local",
    RAW: { head: async () => null }, SEARCH: { describe: async () => ({}) } };
  return { db, database, env };
}

describe("grant detail current-version identity on real D1", () => {
  it("returns current official applicant quotes and the direction and scope of evidenced geographic rules", async () => {
    const { db, database } = await fixture();
    for (const statement of [
      "INSERT INTO source_registry(id,code,name,base_url,adapter_key,authority,retrieval_mode,refresh_minutes) VALUES ('s','S','Source','https://source.example','test','OFFICIAL','HTML',60)",
      "INSERT INTO source_documents(id,source_id,document_type,source_url,first_seen_at) VALUES ('doc','s','CALL_DOCUMENT','https://source.example/terms','2026')",
      "INSERT INTO document_versions(id,source_document_id,sha256,retrieved_at,mime_type,object_key,extraction_status) VALUES ('dv','doc','hash','2026','text/html','raw','EXTRACTED')",
      "INSERT INTO geographies(id,geography_type,name,country_code) VALUES ('g','REGION','Plzeňský kraj','CZ')",
    ]) await db.prepare(statement).run();
    const evidence = db.prepare(`INSERT INTO field_evidence(id,entity_type,entity_id,field_path,document_version_id,evidence_text,verification_status,created_at)
      VALUES (?,'GRANT_CALL_VERSION',?,?,'dv',?,'AUTO_EXTRACTED','2026')`);
    await evidence.bind("a", "version-a", "/eligibility/applicant.type", "Školy kromě soukromých škol").run();
    await evidence.bind("b", "version-b", "/eligibility/applicant.type", "Jiná výzva").run();
    await evidence.bind("geo", "version-a", "/geographies", "Výluka místa realizace").run();
    const geography = db.prepare(`INSERT INTO grant_geographies(id,grant_call_version_id,geography_id,mode,applies_to,include_descendants,evidence_id)
      VALUES (?,'version-a','g',?,?,0,?)`);
    await geography.bind("exclude", "EXCLUDE", "PROJECT_LOCATION", "geo").run();
    await geography.bind("cross-version", "INCLUDE", "APPLICANT_SEAT", "b").run();
    await geography.bind("undocumented", "INCLUDE", "BOTH", null).run();
    const detail = await getGrantDetail(database, "call-a");
    expect(detail?.applicantTypeEvidence).toEqual([{ id: "a", text: "Školy kromě soukromých škol", sourceUrl: "https://source.example/terms", verificationStatus: "AUTO_EXTRACTED" }]);
    expect(detail?.geographyRules).toEqual([{ id: "exclude", name: "Plzeňský kraj", mode: "EXCLUDE", appliesTo: "PROJECT_LOCATION", includeDescendants: false, sourceUrl: "https://source.example/terms", verificationStatus: "AUTO_EXTRACTED" }]);
    await db.prepare("UPDATE source_registry SET authority='SECONDARY' WHERE id='s'").run();
    const secondary = await getGrantDetail(database, "call-a");
    expect(secondary?.applicantTypeEvidence).toEqual([]);
    expect(secondary?.geographyRules).toEqual([]);
  });

  it("isolates official current-version document references from the 100 recent generic evidence rows", async () => {
    const { db, database } = await fixture();
    for (const statement of [
      "INSERT INTO source_registry(id,code,name,base_url,adapter_key,authority,retrieval_mode,refresh_minutes) VALUES ('s','S','Source','https://source.example','test','OFFICIAL','HTML',60)",
      "UPDATE grant_call_versions SET content_hash='current-body' WHERE id='version-a'",
      "INSERT INTO source_records(id,source_id,external_id,canonical_url,record_type,grant_call_id,first_seen_at,last_seen_at) VALUES ('r','s','r','https://source.example/call-a','GRANT_CALL','call-a','2026','2026')",
    ]) await db.prepare(statement).run();
    const document = db.prepare("INSERT INTO source_documents(id,source_id,grant_call_id,document_type,source_url,first_seen_at) VALUES (?,'s',?,'OTHER',?,'2026')");
    const version = db.prepare("INSERT INTO document_versions(id,source_document_id,sha256,retrieved_at,mime_type,object_key,extraction_status) VALUES (?,?,?,'2026','text/html',?,'EXTRACTED')");
    const manifest = db.prepare("INSERT INTO field_evidence(id,entity_type,entity_id,field_path,document_version_id,evidence_text,verification_status,created_at) VALUES (?,'GRANT_CALL_VERSION',?,'/documents/references',?,?,'AUTO_EXTRACTED','2026-01-01')");
    for (const [id, owner, path, digest, entity] of [
      ["own", null, "call-a", "current-body", "version-a"],
      ["foreign", "call-b", "call-b", "current-body", "version-a"],
      ["unbound", null, "unknown", "current-body", "version-a"],
      ["stale", null, "call-a", "old-body", "version-a"],
      ["other-version", "call-a", "old-version", "current-body", "version-b"],
    ]) {
      await document.bind(id, owner, "https://source.example/" + path).run();
      await version.bind("dv-" + id, id, digest, "raw/" + id).run();
      await manifest.bind("fe-" + id, entity, "dv-" + id, JSON.stringify([{title:id, url:"https://source.example/" + id + ".pdf"}])).run();
    }
    await db.prepare(`WITH RECURSIVE seq(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM seq WHERE n<105)
      INSERT INTO field_evidence(id,entity_type,entity_id,field_path,document_version_id,evidence_text,verification_status,created_at)
      SELECT 'other-'||n,'GRANT_CALL_VERSION','version-a','/summary','dv-own','notes','AUTO_EXTRACTED','2026-02-01' FROM seq`).run();

    const detail = await getGrantDetail(database, "call-a");
    expect(detail.evidence).toHaveLength(100);
    expect(detail.evidence.every(row => row.fieldPath === "/summary")).toBe(true);
    expect(detail.documentReferenceEvidence).toEqual([{
      evidenceText: JSON.stringify([{title:"own", url:"https://source.example/own.pdf"}]),
      sourceUrl: "https://source.example/call-a",
    }]);
    await db.prepare("UPDATE source_registry SET authority='SECONDARY' WHERE id='s'").run();
    expect((await getGrantDetail(database, "call-a")).documentReferenceEvidence).toEqual([]);
  });

  it("retains submission dates from the version when only a non-application deadline is normalized", async () => {
    const { db, database, env } = await fixture();
    await db.prepare("UPDATE grant_call_versions SET submission_open_at='2027-01-01T08:00:00Z', submission_close_at='2027-02-01T17:00:00Z' WHERE id='version-a'").run();
    await db.prepare("INSERT INTO grant_deadlines(id,grant_call_version_id,deadline_type,ends_at) VALUES ('project-finish','version-a','PROJECT_FINISH','2028-01-01T00:00:00Z')").run();
    const detail = await getGrantDetail(database, "call-a");
    expect(detail?.deadlines).toEqual([
      expect.objectContaining({ id: "project-finish", type: "PROJECT_FINISH" }),
      expect.objectContaining({ type: "APPLICATION_WINDOW", startsAt: "2027-01-01T08:00:00Z", endsAt: "2027-02-01T17:00:00Z", evidenceId: null }),
    ]);
    const response = await handleRequest(new Request("https://example.test/grants/call-a"), env);
    expect(response.status).toBe(200);
    expect((await response.json()).deadlines).toEqual(detail?.deadlines);

    await db.prepare("INSERT INTO grant_deadlines(id,grant_call_version_id,deadline_type,ends_at) VALUES ('application-close','version-a','APPLICATION_CLOSE','2027-02-01T17:00:00Z')").run();
    const normalized = await getGrantDetail(database, "call-a");
    expect(normalized?.deadlines).toEqual([
      expect.objectContaining({ id: "application-close", type: "APPLICATION_CLOSE", endsAt: "2027-02-01T17:00:00Z" }),
      expect.objectContaining({ id: "project-finish", type: "PROJECT_FINISH" }),
      expect.objectContaining({ id: "version-a:submission-open", type: "APPLICATION_OPEN", startsAt: "2027-01-01T08:00:00Z", endsAt: null, timezone: null, evidenceId: null }),
    ]);
    const partialResponse = await handleRequest(new Request("https://example.test/grants/call-a"), env);
    expect(partialResponse.status).toBe(200);
    expect((await partialResponse.json()).deadlines).toEqual(normalized?.deadlines);

    await db.prepare("DELETE FROM grant_deadlines WHERE id='application-close'").run();
    await db.prepare("INSERT INTO grant_deadlines(id,grant_call_version_id,deadline_type,starts_at) VALUES ('application-open','version-a','APPLICATION_OPEN','2027-01-01T08:00:00Z')").run();
    expect((await getGrantDetail(database, "call-a"))?.deadlines).toEqual([
      expect.objectContaining({ id: "application-open", type: "APPLICATION_OPEN" }),
      expect.objectContaining({ id: "project-finish", type: "PROJECT_FINISH" }),
      expect.objectContaining({ id: "version-a:submission-close", type: "APPLICATION_CLOSE", startsAt: null, endsAt: "2027-02-01T17:00:00Z", evidenceId: null }),
    ]);
    await db.prepare("INSERT INTO grant_deadlines(id,grant_call_version_id,deadline_type,ends_at) VALUES ('application-close','version-a','APPLICATION_CLOSE','2027-02-01T17:00:00Z')").run();
    expect((await getGrantDetail(database, "call-a"))?.deadlines.map((deadline) => deadline.id)).toEqual(["application-open", "application-close", "project-finish"]);
  });

  it("serves its own current version, but never attributes another call's version to it", async () => {
    const { db, database, env } = await fixture();
    expect((await getGrantDetail(database, "call-a"))?.title).toBe("A");
    await db.prepare("UPDATE grant_calls SET current_version_id='version-b' WHERE id='call-a'").run();
    expect(await getGrantDetail(database, "call-a")).toBeNull();
    const response = await handleRequest(new Request("https://example.test/grants/call-a"), env);
    expect(response.status).toBe(404);
    expect(await response.json()).toEqual({ error: "GRANT_NOT_FOUND" });
    expect((await getGrantDetail(database, "call-b"))?.title).toBe("B");
  });
});
