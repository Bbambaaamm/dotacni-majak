-- Optional evidence about the scope of a published import. No backfill: the
-- previous catalogue size cannot establish which retrieval limit was used.
CREATE TABLE source_run_coverage (
  run_id TEXT PRIMARY KEY NOT NULL REFERENCES source_runs(id) ON DELETE CASCADE,
  scope TEXT NOT NULL CHECK (scope IN ('PUBLIC_LISTING', 'SOURCE_QUERY')),
  record_limit INTEGER CHECK (record_limit IS NULL OR record_limit > 0),
  records_published INTEGER NOT NULL CHECK (
    records_published > 0 AND (record_limit IS NULL OR records_published <= record_limit)
  )
);
