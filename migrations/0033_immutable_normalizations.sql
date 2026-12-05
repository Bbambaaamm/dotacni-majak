-- A single official response can have several immutable interpretations.
ALTER TABLE grant_call_versions ADD COLUMN normalization_key TEXT NOT NULL DEFAULT 'legacy';
DROP INDEX idx_grant_versions_call_content;
CREATE UNIQUE INDEX idx_grant_versions_normalization
ON grant_call_versions(grant_call_id, content_hash, normalization_key)
WHERE content_hash IS NOT NULL;

CREATE TABLE grant_version_publications (
  version_id TEXT PRIMARY KEY NOT NULL REFERENCES grant_call_versions(id) ON DELETE RESTRICT,
  previous_version_id TEXT REFERENCES grant_call_versions(id) ON DELETE RESTRICT,
  source_run_id TEXT REFERENCES source_runs(id) ON DELETE RESTRICT,
  reason TEXT NOT NULL CHECK (reason IN ('LEGACY_UNKNOWN', 'INITIAL', 'SOURCE_CHANGED', 'NORMALIZATION_CORRECTED')),
  normalized_payload_json TEXT CHECK (
    (reason='LEGACY_UNKNOWN' AND normalized_payload_json IS NULL) OR
    (reason<>'LEGACY_UNKNOWN' AND normalized_payload_json IS NOT NULL AND json_valid(normalized_payload_json))
  )
);

-- Legacy staging is mutable even when its state is PUBLISHED. The projection
-- omits some normalization inputs. Neither can prove a historical payload.
-- Freeze the old public identities and keep their archived input unknown.
INSERT INTO grant_version_publications (version_id, reason)
SELECT id, 'LEGACY_UNKNOWN' FROM grant_call_versions;

CREATE TRIGGER immutable_published_grant_version BEFORE UPDATE ON grant_call_versions
WHEN EXISTS (SELECT 1 FROM grant_version_publications WHERE version_id=OLD.id)
BEGIN
  SELECT RAISE(ABORT, 'published grant version is immutable');
END;

CREATE TRIGGER immutable_grant_publication BEFORE UPDATE ON grant_version_publications
BEGIN
  SELECT RAISE(ABORT, 'grant publication is immutable');
END;
CREATE TRIGGER keep_grant_publication BEFORE DELETE ON grant_version_publications
BEGIN
  SELECT RAISE(ABORT, 'grant publication is immutable');
END;
CREATE TRIGGER preserve_grant_publication_identity BEFORE INSERT ON grant_version_publications
WHEN EXISTS (SELECT 1 FROM grant_version_publications WHERE version_id=NEW.version_id)
BEGIN
  SELECT RAISE(ABORT, 'grant publication already exists');
END;
