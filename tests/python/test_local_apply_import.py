import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from local_apply_import import apply_import, find_local_d1_database


SCHEMA = """
CREATE TABLE grant_calls (id TEXT PRIMARY KEY);
CREATE TABLE grant_call_versions (id TEXT PRIMARY KEY);
CREATE TABLE source_registry (id TEXT PRIMARY KEY);
CREATE TABLE source_runs (
  id TEXT PRIMARY KEY,
  source_id TEXT,
  records_seen INTEGER,
  status TEXT,
  started_at TEXT
);
"""


class LocalApplyImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "d1.sqlite"
        self.connection = sqlite3.connect(self.db)
        self.connection.executescript(SCHEMA)
        self.connection.execute(
            "INSERT INTO source_runs VALUES ('old','source:test',0,'COMPLETED','2026-01-01T00:00:00Z')"
        )
        self.connection.commit()
        self.connection.close()

    def test_apply_is_atomic_and_records_source_run(self):
        sql_path = Path(self.tmp.name) / "import.sql"
        sql_path.write_text(
            """
            BEGIN IMMEDIATE;
            INSERT INTO source_runs
              VALUES ('new','source:plzensky',4,'COMPLETED','2026-12-04T19:00:00Z');
            COMMIT;
            """,
            encoding="utf-8",
        )
        calls, records, run = apply_import(self.db, sql_path)
        self.assertEqual((calls, records), (0, 4))
        self.assertEqual(run, "source:plzensky COMPLETED")
        connection = sqlite3.connect(self.db)
        try:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM source_runs").fetchone()[0],
                2,
            )
        finally:
            connection.close()

    def test_failed_import_rolls_back(self):
        sql_path = Path(self.tmp.name) / "broken.sql"
        sql_path.write_text(
            """
            BEGIN IMMEDIATE;
            CREATE TABLE should_not_exist (x INTEGER);
            INSERT INTO source_runs
              VALUES ('bad','source:plzensky',4,'COMPLETED','2026-12-04T19:00:00Z');
            SELECT * FROM definitely_missing;
            COMMIT;
            """,
            encoding="utf-8",
        )
        with self.assertRaises(sqlite3.Error):
            apply_import(self.db, sql_path)
        connection = sqlite3.connect(self.db)
        try:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM source_runs").fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM sqlite_master WHERE name='should_not_exist'"
                ).fetchone()[0],
                0,
            )
        finally:
            connection.close()

    def test_find_local_d1_database_requires_migrated_schema(self):
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(RuntimeError):
                find_local_d1_database(empty)


if __name__ == "__main__":
    unittest.main()