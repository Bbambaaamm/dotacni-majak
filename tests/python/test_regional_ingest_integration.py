import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipelines" / "ingestion" / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from dotacni_majak_ingestion.regional_normalizer import RegionalNormalizer
from dotacni_majak_ingestion.regional_sources import get_regional_source
from dotacni_majak_ingestion.snapshot import LocalRawSnapshotStore
from dotacni_majak_source_sdk import DiscoveryItem, NativeRecord
from local_trusted_publish import publish_grants_to_local_d1

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


class RegionalIngestIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.persist = self.root / "wrangler"
        self.persist.mkdir()
        self.database = self.persist / "state.sqlite"
        connection = sqlite3.connect(self.database)
        try:
            for migration in sorted((ROOT / "migrations").glob("*.sql")):
                connection.executescript(migration.read_text(encoding="utf-8"))
        finally:
            connection.close()
        self.raw = LocalRawSnapshotStore(self.root / "raw")

    def tearDown(self):
        self.temp.cleanup()

    def _grant(self, external_id: str, title: str, allocation: int = 1_000_000_000):
        snapshot = self.raw.put(
            source_code="LBK",
            source_url=f"https://example.test/call/{external_id}",
            content=f"<html><body>{title}</body></html>".encode("utf-8"),
            mime_type="text/html",
            retrieved_at=NOW,
        )
        record = NativeRecord(
            source_code="LBK",
            external_id=external_id,
            detail_url=f"https://example.test/call/{external_id}",
            native_title=title,
            native_status="OPEN",
            raw_fields={
                "category": "Krajské dotace",
                "summaryText": title,
                "submissionOpenAt": "2026-12-01T00:00:00+00:00",
                "submissionCloseAt": "2027-01-15T23:59:59+00:00",
                "totalAllocationMinor": allocation,
            },
            snapshot_ids=[snapshot.snapshot_id],
        )
        source = get_regional_source("LBK")
        normalizer = RegionalNormalizer(
            mapping=source.mapping,
            allowed_hosts=("example.test",),
        )
        item = DiscoveryItem(
            external_id=external_id,
            detail_url=record.detail_url,
            title_hint=title,
        )
        return normalizer.normalize(item, record, NOW)

    def test_regional_grant_publishes_search_and_is_idempotent(self):
        grant = self._grant("LBK-1", "Obnova sportoviště")
        summary = publish_grants_to_local_d1(
            [grant],
            raw_dir=self.root / "raw",
            persist_root=self.persist,
            adapter_version="regional-test-1",
            now=NOW,
            discovered_count=1,
            discovery_total=1,
            collection_error_count=0,
            coverage_scope="PUBLIC_LISTING",
            coverage_limit=1,
        )
        self.assertEqual(summary.grants, 1)
        self.assertEqual(summary.search_events_delivered, 1)

        connection = sqlite3.connect(self.database)
        try:
            self.assertEqual(
                connection.execute("SELECT code FROM source_registry").fetchone()[0],
                "LBK",
            )
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM grant_calls").fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM grant_search_documents").fetchone()[0],
                1,
            )
            coverage = connection.execute(
                "SELECT scope, record_limit, records_published FROM source_run_coverage"
            ).fetchone()
            self.assertEqual(coverage, ("PUBLIC_LISTING", 1, 1))
            run = connection.execute(
                "SELECT status, records_seen, error_count FROM source_runs"
            ).fetchone()
            self.assertEqual(run, ("COMPLETED", 1, 0))
        finally:
            connection.close()

        # Re-publishing the same immutable record must not create a second version.
        republish = publish_grants_to_local_d1(
            [grant],
            raw_dir=self.root / "raw",
            persist_root=self.persist,
            adapter_version="regional-test-1",
            now=NOW,
            discovered_count=1,
            discovery_total=1,
            collection_error_count=0,
            coverage_scope="PUBLIC_LISTING",
            coverage_limit=1,
        )
        self.assertEqual(republish.grants, 1)
        connection = sqlite3.connect(self.database)
        try:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM grant_call_versions").fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM grant_search_documents").fetchone()[0],
                1,
            )
        finally:
            connection.close()

    def test_updated_record_replaces_only_current_search_document(self):
        first = self._grant("LBK-1", "První výzva")
        updated = self._grant("LBK-1", "Aktualizovaná výzva", allocation=2_000_000_000)
        publish_grants_to_local_d1(
            [first],
            raw_dir=self.root / "raw",
            persist_root=self.persist,
            adapter_version="regional-test-1",
            now=NOW,
            discovered_count=1,
            discovery_total=1,
            coverage_scope="PUBLIC_LISTING",
            coverage_limit=1,
        )
        publish_grants_to_local_d1(
            [updated],
            raw_dir=self.root / "raw",
            persist_root=self.persist,
            adapter_version="regional-test-1",
            now=NOW,
            discovered_count=1,
            discovery_total=1,
            coverage_scope="PUBLIC_LISTING",
            coverage_limit=1,
        )
        connection = sqlite3.connect(self.database)
        try:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM grant_call_versions").fetchone()[0],
                2,
            )
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM grant_search_documents").fetchone()[0],
                1,
            )
            title = connection.execute(
                "SELECT title FROM grant_search_documents"
            ).fetchone()[0]
            self.assertEqual(title, "Aktualizovaná výzva")
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()