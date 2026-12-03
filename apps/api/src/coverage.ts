import type { D1DatabaseLike } from "./env";

export async function readCoverage(db: D1DatabaseLike) {
  const result = await db.prepare(`
    WITH sources AS (
      SELECT id, code, name, base_url, enabled, 1 AS registered FROM source_registry
      WHERE authority IN ('OFFICIAL','OFFICIAL_OPEN_DATA')
      UNION ALL
      SELECT NULL, f.code, f.name, f.base_url, NULL, 0 FROM source_collection_failures f
      WHERE NOT EXISTS (SELECT 1 FROM source_registry s WHERE s.code = f.code)
    ), calls AS (
      SELECT DISTINCT r.source_id, g.id, d.status
      FROM source_records r
      JOIN grant_calls g ON g.id = r.grant_call_id
      JOIN grant_call_versions v ON v.id = g.current_version_id AND v.grant_call_id = g.id
      JOIN grant_search_documents d ON d.grant_call_version_id = v.id
      WHERE r.record_type = 'GRANT_CALL'
    ), counts AS (
      SELECT source_id, COUNT(*) AS indexed,
        SUM(CASE WHEN status IN ('OPEN','PLANNED','ANNOUNCED') THEN 1 ELSE 0 END) AS searchable
      FROM calls GROUP BY source_id
    )
    SELECT s.code, s.name, s.base_url AS url, s.enabled, s.registered,
      COALESCE(c.indexed, 0) AS indexed, COALESCE(c.searchable, 0) AS searchable,
      h.last_checked_at AS checkedAt, h.status AS health,
      CASE WHEN failure.observed_at IS NOT NULL AND
                (run.finished_at IS NULL OR julianday(failure.observed_at) > julianday(run.finished_at))
           THEN failure.observed_at ELSE run.finished_at END AS runAt,
      CASE WHEN failure.observed_at IS NOT NULL AND
                (run.finished_at IS NULL OR julianday(failure.observed_at) > julianday(run.finished_at))
           THEN 'COLLECTION_FAILED' ELSE run.status END AS runStatus,
      evidence.scope AS scope, evidence.record_limit AS recordLimit,
      evidence.records_published AS published, publishedRun.finished_at AS publishedAt
    FROM sources s
    LEFT JOIN source_collection_failures failure ON failure.code = s.code
    LEFT JOIN counts c ON c.source_id = s.id
    LEFT JOIN source_health h ON h.source_id = s.id
    LEFT JOIN source_runs run ON run.id = (
      SELECT id FROM source_runs WHERE source_id = s.id AND finished_at IS NOT NULL AND status <> 'LOCKED'
      ORDER BY julianday(finished_at) DESC, id DESC LIMIT 1
    )
    LEFT JOIN source_runs publishedRun ON publishedRun.id = (
      SELECT id FROM source_runs WHERE source_id = s.id AND finished_at IS NOT NULL
        AND status IN ('COMPLETED', 'PARTIAL_FAILED')
      ORDER BY julianday(finished_at) DESC, id DESC LIMIT 1
    )
    LEFT JOIN source_run_coverage evidence ON evidence.run_id = publishedRun.id
    ORDER BY s.name, s.code
  `).all();
  if (!result.success || !Array.isArray(result.results)) throw new Error("Coverage query failed");
  return { sources: result.results };
}
