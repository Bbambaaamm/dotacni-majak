-- A download/parse failure before publication has no source_run and may
-- precede the first registry row. Keep its latest observation separately.
CREATE TABLE source_collection_failures (
  code TEXT PRIMARY KEY NOT NULL,
  name TEXT NOT NULL,
  base_url TEXT NOT NULL,
  observed_at TEXT NOT NULL
);
