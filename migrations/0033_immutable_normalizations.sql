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
  reason TEXT NOT NULL CHECK (reason IN ('LEGACY_STAGING', 'INITIAL', 'SOURCE_CHANGED', 'NORMALIZATION_CORRECTED')),
  normalized_payload_json TEXT NOT NULL CHECK (json_valid(normalized_payload_json))
);

-- Only preserve the old staging snapshot when it points at the matching
-- published call/version/RAW. Old versions without that binding remain
-- addressable; their original normalized input is unknown.
INSERT INTO grant_version_publications (version_id, reason, normalized_payload_json)
SELECT v.id, 'LEGACY_STAGING', json_remove(s.payload_json, '$.captured_at')
FROM grant_call_versions v
JOIN canonical_staging_items s ON s.published_entity_id=v.id AND s.canonical_identity=v.grant_call_id
  AND s.content_hash=v.content_hash AND s.state='PUBLISHED' AND s.entity_type='GRANT_CALL'
WHERE json_extract(s.payload_json, '$.title') IS v.title
  AND json_extract(s.payload_json, '$.summary') IS v.summary
  AND json_extract(s.payload_json, '$.status') IS v.status
  AND json_extract(s.payload_json, '$.published_at') IS v.published_at
  AND json_extract(s.payload_json, '$.submission_open_at') IS v.submission_open_at
  AND json_extract(s.payload_json, '$.submission_close_at') IS v.submission_close_at
  AND json_extract(s.payload_json, '$.application_url') IS v.application_url
  AND json_extract(s.payload_json, '$.official_detail_url') IS v.official_detail_url
  AND json_extract(s.payload_json, '$.currency_code') IS v.currency_code
  AND json_extract(s.payload_json, '$.normalization_version') IS v.normalization_version
  AND json_extract(s.payload_json, '$.verification_status') IS v.verification_status
  AND NOT EXISTS (
    SELECT 1 FROM json_each(s.payload_json, '$.evidence') item
    WHERE NOT EXISTS (
      SELECT 1 FROM field_evidence fe
      WHERE fe.entity_type='GRANT_CALL_VERSION' AND fe.entity_id=v.id
        AND fe.field_path=json_extract(item.value, '$.field_path')
        AND fe.document_version_id=json_extract(item.value, '$.document_version_id')
        AND fe.document_section_id IS json_extract(item.value, '$.document_section_id')
        AND fe.page_from IS json_extract(item.value, '$.page_from')
        AND fe.page_to IS json_extract(item.value, '$.page_to')
        AND fe.evidence_text IS json_extract(item.value, '$.evidence_text')
        AND fe.verification_status IS json_extract(item.value, '$.verification_status')
    )
  )
  AND (SELECT COUNT(*) FROM canonical_staging_items other WHERE other.published_entity_id=v.id AND other.state='PUBLISHED')=1;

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
