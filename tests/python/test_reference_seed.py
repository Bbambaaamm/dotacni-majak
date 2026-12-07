"""Contract & layer tests for issue #227 — reference seed data + enum registry.

These tests are intentionally pure-stdlib (plus the stdlib ``json``/``sqlite3``
already used by ``test_migrations.py``) and must NOT depend on the ingestion
package's optional document-processing deps. The registry module is therefore
loaded directly from its file path via ``importlib`` so a missing heavy
``dotacni_majak_ingestion.__init__`` cannot break this layer's tests.
"""
import hashlib
import importlib.util
import json
import re
import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = ROOT / "migrations"
SCHEMA_DIR = ROOT / "schemas" / "v1"
REFERENCE_MODULE = (
    ROOT
    / "pipelines"
    / "ingestion"
    / "src"
    / "dotacni_majak_ingestion"
    / "reference"
    / "__init__.py"
)

_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def migrated_connection() -> sqlite3.Connection:
    """Apply every migration (incl. 0028 seed) to a fresh in-memory DB."""
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.row_factory = sqlite3.Row
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        connection.executescript(path.read_text(encoding="utf-8"))
    return connection


def _load_reference_module():
    """Load the dependency-free registry module without triggering the heavy
    ingestion package ``__init__``. Safe to drop once the package init is made
    lazy (out of scope for #227)."""
    spec = importlib.util.spec_from_file_location(
        "dotacni_majak_reference", REFERENCE_MODULE
    )
    assert spec is not None, "reference module spec must resolve"
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None, "reference module must have a loader"
    spec.loader.exec_module(module)
    return module


def _check_values(sql_text: str, column: str) -> set[str]:
    """Extract the ``IN ('a','b',...)`` literal set from a CHECK constraint."""
    pattern = re.compile(
        r"\b" + re.escape(column) + r"\b[^()]*?IN\s*\(([^)]+)\)", re.DOTALL
    )
    match = pattern.search(sql_text)
    assert match, f"CHECK IN-list for {column!r} not found in migration text"
    return set(re.findall(r"'([^']*)'", match.group(1)))


def _applicant_type_rows(connection: sqlite3.Connection):
    return connection.execute(
        "SELECT id, code, name_cs, parent_id, active, sort_order "
        "FROM applicant_types ORDER BY id"
    ).fetchall()


class ReferenceSeedDataTest(unittest.TestCase):
    """Tests for the seeded `applicant_types` reference table (migration 0028)."""

    def setUp(self) -> None:
        self.connection = migrated_connection()
        self.ref = _load_reference_module()

    def test_applicant_types_are_seeded(self) -> None:
        rows = _applicant_type_rows(self.connection)
        self.assertGreater(len(rows), 0)
        codes = {row["code"] for row in rows}
        self.assertEqual(codes, set(self.ref.APPLICANT_TYPE_CODES))

    def test_seed_hierarchy_is_valid(self) -> None:
        rows = _applicant_type_rows(self.connection)
        ids = {row["id"] for row in rows}
        parents = {row["parent_id"] for row in rows}
        # Roots have NULL parent; every non-null parent must resolve to a row.
        for row in rows:
            if row["parent_id"] is None:
                continue
            self.assertIn(
                row["parent_id"], ids, f"orphan parent {row['parent_id']!r}"
            )
            self.assertNotEqual(row["parent_id"], row["id"], "self-parent")
        # No cycles: topological sort must succeed.
        by_id = {row["id"]: row["parent_id"] for row in rows}
        visited: set[str] = set()
        for node in by_id:
            stack: set[str] = set()
            cur = node
            while cur is not None:
                self.assertNotIn(cur, stack, f"cycle at {cur}")
                stack.add(cur)
                cur = by_id.get(cur)
            visited.add(node)
        # Codes honour the DB CHECK pattern ^[A-Z][A-Z0-9_]*$ .
        for row in rows:
            self.assertTrue(_CODE_RE.match(row["code"]), row["code"])

    def test_seed_is_idempotent(self) -> None:
        before = _applicant_type_rows(self.connection)
        before_count = len(before)
        # Re-apply the seed migration verbatim (INSERT OR IGNORE).
        seed_sql = (
            (MIGRATIONS_DIR / "0028_seed_reference_data.sql")
            .read_text(encoding="utf-8")
        )
        self.connection.executescript(seed_sql)
        after = _applicant_type_rows(self.connection)
        self.assertEqual(len(after), before_count)
        self.assertEqual(
            [r["id"] for r in before], [r["id"] for r in after]
        )

    def test_seed_is_deterministic(self) -> None:
        def snapshot(connection: sqlite3.Connection) -> str:
            rows = _applicant_type_rows(connection)
            data = json.dumps(
                [
                    {
                        "id": r["id"],
                        "code": r["code"],
                        "nameCs": r["name_cs"],
                        "parentId": r["parent_id"],
                        "active": bool(r["active"]),
                        "sortOrder": r["sort_order"],
                    }
                    for r in rows
                ],
                sort_keys=True,
                ensure_ascii=False,
            )
            return hashlib.sha256(data.encode("utf-8")).hexdigest()

        conn1 = migrated_connection()
        conn2 = migrated_connection()
        h1, h2 = snapshot(conn1), snapshot(conn2)
        self.assertEqual(h1, h2)
        self.assertEqual(len(h1), 64)

    def test_seeded_rows_conform_to_canonical_schema(self) -> None:
        """Every seeded row maps to a valid ApplicantType canonical record."""
        schema = json.loads(
            (SCHEMA_DIR / "applicant-type.schema.json").read_text(encoding="utf-8")
        )
        rows = _applicant_type_rows(self.connection)
        for row in rows:
            record = {
                "schemaVersion": schema["properties"]["schemaVersion"]["const"],
                "id": row["id"],
                "code": row["code"],
                "nameCs": row["name_cs"],
                "parentId": row["parent_id"],
                "active": bool(row["active"]),
                "sortOrder": row["sort_order"],
            }
            # Mirrors schemas/v1/applicant-type.schema.json rules.
            self.assertEqual(record["schemaVersion"], "1.0.0")
            for required in schema["required"]:
                self.assertIn(required, record)
                self.assertIsNotNone(record[required])
            self.assertTrue(_CODE_RE.match(record["code"]))
            self.assertTrue(record["id"])
            self.assertTrue(record["nameCs"])
            self.assertIsInstance(record["active"], bool)
            if record["sortOrder"] is not None:
                self.assertIsInstance(record["sortOrder"], int)
                self.assertGreaterEqual(record["sortOrder"], 0)

    # ------------------------------------------------------------------ #
    # UNKNOWN / error / degraded -> fail closed (DB constraints reject bad) #
    # ------------------------------------------------------------------ #
    def test_invalid_applicant_type_codes_rejected(self) -> None:
        for bad_code in ("individual", "A-B", "1ABC", "a", ""):
            with self.subTest(code=bad_code):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.connection.execute(
                        "INSERT INTO applicant_types(id,code,name_cs,parent_id,active,sort_order) "
                        "VALUES (?,?,?,?,?,?)",
                        ("applicant-type:x", bad_code, "x", None, 1, 0),
                    )

    def test_self_parent_rejected(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                "INSERT INTO applicant_types(id,code,name_cs,parent_id,active,sort_order) "
                "VALUES (?,?,?,?,?,?)",
                ("applicant-type:loop", "LOOP", "x", "applicant-type:loop", 1, 0),
            )

    def test_unknown_parent_rejected(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                "INSERT INTO applicant_types(id,code,name_cs,parent_id,active,sort_order) "
                "VALUES (?,?,?,?,?,?)",
                ("applicant-type:orphan", "ORPHAN", "x", "applicant-type:nope", 1, 0),
            )


class EnumRegistrySyncTest(unittest.TestCase):
    """Assert the code-level enum registry stays in lock-step with the D1
    CHECK constraints and seeded data (auditability / no silent drift)."""

    def setUp(self) -> None:
        self.connection = migrated_connection()
        self.ref = _load_reference_module()

    def test_registry_matches_funding_instrument_check(self) -> None:
        sql = (MIGRATIONS_DIR / "0014_funding_instrument_type.sql").read_text("utf-8")
        expected = set(self.ref.FUNDING_INSTRUMENT_TYPES)
        self.assertEqual(_check_values(sql, "instrument_type"), expected)
        self.assertEqual(_check_values(sql, "funding_instrument_type"), expected)

    def test_registry_matches_grant_call_status_check(self) -> None:
        sql = (MIGRATIONS_DIR / "0001_core_identity.sql").read_text("utf-8")
        expected = set(self.ref.GRANT_CALL_STATUSES)
        self.assertEqual(_check_values(sql, "status"), expected)
        self.assertEqual(_check_values(sql, "current_status"), expected)

    def test_registry_matches_requirement_type_and_necessity_checks(self) -> None:
        sql = (MIGRATIONS_DIR / "0003_funding_projects_changes.sql").read_text("utf-8")
        self.assertEqual(
            _check_values(sql, "requirement_type"),
            set(self.ref.GRANT_REQUIREMENT_TYPES),
        )
        self.assertEqual(
            _check_values(sql, "necessity"),
            set(self.ref.GRANT_REQUIREMENT_NECESSITIES),
        )

    def test_registry_applicant_type_codes_match_seed(self) -> None:
        rows = self.connection.execute(
            "SELECT code FROM applicant_types ORDER BY code"
        ).fetchall()
        seeded = {row["code"] for row in rows}
        self.assertEqual(seeded, set(self.ref.APPLICANT_TYPE_CODES))

    def test_registry_constants_are_frozen_tuples(self) -> None:
        for name in (
            "APPLICANT_TYPE_CODES",
            "FUNDING_INSTRUMENT_TYPES",
            "GRANT_CALL_STATUSES",
            "GRANT_REQUIREMENT_TYPES",
            "GRANT_REQUIREMENT_NECESSITIES",
            "BASE_ONTOLOGY_TERMS",
        ):
            value = getattr(self.ref, name)
            self.assertIsInstance(value, tuple, name)
            # Tuples are immutable: they expose no in-place mutator, which is the
            # "frozen" contract the registry relies on for reproducible seeds.
            with self.assertRaises(AttributeError):
                value.append("X")  # type: ignore[attr-defined]

    def test_registry_is_versioned(self) -> None:
        self.assertTrue(_SEMVER_RE.match(self.ref.REFERENCE_DATA_VERSION))
        self.assertNotEqual(self.ref.REFERENCE_DATA_VERSION, "0.0.0")

    def test_fingerprint_is_deterministic(self) -> None:
        a = self.ref.reference_data_fingerprint()
        b = self.ref.reference_data_fingerprint()
        self.assertEqual(a, b)
        self.assertEqual(len(a), 64)
        self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", a))

    def test_registry_module_loads_without_heavy_package_init(self) -> None:
        # Smoke test: importing constants works even though the ingestion
        # package __init__ requires optional deps not installed in every env.
        for symbol in self.ref.__all__:
            self.assertTrue(hasattr(self.ref, symbol), symbol)


if __name__ == "__main__":
    unittest.main()
