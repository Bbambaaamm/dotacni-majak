from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import validate_ontology as vo  # noqa: E402

ONTOLOGY = ROOT / "data" / "ontology" / "v1"


def _load_real_payloads():
    return {
        "terms": vo.load("terms.json", ONTOLOGY),
        "edges": vo.load("edges.json", ONTOLOGY),
        "synonyms": vo.load("synonyms.json", ONTOLOGY),
    }


def _write_dir(tmp: Path, payloads: dict, *, version: str | None = "1.0.0") -> Path:
    if version is not None:
        (tmp / "VERSION").write_text(version + "\n", encoding="utf-8")
    (tmp / "terms.json").write_text(
        json.dumps(payloads["terms"], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (tmp / "edges.json").write_text(
        json.dumps(payloads["edges"], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (tmp / "synonyms.json").write_text(
        json.dumps(payloads["synonyms"], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return tmp


class ValidateOntologyGovernanceTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.payloads = _load_real_payloads()

    def tearDown(self):
        self._tmp.cleanup()

    def test_real_ontology_passes_and_reports_version(self):
        summary = vo.validate(ONTOLOGY)
        self.assertEqual(summary["version"], "1.0.0")
        self.assertGreater(summary["terms"], 0)

    def test_version_file_is_authoritative_source(self):
        self.assertTrue((ONTOLOGY / "VERSION").exists())
        self.assertEqual(
            (ONTOLOGY / "VERSION").read_text(encoding="utf-8").strip(), "1.0.0"
        )

    def test_missing_version_file_is_explicit_error(self):
        self.payloads["terms"]["version"] = "1.0.0"
        _write_dir(self.tmp, self.payloads, version=None)
        with self.assertRaises(vo.OntologyValidationError):
            vo.validate(self.tmp)

    def test_version_mismatch_between_files_is_explicit_error(self):
        payloads = self.payloads
        payloads["terms"]["version"] = "2.0.0"
        _write_dir(self.tmp, payloads, version="1.0.0")
        with self.assertRaises(vo.OntologyValidationError):
            vo.validate(self.tmp)

    def test_invalid_version_format_is_explicit_error(self):
        _write_dir(self.tmp, self.payloads, version="not-a-semver")
        with self.assertRaises(vo.OntologyValidationError):
            vo.validate(self.tmp)

    def test_duplicate_term_code_is_explicit_error(self):
        payloads = self.payloads
        payloads["terms"]["terms"].append(payloads["terms"]["terms"][0])
        _write_dir(self.tmp, payloads)
        with self.assertRaises(vo.OntologyValidationError):
            vo.validate(self.tmp)

    def test_duplicate_synonym_is_explicit_error(self):
        payloads = self.payloads
        payloads["synonyms"]["synonyms"].append(
            dict(payloads["synonyms"]["synonyms"][0])
        )
        _write_dir(self.tmp, payloads)
        with self.assertRaises(vo.OntologyValidationError):
            vo.validate(self.tmp)

    def test_unknown_edge_term_is_explicit_error(self):
        payloads = self.payloads
        payloads["edges"]["edges"].append(
            {
                "from": "NOPE",
                "to": "SPORT",
                "relation": "BROADER",
                "weight": 1,
            }
        )
        _write_dir(self.tmp, payloads)
        with self.assertRaises(vo.OntologyValidationError):
            vo.validate(self.tmp)

    def test_unknown_relation_is_explicit_error(self):
        payloads = self.payloads
        payloads["edges"]["edges"].append(
            {
                "from": "SPORT",
                "to": "TENNIS",
                "relation": "WRONG",
                "weight": 1,
            }
        )
        _write_dir(self.tmp, payloads)
        with self.assertRaises(vo.OntologyValidationError):
            vo.validate(self.tmp)

    def test_invalid_edge_weight_is_explicit_error(self):
        payloads = self.payloads
        payloads["edges"]["edges"].append(
            {
                "from": "SPORT",
                "to": "TENNIS",
                "relation": "BROADER",
                "weight": 1.5,
            }
        )
        _write_dir(self.tmp, payloads)
        with self.assertRaises(vo.OntologyValidationError):
            vo.validate(self.tmp)

    def test_invalid_synonym_weight_is_explicit_error(self):
        payloads = self.payloads
        payloads["synonyms"]["synonyms"].append(
            {
                "term": "SPORT",
                "text": "něco",
                "type": "EXACT",
                "weight": 0,
                "language": "cs",
            }
        )
        _write_dir(self.tmp, payloads)
        with self.assertRaises(vo.OntologyValidationError):
            vo.validate(self.tmp)

    def test_broader_cycle_is_explicit_error(self):
        payloads = {
            "terms": {"version": "1.0.0", "terms": [
                {"code": "A", "name": "A", "domain": "X", "active": True},
                {"code": "B", "name": "B", "domain": "X", "active": True},
                {"code": "C", "name": "C", "domain": "X", "active": True},
            ]},
            "edges": {"version": "1.0.0", "edges": [
                {"from": "A", "to": "B", "relation": "BROADER", "weight": 1},
                {"from": "B", "to": "C", "relation": "BROADER", "weight": 1},
                {"from": "C", "to": "A", "relation": "BROADER", "weight": 1},
            ]},
            "synonyms": {"version": "1.0.0", "synonyms": []},
        }
        _write_dir(self.tmp, payloads)
        with self.assertRaises(vo.OntologyValidationError):
            vo.validate(self.tmp)

    def test_validate_error_is_a_value_error_subtype(self):
        # UNKNOWN/chybové stavy explicitní: governance errors must be catchable
        # as ValueError so callers can fail closed on ambiguous source truth.
        self.payloads["terms"]["terms"].append(self.payloads["terms"]["terms"][0])
        _write_dir(self.tmp, self.payloads)
        with self.assertRaises(ValueError):
            vo.validate(self.tmp)

    def test_unknown_synonym_term_is_explicit_error(self):
        payloads = self.payloads
        payloads["synonyms"]["synonyms"].append(
            {
                "term": "NOPE",
                "text": "nic",
                "type": "EXACT",
                "weight": 1,
                "language": "cs",
            }
        )
        _write_dir(self.tmp, payloads)
        with self.assertRaises(vo.OntologyValidationError):
            vo.validate(self.tmp)


if __name__ == "__main__":
    unittest.main()
